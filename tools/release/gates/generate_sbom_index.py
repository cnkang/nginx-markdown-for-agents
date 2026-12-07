"""Build sbom-index.json from release artifacts and their SPDX files.

The release pipeline produces one SPDX JSON document per artifact with syft.
This tool binds each document to the artifact digest from the release manifest
and records the candidate SHA, feature-manifest digest, ABI version, and the
producing run.  It fails when an artifact or an SBOM is missing, so the index
cannot silently cover a subset of the release.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.release.gates.feature_manifest_digest import (  # noqa: E402
    calculate_feature_manifest_digest,
)
from tools.lib.path_validation import validate_read_path  # noqa: E402
from tools.release.gates.sbom_index import (  # noqa: E402
    build_index,
    load_json,
    require_within,
    resolve_within,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build sbom-index.json.")
    parser.add_argument(
        "--root",
        type=pathlib.Path,
        default=pathlib.Path.cwd(),
        help="directory every input and the output must stay inside",
    )
    parser.add_argument("--artifacts", type=pathlib.Path, required=True)
    parser.add_argument("--sboms", type=pathlib.Path, required=True)
    parser.add_argument("--manifest", type=pathlib.Path, required=True)
    parser.add_argument("--candidate-sha", required=True)
    parser.add_argument(
        "--feature-manifest",
        type=pathlib.Path,
        required=True,
        help="official-build-feature-manifest.json; its digest is bound in the index",
    )
    parser.add_argument("--abi-version", type=int, default=None)
    parser.add_argument(
        "--abi-header",
        type=pathlib.Path,
        default=None,
        help="read MARKDOWN_ABI_VERSION from this header instead of --abi-version",
    )
    parser.add_argument("--workflow", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--attempt", type=int, required=True)
    parser.add_argument("--output", type=pathlib.Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    abi_version = args.abi_version
    if args.abi_header is not None:
        import re

        try:
            abi_header_path = validate_read_path(args.abi_header, purpose="ABI header")
            require_within(abi_header_path, args.root, purpose="ABI header")
            # The path is confined to args.root by require_within above.
            abi_text = abi_header_path.read_text(encoding="utf-8")  # NOSONAR
        except (OSError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 1
        match = re.search(r"#define\s+MARKDOWN_ABI_VERSION\s+(\d+)", abi_text)
        if match is None:
            print(
                f"ERROR: MARKDOWN_ABI_VERSION missing from {abi_header_path}",
                file=sys.stderr,
            )
            return 1
        abi_version = int(match.group(1))
    if abi_version is None:
        print("ERROR: pass --abi-version or --abi-header", file=sys.stderr)
        return 1
    try:
        artifacts_dir = resolve_within(
            args.artifacts, args.root, purpose="artifact directory"
        )
        sboms_dir = resolve_within(args.sboms, args.root, purpose="SBOM directory")
        # resolve_within confines every path to args.root, which defaults to
        # the working directory.
        output_path = resolve_within(
            args.output, args.root, purpose="output file", must_exist=False
        )
        manifest = load_json(args.manifest, root=args.root)
        feature_digest = calculate_feature_manifest_digest(
            resolve_within(
                args.feature_manifest, args.root, purpose="feature manifest"
            )
        )
        index = build_index(
            manifest=manifest,
            artifacts_dir=artifacts_dir,
            sboms_dir=sboms_dir,
            binding={
                "candidate_sha": args.candidate_sha,
                "feature_manifest_digest": feature_digest,
                "abi_version": abi_version,
                "workflow": args.workflow,
                "run_id": args.run_id,
                "attempt": args.attempt,
            },
        )
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    output_path.parent.mkdir(parents=True, exist_ok=True)
    # The path is confined to args.root by resolve_within above.
    output_path.write_text(  # NOSONAR
        json.dumps(index, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        f"SBOM index written: {output_path} ({len(index['entries'])} artifact(s), "
        f"feature manifest {feature_digest})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
