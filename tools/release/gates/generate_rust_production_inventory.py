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
from tools.release.gates.feature_manifest_digest import (  # noqa: E402
    calculate_feature_manifest_digest,
    canonical_feature_set,
)
from tools.release.gates.sbom_index import (  # noqa: E402
    INVENTORY_FAMILIES,
    INVENTORY_SCHEMA_VERSION,
    INVENTORY_TARGETS,
    closure_digest,
)

# Path checks and their validation labels share one manifest filename.
CARGO_MANIFEST_NAME = "Cargo.toml"
CONVERTER_MANIFEST = (
    REPO_ROOT / "components" / "rust-converter" / CARGO_MANIFEST_NAME
)
# The release feature set has one source: the canonical official-build feature
# manifest module.  The generator never accepts an arbitrary feature string.
DEFAULT_FEATURES = canonical_feature_set()
# Return matching constants so taint analysis cannot treat CLI strings as
# subprocess arguments after validation (Sonar pythonsecurity:S8705).
ALLOWED_FEATURE_SETS = (DEFAULT_FEATURES,)
DEFAULT_FAMILY = "x86_64"
CANDIDATE_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def _validate_features(features: str) -> str:
    for allowed in ALLOWED_FEATURE_SETS:
        if features == allowed:
            return features
    raise ValueError(f"unsupported --features value: {features!r}")


def _validate_family(family: str) -> str:
    for allowed in INVENTORY_FAMILIES:
        if family == allowed:
            return family
    raise ValueError(f"unsupported --arch value: {family!r}")


def family_targets(family: str) -> list[str]:
    """Return the verified target triples one architecture family covers."""
    return sorted(INVENTORY_TARGETS[_validate_family(family)])


def _validate_candidate_sha(candidate_sha: str) -> str:
    if CANDIDATE_SHA_RE.fullmatch(candidate_sha) is None:
        raise ValueError(
            "candidate_sha must be a 40-character lowercase hex Git SHA"
        )
    return candidate_sha


def _allowed_write_roots() -> set[pathlib.Path]:
    """Containment roots for inventory output paths.

    Allow the repository tree and the process temp dir returned by
    ``tempfile.gettempdir()`` (pytest stages under that tree).  Do not
    add raw ``TMPDIR`` / ``/tmp`` aliases — Sonar python:S5443 treats
    those as publicly writable directory sinks.  Writes still go through
    validate_write_path_within_root after symlink and regular-file rejection.
    """
    return {REPO_ROOT.resolve(), pathlib.Path(tempfile.gettempdir()).resolve()}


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
    """Build cargo metadata argv for one allowlisted target triple.

    Feature and target values are selected by equality against constants and
    then re-stated as literals so CLI input never enters subprocess argv
    (pythonsecurity:S8705). The manifest is always CONVERTER_MANIFEST.
    """
    cargo = shutil.which("cargo")
    if cargo is None:
        raise ValueError("cargo executable not found on PATH")
    _validate_features(features)
    # Use the module constant, never the CLI string, so argv and the recorded
    # feature set cannot diverge when the canonical manifest changes.
    feature_flag = DEFAULT_FEATURES
    if target == "x86_64-unknown-linux-gnu":
        platform_flag = "x86_64-unknown-linux-gnu"
    elif target == "aarch64-unknown-linux-gnu":
        platform_flag = "aarch64-unknown-linux-gnu"
    elif target == "x86_64-unknown-linux-musl":
        platform_flag = "x86_64-unknown-linux-musl"
    elif target == "aarch64-unknown-linux-musl":
        platform_flag = "aarch64-unknown-linux-musl"
    else:
        raise ValueError(f"unsupported target triple: {target!r}")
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


def _assert_equivalent_closures(
    closures: dict[str, list[dict[str, str]]], targets: list[str]
) -> list[dict[str, str]]:
    """Require every libc variant of one architecture to resolve identically."""
    base = closures[targets[0]]
    for target in targets[1:]:
        if closures[target] != base:
            base_set = {(row["name"], row["version"]) for row in base}
            other = {(row["name"], row["version"]) for row in closures[target]}
            raise ValueError(
                f"production closure for {target} differs from {targets[0]}: "
                f"only {targets[0]}: {sorted(base_set - other)}, "
                f"only {target}: {sorted(other - base_set)}"
            )
    return base


def build_inventory(
    *,
    candidate_sha: str,
    features: str,
    family: str,
    metadata_by_target: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    targets = family_targets(family)
    missing = [target for target in targets if target not in metadata_by_target]
    if missing:
        raise ValueError(f"cargo metadata missing for targets: {missing}")
    closures = {
        target: production_packages(metadata_by_target[target])
        for target in targets
    }
    packages = _assert_equivalent_closures(closures, targets)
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
        "schema_version": INVENTORY_SCHEMA_VERSION,
        "inventory_kind": "rust-production-closure",
        "candidate_sha": candidate_sha,
        "package": "nginx-markdown-converter",
        "features": features,
        "targets": targets,
        "package_count": len(packages),
        "closure_sha256": closure_digest(packages),
        "packages": packages,
    }


def build_inventory_from_source(
    *, candidate_sha: str, features: str, family: str
) -> dict[str, Any]:
    """Resolve the official closure from the checked-out converter manifest."""
    manifest = validate_read_path(
        CONVERTER_MANIFEST, purpose=CARGO_MANIFEST_NAME
    )
    _require_converter_manifest(manifest)
    metadata_by_target = {
        target: _run_cargo_metadata(features, target)
        for target in family_targets(family)
    }
    return build_inventory(
        candidate_sha=candidate_sha,
        features=features,
        family=family,
        metadata_by_target=metadata_by_target,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate the official Rust production dependency inventory."
    )
    parser.add_argument("--candidate-sha", required=True)
    parser.add_argument(
        "--arch",
        default=DEFAULT_FAMILY,
        help=(
            "architecture family the inventory covers; each family resolves "
            "both libc variants and requires them to agree"
        ),
    )
    parser.add_argument("--features", default=DEFAULT_FEATURES)
    parser.add_argument(
        "--feature-manifest",
        type=pathlib.Path,
        default=None,
        help=(
            "official-build-feature-manifest.json; when given, it must match "
            "the canonical release feature contract"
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
        family = _validate_family(args.arch)
        if args.feature_manifest is not None:
            calculate_feature_manifest_digest(
                validate_read_path(args.feature_manifest, purpose="feature manifest")
            )
        manifest = validate_read_path(
            args.manifest, purpose=CARGO_MANIFEST_NAME
        )
        _require_converter_manifest(manifest)
        inventory = build_inventory_from_source(
            candidate_sha=candidate_sha,
            features=features,
            family=family,
        )
        # Pass the argparse Path straight into the validators. Do not wrap it
        # with Path(args.output) first (CWE-22 harness / Rule 33).
        output = validate_write_path_within_root(
            args.output,
            _write_root_for(args.output),
            purpose="inventory",
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(inventory, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    except (ValueError, OSError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(
        f"Rust production inventory written: {output} "
        f"({inventory['package_count']} package(s), {family}, "
        f"{len(inventory['targets'])} target(s))"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
