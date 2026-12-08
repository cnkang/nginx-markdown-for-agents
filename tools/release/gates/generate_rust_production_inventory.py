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

Shape contract: ``schemas/rust-production-inventory.schema.json``.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
from typing import Any

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.lib.path_validation import validate_read_path  # noqa: E402

CONVERTER_MANIFEST = (
    REPO_ROOT / "components" / "rust-converter" / "Cargo.toml"
)
DEFAULT_FEATURES = "prune_noise_regions,streaming"


def _run_cargo_metadata(manifest: pathlib.Path, features: str) -> dict[str, Any]:
    cmd = [
        "cargo",
        "metadata",
        "--format-version",
        "1",
        "--locked",
        "--manifest-path",
        str(manifest),
        "--features",
        features,
    ]
    try:
        completed = subprocess.run(
            cmd,
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(error, "stderr", None) or error
        raise ValueError(f"cargo metadata failed: {detail}") from error
    return json.loads(completed.stdout)


def production_packages(
    metadata: dict[str, Any], *, root_name: str = "nginx-markdown-converter"
) -> list[dict[str, str]]:
    """Return sorted production crates reachable from the converter root."""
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

    seen: set[str] = set()
    queue = [root]
    produced: dict[tuple[str, str], dict[str, str]] = {}
    while queue:
        package_id = queue.pop()
        if package_id in seen:
            continue
        seen.add(package_id)
        package = packages[package_id]
        if package.get("source") is not None:
            key = (package["name"], package["version"])
            produced[key] = {
                "name": package["name"],
                "version": package["version"],
                "kind": "production",
            }
        for dep in nodes.get(package_id, {}).get("deps", []):
            kinds = dep.get("dep_kinds") or [{"kind": None}]
            if any(kind.get("kind") in (None, "normal") for kind in kinds):
                queue.append(dep["pkg"])

    return [produced[key] for key in sorted(produced)]


def build_inventory(
    *,
    candidate_sha: str,
    features: str,
    target: str | None,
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
    parser.add_argument("--target", default=None)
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
        manifest = validate_read_path(args.manifest, purpose="Cargo.toml")
        metadata = _run_cargo_metadata(manifest, args.features)
        inventory = build_inventory(
            candidate_sha=args.candidate_sha,
            features=args.features,
            target=args.target,
            metadata=metadata,
        )
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(inventory, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        f"Rust production inventory written: {args.output} "
        f"({inventory['package_count']} package(s))"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
