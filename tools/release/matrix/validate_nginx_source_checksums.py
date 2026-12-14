#!/usr/bin/env python3
"""Require a pinned source checksum for every nginx.org matrix version.

The matrix updater may add a row for a newly published NGINX release, and the
release workflow then downloads that release's source tarball and verifies it
against ``packaging/checksums.sha256``.  If the checksum entry is missing the
build fails closed, but only after the release run has already started.

This check moves that failure to the matrix change itself: a matrix row whose
``source`` is ``nginx.org`` must have an ``nginx-<version>`` entry with a valid
SHA256 in the checksum table.  Distro and container rows are exempt, because
they are pinned by package revision or image digest instead.

Usage:
    python3 tools/release/matrix/validate_nginx_source_checksums.py

Exit codes:
    0  Every nginx.org matrix version has a pinned checksum
    1  A version, entry, or input is missing or malformed
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[2]
sys.path.insert(0, str(REPO_ROOT))
from tools.lib.path_validation import validate_read_path  # noqa: E402

DEFAULT_MATRIX = REPO_ROOT / "tools" / "release-matrix.json"
DEFAULT_CHECKSUMS = REPO_ROOT / "packaging" / "checksums.sha256"
NGINX_ORG_SOURCE = "nginx.org"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ENTRY_RE = re.compile(r"^(?P<digest>[0-9a-fA-F]{64})[ \t]+(?P<identifier>\S+)$")


class ChecksumTableError(RuntimeError):
    """Raised when the checksum table itself cannot be trusted."""


def load_matrix_versions(path):
    """Return the sorted set of nginx.org versions the matrix will build."""
    # NOSONAR(S8707): validate_read_path resolves the CLI path, rejects
    # traversal, and confines the read to the repository tree; the flagged
    # argument is the already-validated handle, not the raw input.
    validated = validate_read_path(path, purpose="release matrix")
    matrix = json.loads(validated.read_text(encoding="utf-8"))
    entries = matrix.get("entries")
    if not isinstance(entries, list):
        raise ChecksumTableError("release matrix must carry an entries list")
    versions = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ChecksumTableError("release matrix entry must be an object")
        if entry.get("source") != NGINX_ORG_SOURCE:
            continue
        version = entry.get("nginx_version")
        if not isinstance(version, str) or not version:
            raise ChecksumTableError("nginx.org matrix entry without nginx_version")
        versions.add(version)
    return versions


def load_checksums(path):
    """Return the identifier -> digest map from the checksum table."""
    # NOSONAR(S8707): see load_matrix_versions; the same validated handle is
    # read here, and the table is a repository file, not operator input.
    validated = validate_read_path(path, purpose="checksum table")
    checksums = {}
    for number, line in enumerate(
        validated.read_text(encoding="utf-8").splitlines(), start=1
    ):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = ENTRY_RE.match(stripped)
        if match is None:
            raise ChecksumTableError(
                f"{validated.name}:{number}: expected '<sha256>  <identifier>'"
            )
        identifier = match.group("identifier")
        digest = match.group("digest").lower()
        if not SHA256_RE.match(digest):
            raise ChecksumTableError(
                f"{validated.name}:{number}: invalid SHA256 digest for {identifier}"
            )
        # Two entries for one identifier would let a stale hash win depending on
        # lookup order, so a conflicting duplicate is an error.
        if identifier in checksums and checksums[identifier] != digest:
            raise ChecksumTableError(
                f"{validated.name}:{number}: conflicting digests for {identifier}"
            )
        checksums[identifier] = digest
    return checksums


def missing_versions(versions, checksums):
    """Return the sorted versions that have no ``nginx-<version>`` entry."""
    return sorted(
        version for version in versions if f"nginx-{version}" not in checksums
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=pathlib.Path, default=DEFAULT_MATRIX)
    parser.add_argument("--checksums", type=pathlib.Path, default=DEFAULT_CHECKSUMS)
    args = parser.parse_args(argv)

    try:
        versions = load_matrix_versions(args.matrix)
        checksums = load_checksums(args.checksums)
    except (OSError, ValueError, ChecksumTableError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1

    missing = missing_versions(versions, checksums)
    if missing:
        print(
            "FAIL: these nginx.org matrix versions have no pinned source "
            "checksum in packaging/checksums.sha256: " + ", ".join(missing),
            file=sys.stderr,
        )
        print(
            "      Add 'sha256  nginx-<version>' after verifying the tarball "
            "against the nginx.org signature.",
            file=sys.stderr,
        )
        return 1
    print(
        f"PASS: {len(versions)} nginx.org matrix versions have pinned source checksums"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
