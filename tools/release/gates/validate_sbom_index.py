"""Fail-closed validator for the release SBOM index.

Exit codes: 0 valid, 1 invalid or unreadable input.  The release publication
step calls this before it uploads any asset, so a missing or mis-bound SBOM
stops the release instead of producing evidence-free artifacts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
import tomllib

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.release.gates import (  # noqa: E402
    generate_rust_production_inventory as inventory_source,
)
from tools.release.gates.feature_manifest_digest import (  # noqa: E402
    calculate_feature_manifest_digest,
    canonical_feature_set,
)
from tools.lib.path_validation import validate_filename_strict  # noqa: E402
from tools.release.gates.sbom_index import (  # noqa: E402
    INVENTORY_FAMILIES,
    load_json,
    resolve_within,
    validate_index,
)

# The default path and its validation label share one lock filename.
CARGO_LOCK_NAME = "Cargo.lock"
DEFAULT_CARGO_LOCK = (
    REPO_ROOT / "components" / "rust-converter" / CARGO_LOCK_NAME
)


def load_lock_packages(
    path: pathlib.Path, *, root: pathlib.Path
) -> frozenset[tuple[str, str]]:
    """Return every (name, version) the converter lockfile resolves.

    The inventory must not invent a crate or a version.  The lockfile is the
    build's own resolution evidence, so every claimed identity has to exist in
    it.
    """
    try:
        resolved = resolve_within(path, root, purpose=CARGO_LOCK_NAME)
        # resolved is confined to root by resolve_within (realpath plus
        # commonpath); the analyzer cannot model that helper.
        text = resolved.read_text(encoding="utf-8")  # NOSONAR
        document = tomllib.loads(text)
    except (OSError, UnicodeError) as error:
        raise ValueError(f"unable to read Cargo.lock: {error}") from error
    packages = document.get("package")
    if not isinstance(packages, list) or not packages:
        raise ValueError("Cargo.lock lists no packages")
    identities: set[tuple[str, str]] = set()
    for row in packages:
        if not isinstance(row, dict):
            raise ValueError("Cargo.lock package row is not a table")
        name, version = row.get("name"), row.get("version")
        if not isinstance(name, str) or not isinstance(version, str):
            raise ValueError("Cargo.lock package row has no name and version")
        identities.add((name, version))
    return frozenset(identities)


def _inventory_document_for_source_pass(
    sbom_dir: pathlib.Path, ref: dict
) -> dict:
    """Load one inventory from the bytes whose digest the index records.

    The static pass and this pass must judge the same file contents. Hash the
    bytes, compare them with the index digest, then parse those bytes.
    """
    filename = ref.get("file")
    if not isinstance(filename, str) or not filename:
        raise ValueError("production inventory file name is missing")
    safe_name = validate_filename_strict(
        filename, purpose="production inventory file"
    )
    path = resolve_within(
        sbom_dir / safe_name, sbom_dir, purpose="production inventory"
    )
    # path is confined to sbom_dir by resolve_within (realpath plus
    # commonpath). The analyzer cannot model that helper
    # (pythonsecurity:S2083, pythonsecurity:S8707).
    try:
        raw = path.read_bytes()  # NOSONAR
    except OSError as error:
        raise ValueError(f"unable to read {filename}: {error}") from error
    digest = hashlib.sha256(raw).hexdigest()
    recorded = ref.get("sha256")
    if digest != recorded:
        raise ValueError(
            f"production inventory {filename} sha256 {digest} does not match "
            f"the index record {recorded}"
        )
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"{filename}: invalid inventory JSON: {error}") from error
    if not isinstance(document, dict):
        raise ValueError(f"{filename}: production inventory must be a JSON object")
    return document


def verify_inventory_against_source(
    index: dict, *, sbom_dir: pathlib.Path, candidate_sha: str
) -> list[str]:
    """Rebuild each bound closure from the checked-out tree and compare it.

    A closure digest only proves that a package list matches its own digest.
    Dropping crates and recomputing both digests would still pass, so the gate
    resolves the closure again from the candidate manifest and requires the
    same digest.
    """
    inventory_map = index.get("production_rust_inventory")
    if not isinstance(inventory_map, dict):
        return []
    errors: list[str] = []
    for family in sorted(set(inventory_map) & set(INVENTORY_FAMILIES)):
        ref = inventory_map[family]
        if not isinstance(ref, dict) or not isinstance(ref.get("file"), str):
            continue
        try:
            document = _inventory_document_for_source_pass(sbom_dir, ref)
        except ValueError as error:
            errors.append(str(error))
            continue
        try:
            expected = inventory_source.build_inventory_from_source(
                candidate_sha=candidate_sha,
                features=str(document.get("features", "")),
                family=family,
            )
        except ValueError as error:
            errors.append(
                f"cannot regenerate the {family} production inventory: {error}"
            )
            continue
        if expected["closure_sha256"] != document.get("closure_sha256"):
            errors.append(
                f"the {family} production inventory does not match the "
                f"checked-out build: expected closure {expected['closure_sha256']}, "
                f"found {document.get('closure_sha256')}"
            )
    return errors


def collect_errors(
    args: argparse.Namespace,
    index: dict,
    manifest: dict,
    sbom_dir: pathlib.Path,
    expected_feature_digest: str | None,
    lock_packages: frozenset[tuple[str, str]] | None,
) -> list[str]:
    """Run the static gate, then the source regeneration when requested."""
    errors = validate_index(
        index,
        manifest,
        expected_candidate_sha=args.candidate_sha,
        sbom_dir=sbom_dir,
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
    if errors or not args.verify_inventory_source:
        return errors
    return verify_inventory_against_source(
        index, sbom_dir=sbom_dir, candidate_sha=args.candidate_sha
    )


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
        "--verify-inventory-source",
        action="store_true",
        help=(
            "rebuild each production inventory from the checked-out converter "
            "manifest and require the closure digest to match"
        ),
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
                    DEFAULT_CARGO_LOCK, args.root, purpose=CARGO_LOCK_NAME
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
    errors = collect_errors(
        args,
        index,
        manifest,
        sbom_dir,
        expected_feature_digest,
        lock_packages,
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
