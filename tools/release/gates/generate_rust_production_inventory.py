#!/usr/bin/env python3
"""Generate the official-build production Rust dependency inventory.

Binary artifacts statically link the converter's production dependency graph.
Syft does not recover those crates from the ELF, so the release SBOM gate binds
this inventory alongside each artifact-specific SPDX document.

The inventory is the resolved normal (runtime) dependency closure of
``nginx-markdown-converter`` from ``cargo metadata --locked``.  Build-only and
dev-only dependencies are excluded.  Optional dependencies that are not enabled
for the official feature set are excluded by resolving with the official
features.

Official module artifacts are Linux only.  The generator therefore defaults to
``x86_64-unknown-linux-gnu`` and passes ``--filter-platform`` so Windows or
other host-gated normal edges cannot enter the production closure.

Shape contract: ``schemas/rust-production-inventory.schema.json``.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.lib.path_validation import (  # noqa: E402
    validate_read_path,
    validate_write_path_within_root,
)

CONVERTER_MANIFEST = (
    REPO_ROOT / "components" / "rust-converter" / "Cargo.toml"
)
DEFAULT_FEATURES = "prune_noise_regions,streaming"
DEFAULT_TARGET = "x86_64-unknown-linux-gnu"
# Return matching constants so taint analysis cannot treat CLI strings as
# subprocess arguments after validation (Sonar pythonsecurity:S8705).
ALLOWED_FEATURE_SETS = (DEFAULT_FEATURES,)
ALLOWED_TARGETS = (
    DEFAULT_TARGET,
    "aarch64-unknown-linux-gnu",
    "x86_64-unknown-linux-musl",
    "aarch64-unknown-linux-musl",
)
CANDIDATE_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def _validate_features(features: str) -> str:
    for allowed in ALLOWED_FEATURE_SETS:
        if features == allowed:
            return allowed
    raise ValueError(f"unsupported --features value: {features!r}")


def _validate_target(target: str) -> str:
    for allowed in ALLOWED_TARGETS:
        if target == allowed:
            return allowed
    raise ValueError(f"unsupported --target triple: {target!r}")


def _validate_candidate_sha(candidate_sha: str) -> str:
    if CANDIDATE_SHA_RE.fullmatch(candidate_sha) is None:
        raise ValueError(
            "candidate_sha must be a 40-character lowercase hex Git SHA"
        )
    return candidate_sha


def _allowed_write_roots() -> set[pathlib.Path]:
    """Containment roots for inventory output paths.

    Pytest stages under the platform temp dir; macOS resolves /tmp to
    /private/tmp, so conventional aliases are included.  These roots are
    only for the containment check — writes still go through
    validate_write_path_within_root after symlink and regular-file rejection.
    """
    roots = {REPO_ROOT.resolve(), pathlib.Path(tempfile.gettempdir()).resolve()}
    # Containment allowlist only; writes are re-validated below.
    for alias in (
        os.environ.get("TMPDIR"),
        pathlib.Path(os.sep) / "tmp",  # NOSONAR S5443 (containment allowlist; write is re-validated)
        pathlib.Path(os.sep) / "var" / "tmp",
    ):
        if not alias:
            continue
        alias_root = pathlib.Path(alias).resolve()
        if alias_root.is_dir():
            roots.add(alias_root)
    return roots


def _write_root_for(path: pathlib.Path) -> pathlib.Path:
    """Return an allowlisted root that contains the write target."""
    if path.is_symlink():
        raise ValueError(f"refusing symlink path: {path}")
    target = path.expanduser().resolve()
    if target.exists() and not target.is_file():
        raise ValueError(f"write target is not a regular file: {path}")
    for root in _allowed_write_roots():
        if target == root or target.is_relative_to(root):
            return root
    raise ValueError(f"write target escapes allowed roots: {path}")


def _require_converter_manifest(manifest: pathlib.Path) -> None:
    """Reject any manifest other than the repository converter Cargo.toml."""
    if manifest.resolve() != CONVERTER_MANIFEST.resolve():
        raise ValueError(
            "only the repository converter Cargo.toml is supported as --manifest"
        )


def _cargo_metadata_argv(features: str, target: str) -> list[str]:
    """Build cargo metadata argv from allowlisted string literals only.

    Feature and target values are selected by equality against constants and
    then re-stated as literals in each branch so CLI/agentic input never enters
    subprocess argv (pythonsecurity:S8705). The manifest is always
    CONVERTER_MANIFEST.
    """
    cargo = shutil.which("cargo")
    if cargo is None:
        raise ValueError("cargo executable not found on PATH")
    _validate_features(features)
    _validate_target(target)
    # Re-state allowlisted literals per branch (do not reuse CLI strings).
    if features == DEFAULT_FEATURES:
        feature_flag = "prune_noise_regions,streaming"
    else:  # pragma: no cover - validated above
        raise ValueError(f"unsupported --features value: {features!r}")
    if target == DEFAULT_TARGET:
        platform_flag = "x86_64-unknown-linux-gnu"
    elif target == "aarch64-unknown-linux-gnu":
        platform_flag = "aarch64-unknown-linux-gnu"
    elif target == "x86_64-unknown-linux-musl":
        platform_flag = "x86_64-unknown-linux-musl"
    elif target == "aarch64-unknown-linux-musl":
        platform_flag = "aarch64-unknown-linux-musl"
    else:  # pragma: no cover - validated above
        raise ValueError(f"unsupported --target triple: {target!r}")
    return [
        cargo,
        "metadata",
        "--format-version",
        "1",
        "--locked",
        "--manifest-path",
        str(CONVERTER_MANIFEST),
        "--features",
        feature_flag,
        "--filter-platform",
        platform_flag,
    ]


def _run_cargo_metadata(features: str, target: str) -> dict[str, Any]:
    """Run cargo metadata with allowlisted literals only in argv."""
    cmd = _cargo_metadata_argv(features, target)
    try:
        completed = subprocess.run(
            cmd,
            check=True,
            capture_output=True,
            text=True,
            shell=False,
        )
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(error, "stderr", None) or error
        raise ValueError(f"cargo metadata failed: {detail}") from error
    return json.loads(completed.stdout)


def _is_active_normal_edge(dep_kinds: list[dict[str, Any]] | None) -> bool:
    """Return True when a resolve edge is a platform-active normal dependency.

    ``cargo metadata --filter-platform`` already drops inactive platform edges
    from the resolve graph.  As a second line of defense, ignore normal edges
    whose only remaining targets are explicit Windows cfgs.
    """
    kinds = dep_kinds or [{"kind": None}]
    for kind in kinds:
        if kind.get("kind") not in (None, "normal"):
            continue
        target = kind.get("target")
        if isinstance(target, str) and "windows" in target.lower():
            continue
        return True
    return False


def _resolve_graph(
    metadata: dict[str, Any], *, root_name: str
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    resolve = metadata.get("resolve")
    if not isinstance(resolve, dict):
        raise ValueError("cargo metadata missing resolve graph")
    root = resolve.get("root")
    nodes = {node["id"]: node for node in resolve.get("nodes", [])}
    packages = {pkg["id"]: pkg for pkg in metadata.get("packages", [])}
    if root not in packages:
        raise ValueError("cargo metadata root package missing")
    if packages[root]["name"] != root_name:
        raise ValueError(
            f"expected root package {root_name!r}, got {packages[root]['name']!r}"
        )
    return root, nodes, packages


def _record_crate(
    package: dict[str, Any], produced: dict[tuple[str, str], dict[str, str]]
) -> None:
    if package.get("source") is None:
        return
    key = (package["name"], package["version"])
    produced[key] = {
        "name": package["name"],
        "version": package["version"],
        "kind": "production",
    }


def _enqueue_normal_deps(
    package_id: str, nodes: dict[str, Any], queue: list[str]
) -> None:
    for dep in nodes.get(package_id, {}).get("deps", []):
        if _is_active_normal_edge(dep.get("dep_kinds")):
            queue.append(dep["pkg"])


def production_packages(
    metadata: dict[str, Any], *, root_name: str = "nginx-markdown-converter"
) -> list[dict[str, str]]:
    """Return sorted production crates reachable from the converter root."""
    root, nodes, packages = _resolve_graph(metadata, root_name=root_name)
    seen: set[str] = set()
    queue = [root]
    produced: dict[tuple[str, str], dict[str, str]] = {}
    while queue:
        package_id = queue.pop()
        if package_id in seen:
            continue
        seen.add(package_id)
        _record_crate(packages[package_id], produced)
        _enqueue_normal_deps(package_id, nodes, queue)
    return [produced[key] for key in sorted(produced)]


def build_inventory(
    *,
    candidate_sha: str,
    features: str,
    target: str,
    metadata: dict[str, Any],
) -> dict[str, Any]:
    packages = production_packages(metadata)
    names = {row["name"] for row in packages}
    for required in ("blake3", "brotli", "brotli-decompressor"):
        if required not in names:
            raise ValueError(
                f"production inventory missing required crate {required!r}"
            )
    leaked_dev = sorted(names & {"proptest", "serde_json", "toml"})
    if leaked_dev:
        raise ValueError(
            f"production inventory includes non-production crates: {leaked_dev}"
        )
    leaked_host = sorted(
        name
        for name in names
        if name.startswith("windows") or name in {"winapi", "redox_syscall"}
    )
    if leaked_host:
        raise ValueError(
            f"production inventory includes non-Linux host crates: {leaked_host}"
        )
    return {
        "schema_version": 1,
        "inventory_kind": "rust-production-closure",
        "candidate_sha": candidate_sha,
        "package": "nginx-markdown-converter",
        "features": features,
        "target": target,
        "package_count": len(packages),
        "packages": packages,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate the official Rust production dependency inventory."
    )
    parser.add_argument("--candidate-sha", required=True)
    parser.add_argument("--features", default=DEFAULT_FEATURES)
    parser.add_argument(
        "--target",
        default=DEFAULT_TARGET,
        help=(
            "Rust target triple used with cargo metadata --filter-platform "
            f"(default: {DEFAULT_TARGET})"
        ),
    )
    parser.add_argument(
        "--manifest",
        type=pathlib.Path,
        default=CONVERTER_MANIFEST,
    )
    parser.add_argument("--output", type=pathlib.Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        candidate_sha = _validate_candidate_sha(args.candidate_sha)
        features = _validate_features(args.features)
        target = _validate_target(args.target)
        manifest = validate_read_path(args.manifest, purpose="Cargo.toml")
        _require_converter_manifest(manifest)
        metadata = _run_cargo_metadata(features, target)
        inventory = build_inventory(
            candidate_sha=candidate_sha,
            features=features,
            target=target,
            metadata=metadata,
        )
        # Pass the argparse Path straight into the validators. Do not wrap it
        # with Path(args.output) first (CWE-22 harness / Rule 33).
        output = validate_write_path_within_root(
            args.output,
            _write_root_for(args.output),
            purpose="inventory",
        )
        output.parent.mkdir(parents=True, exist_ok=True)
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    output.write_text(
        json.dumps(inventory, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        f"Rust production inventory written: {output} "
        f"({inventory['package_count']} package(s))"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
