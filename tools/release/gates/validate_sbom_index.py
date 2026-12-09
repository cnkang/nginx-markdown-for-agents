"""Fail-closed validator for the release SBOM index.

Exit codes: 0 valid, 1 invalid or unreadable input.  The release publication
step calls this before it uploads any asset, so a missing or mis-bound SBOM
stops the release instead of producing evidence-free artifacts.
"""

from __future__ import annotations

import argparse
import pathlib
import sys
import tomllib

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.release.gates.feature_manifest_digest import (  # noqa: E402
    calculate_feature_manifest_digest,
    canonical_feature_set,
)
from tools.release.gates.sbom_index import (  # noqa: E402
    load_json,
    resolve_within,
    validate_index,
)

DEFAULT_CARGO_LOCK = REPO_ROOT / "components" / "rust-converter" / "Cargo.lock"


def load_lock_packages(
    path: pathlib.Path, *, root: pathlib.Path
) -> frozenset[tuple[str, str]]:
    """Return every (name, version) the converter lockfile resolves.

    The inventory must not invent a crate or a version.  The lockfile is the
    build's own resolution evidence, so every claimed identity has to exist in
    it.
    """
    resolved = resolve_within(path, root, purpose="Cargo.lock")
    try:
        # resolved is confined to root by resolve_within (realpath plus
        # commonpath); the analyzer cannot model that helper.
        text = resolved.read_text(encoding="utf-8")  # NOSONAR
        document = tomllib.loads(text)
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
        raise ValueError(f"unable to read Cargo.lock: {error}") from error
    packages = document.get("package")
    if not isinstance(packages, list) or not packages:
        raise ValueError("Cargo.lock lists no packages")
    identities: set[tuple[str, str]] = set()
    for row in packages:
        name, version = row.get("name"), row.get("version")
        if not isinstance(name, str) or not isinstance(version, str):
            raise ValueError("Cargo.lock package row has no name and version")
        identities.add((name, version))
    return frozenset(identities)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate sbom-index.json against the release manifest."
    )
    parser.add_argument(
        "--root",
        type=pathlib.Path,
        default=pathlib.Path.cwd(),
        help="directory every input path must stay inside",
    )
    parser.add_argument("--index", type=pathlib.Path, required=True)
    parser.add_argument("--manifest", type=pathlib.Path, required=True)
    parser.add_argument("--candidate-sha", required=True)
    parser.add_argument(
        "--sbom-dir",
        type=pathlib.Path,
        required=True,
        help=(
            "directory that holds the SPDX files and the production inventory "
            "documents; the gate never validates metadata alone"
        ),
    )
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        help="do not require one entry per published artifact",
    )
    parser.add_argument(
        "--feature-manifest",
        type=pathlib.Path,
        default=None,
        help=(
            "official-build-feature-manifest.json from the checked-out tree; "
            "its digest must equal the index feature_manifest_digest"
        ),
    )
    parser.add_argument(
        "--expected-abi-version",
        type=int,
        default=None,
        help="ABI version the build produced; must equal the index abi_version",
    )
    parser.add_argument(
        "--cargo-lock",
        type=pathlib.Path,
        default=None,
        help=(
            "Cargo.lock from the checked-out candidate; every production "
            "inventory crate identity must exist in it. Defaults to the "
            "repository converter lockfile when that file is inside --root."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    for label, path in (("index", args.index), ("manifest", args.manifest)):
        if not path.is_file():
            print(f"ERROR: {label} file not found: {path}", file=sys.stderr)
            return 1
    try:
        index = load_json(args.index, root=args.root)
        manifest = load_json(args.manifest, root=args.root)
        sbom_dir = resolve_within(
            args.sbom_dir, args.root, purpose="SBOM directory"
        )
        expected_feature_digest = (
            calculate_feature_manifest_digest(
                resolve_within(
                    args.feature_manifest, args.root, purpose="feature manifest"
                )
            )
            if args.feature_manifest is not None
            else None
        )
        lock_path = args.cargo_lock
        if lock_path is None and DEFAULT_CARGO_LOCK.is_file():
            try:
                lock_path = resolve_within(
                    DEFAULT_CARGO_LOCK, args.root, purpose="Cargo.lock"
                )
            except ValueError:
                # A caller-scoped root (unit fixtures) does not contain the
                # repository lockfile; the release target passes it explicitly.
                lock_path = None
        lock_packages = (
            load_lock_packages(lock_path, root=args.root)
            if lock_path is not None
            else None
        )
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    errors = validate_index(
        index,
        manifest,
        expected_candidate_sha=args.candidate_sha,
        sbom_dir=sbom_dir,
        require_all=not args.allow_partial,
        expected_build={
            "feature_digest": expected_feature_digest,
            "abi_version": args.expected_abi_version,
            "features": (
                canonical_feature_set()
                if expected_feature_digest is not None
                else None
            ),
            "lock_packages": lock_packages,
        },
    )
    if errors:
        print("SBOM index rejected:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1
    entries = len(index["entries"])
    print(
        f"SBOM index valid: {entries} artifact(s) bound to "
        f"candidate {args.candidate_sha}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
