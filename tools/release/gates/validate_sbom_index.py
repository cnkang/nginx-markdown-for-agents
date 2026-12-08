"""Fail-closed validator for the release SBOM index.

Exit codes: 0 valid, 1 invalid or unreadable input.  The release publication
step calls this before it uploads any asset, so a missing or mis-bound SBOM
stops the release instead of producing evidence-free artifacts.
"""

from __future__ import annotations

import argparse
import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.release.gates.feature_manifest_digest import (  # noqa: E402
    calculate_feature_manifest_digest,
)
from tools.release.gates.sbom_index import (  # noqa: E402
    load_json,
    resolve_within,
    validate_index,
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
        default=None,
        help="directory that holds the SPDX files; enables digest and format checks",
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
        sbom_dir = (
            resolve_within(args.sbom_dir, args.root, purpose="SBOM directory")
            if args.sbom_dir is not None
            else None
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
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    errors = validate_index(
        index,
        manifest,
        expected_candidate_sha=args.candidate_sha,
        sbom_dir=sbom_dir,
        require_all=not args.allow_partial,
        expected_feature_digest=expected_feature_digest,
        expected_abi_version=args.expected_abi_version,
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
