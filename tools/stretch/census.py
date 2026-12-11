#!/usr/bin/env python3
"""Census of tracked files at one git commit.

Directory groups match the 1.0 stretch decision-log recount.
production_lines is c_module_src lines plus rust_src lines.
A line ends at LF (including the LF in CRLF). A bare CR stays within
the line. A nonempty final segment counts without an ending LF.
A symlink counts its target blob, because that
recount read the worktree and followed links. A directory symlink
counts as one entry with zero bytes and lines.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import BinaryIO


FIXTURE_COMMIT = "a5dd35842014759a9a776c9b3f84c3ae7df521fb"
BASELINE_PATH = "perf/baselines/module-baseline-092.json"
PRODUCTION_GROUPS = ("c_module_src", "rust_src")
FUZZ_MANIFEST = "components/rust-converter/fuzz/Cargo.toml"
PROPTEST_MARK = b"proptest!"
GIT_TIMEOUT_SECONDS = 60
TREE_MODE = "040000"
GROUP_ORDER = (
    "c_module_src",
    "c_module_tests",
    "rust_src",
    "rust_converter_other_incl_tests",
    "rust_fuzz",
    "tests_top",
    "tools",
    "docs",
    "perf_meta",
    "perf_probe_payloads",
    "github",
    "other",
    "binary_skipped",
)
_PREFIXES = (
    ("components/nginx-module/src/", "c_module_src"),
    ("components/nginx-module/", "c_module_tests"),
    ("components/rust-converter/src/", "rust_src"),
    ("components/rust-converter/fuzz/", "rust_fuzz"),
    ("components/rust-converter/", "rust_converter_other_incl_tests"),
    ("tests/", "tests_top"),
    ("tools/", "tools"),
    ("docs/", "docs"),
    ("perf/", "perf_meta"),
    (".github/", "github"),
)

_CACHE: dict[str, dict] = {}


class CensusError(Exception):
    """The census could not read the commit it was asked for."""


def fixture_path() -> Path:
    """Return the checked-in a5dd3584 census fixture."""
    return Path(__file__).resolve().parent / "fixtures" / "census-a5dd3584.json"


def directory_group(path: str) -> str:
    """Return the decision-log directory group for one tracked path."""
    *directories, name = path.split("/")
    if name.endswith((".body", ".headers")) or any(
        part == "raw-probes" or part.endswith("-raw-probes") for part in directories
    ):
        return "perf_probe_payloads"
    for prefix, group in _PREFIXES:
        if path.startswith(prefix):
            return group
    return "other"


def text_lines(data: bytes) -> int:
    """Count lines. A final segment counts unless the blob ends in LF."""
    if not data:
        return 0
    lines = data.count(b"\n")
    if not data.endswith(b"\n"):
        lines += 1
    return lines


def repo_root() -> Path:
    """Return the git work tree that contains this script."""
    start = Path(__file__).resolve().parent
    raw = _git(start, "rev-parse", "--show-toplevel")
    return Path(os.fsdecode(raw.removesuffix(b"\n")))


def head_commit(root: Path) -> str:
    """Return the full HEAD commit id."""
    return _git(root, "rev-parse", "HEAD").decode().strip()


def census_dict(commit: str) -> dict:
    """Build the census report for commit. The caller may mutate the copy."""
    if commit not in _CACHE:
        _CACHE[commit] = _build(commit)
    return copy.deepcopy(_CACHE[commit])


def load_fixture() -> dict:
    """Load the a5dd3584 census fixture."""
    return json.loads(fixture_path().read_text(encoding="utf-8"))


def mismatch(measured: dict, expected: dict) -> list[str]:
    """Return why measured disagrees with expected. Empty means accept."""
    if measured == expected:
        return []
    reasons = _field_reasons(measured, expected)
    reasons.extend(_group_reasons(measured, expected))
    if not reasons:
        reasons.append("census fields differ")
    return reasons


def main(argv: list[str] | None = None) -> int:
    """Print the HEAD census, or check the a5dd3584 fixture."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="compare the a5dd3584 recount to the checked-in fixture",
    )
    args = parser.parse_args(argv)
    try:
        if args.check:
            return _check()
        report = census_dict(head_commit(repo_root()))
    except CensusError as exc:
        print(f"census: {exc}", file=sys.stderr)
        return 1
    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


def _check() -> int:
    measured = census_dict(FIXTURE_COMMIT)
    reasons = mismatch(measured, load_fixture())
    if reasons:
        print("\n".join(reasons), file=sys.stderr)
        return 1
    print(
        "census check ok"
        f" commit={FIXTURE_COMMIT}"
        f" production_lines={measured['production_lines']}"
    )
    return 0


def _build(commit: str) -> dict:
    root = repo_root()
    entries = _list_tree(root, commit)
    # Keep batch contents on disk so memory does not grow with the tree size.
    with tempfile.TemporaryFile() as batch:
        blob_ids = (sha for mode, sha, _path in entries if mode != TREE_MODE)
        offsets = _index_blobs(root, blob_ids, batch)

        def read_blob(sha: str) -> bytes:
            offset, size = offsets[sha]
            batch.seek(offset)
            return batch.read(size)

        return _report(commit, entries, read_blob)


def _scan_entries(
    entries: list[tuple[str, str, str]],
    by_path: dict,
    read_blob: Callable[[str], bytes],
) -> tuple[dict, int]:
    buckets = {group: {"files": 0, "lines": 0, "bytes": 0} for group in GROUP_ORDER}
    proptest_files = 0
    for mode, _sha, path in entries:
        if mode == TREE_MODE:
            continue
        data = _file_bytes(path, by_path, read_blob)
        _add_file(buckets, path, data)
        if path.endswith(".rs") and PROPTEST_MARK in data and b"\0" not in data:
            proptest_files += 1
    return buckets, proptest_files


def _baseline_sha(by_path: dict, commit: str) -> str:
    try:
        return by_path[BASELINE_PATH][1]
    except KeyError as exc:
        raise CensusError(f"{BASELINE_PATH} is not in the tree at {commit}") from exc


def _report(
    commit: str,
    entries: list[tuple[str, str, str]],
    read_blob: Callable[[str], bytes],
) -> dict:
    by_path = {path: (mode, sha) for mode, sha, path in entries}
    by_path[""] = (TREE_MODE, "")
    buckets, proptest_files = _scan_entries(entries, by_path, read_blob)
    groups = [{"group": name, **buckets[name]} for name in GROUP_ORDER]
    by_name = {row["group"]: row["lines"] for row in groups}
    baseline_sha = _baseline_sha(by_path, commit)
    return {
        "commit": commit,
        "groups": groups,
        "production_lines": sum(by_name[name] for name in PRODUCTION_GROUPS),
        "tracked_lines": sum(row["lines"] for row in groups),
        "tracked_files": sum(row["files"] for row in groups),
        "proptest_files": proptest_files,
        "fuzz_targets": _count_fuzz_targets(by_path, read_blob),
        "baseline_092": _baseline_identity(read_blob(baseline_sha)),
    }


def _add_file(buckets: dict, path: str, data: bytes) -> None:
    if b"\0" in data:
        group = "binary_skipped"
        lines = 0
    else:
        group = directory_group(path)
        lines = text_lines(data)
    bucket = buckets[group]
    bucket["files"] += 1
    bucket["lines"] += lines
    bucket["bytes"] += len(data)


def _file_bytes(path: str, by_path: dict, read_blob: Callable[[str], bytes]) -> bytes:
    visited = set()
    while path not in visited:
        try:
            mode, sha = by_path[path]
        except KeyError as exc:
            raise CensusError(f"symlink target is not in the tree: {path}") from exc
        if mode == TREE_MODE:
            return b""
        data = read_blob(sha)
        if mode != "120000":
            return data
        visited.add(path)
        target = data.decode("utf-8", errors="surrogateescape")
        path = _join_link(path, target)
    raise CensusError(f"symlink cycle at {path}")


def _join_link(path: str, target: str) -> str:
    if target.startswith("/"):
        raise CensusError(f"absolute symlink target at {path}")
    parent = path.rpartition("/")[0]
    joined = f"{parent}/{target}" if parent else target
    parts: list[str] = []
    for part in joined.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if not parts:
                raise CensusError(f"symlink escapes the repo at {path}")
            parts.pop()
            continue
        parts.append(part)
    return "/".join(parts)


def _list_tree(root: Path, commit: str) -> list[tuple[str, str, str]]:
    raw = _git(root, "ls-tree", "-r", "-t", "-z", commit)
    entries = []
    for item in raw.split(b"\0"):
        if not item:
            continue
        meta, path = item.split(b"\t", 1)
        mode, kind, sha = meta.decode().split()
        if kind not in ("blob", "tree"):
            continue
        entries.append((mode, sha, path.decode("utf-8", errors="surrogateescape")))
    return entries


def _index_blobs(
    root: Path, shas: Iterable[str], batch: BinaryIO
) -> dict[str, tuple[int, int]]:
    unique = list(dict.fromkeys(shas))
    if not unique:
        return {}
    _run_git(
        root,
        ("cat-file", "--batch"),
        input=("\n".join(unique) + "\n").encode(),
        stdout=batch,
    )
    batch.seek(0)
    offsets = {}
    for sha in unique:
        parts = batch.readline().split()
        if len(parts) != 3 or parts[:2] != [sha.encode(), b"blob"]:
            raise CensusError(f"invalid cat-file response for blob {sha}")
        size = int(parts[2])
        offsets[sha] = (batch.tell(), size)
        batch.seek(size, os.SEEK_CUR)
        if batch.read(1) != b"\n":
            raise CensusError(f"short cat-file response for {sha}")
    return offsets


def _baseline_identity(data: bytes) -> dict:
    try:
        block = json.loads(data)["module_benchmark"]
        return {
            "git_commit": block["git_commit"],
            "nginx_version": block["nginx_version"],
            "platform": block["platform"],
            "timestamp": block["timestamp"],
        }
    except (KeyError, TypeError, ValueError) as exc:
        raise CensusError(f"{BASELINE_PATH} has no usable benchmark identity") from exc


def _count_fuzz_targets(
    by_path: dict, read_blob: Callable[[str], bytes]
) -> int:
    if FUZZ_MANIFEST not in by_path:
        return 0
    try:
        data = _file_bytes(FUZZ_MANIFEST, by_path, read_blob)
        targets = tomllib.loads(data.decode("utf-8")).get("bin", [])
    except (UnicodeError, tomllib.TOMLDecodeError) as exc:
        raise CensusError(f"invalid fuzz manifest: {FUZZ_MANIFEST}") from exc
    if not isinstance(targets, list) or any(
        not isinstance(target, dict) for target in targets
    ):
        raise CensusError(f"invalid binary target declarations: {FUZZ_MANIFEST}")
    return len(targets)


def _field_reasons(measured: dict, expected: dict) -> list[str]:
    reasons = []
    keys = (
        "commit",
        "production_lines",
        "tracked_lines",
        "tracked_files",
        "proptest_files",
        "fuzz_targets",
    )
    for key in keys:
        if measured.get(key) != expected.get(key):
            reasons.append(
                f"{key} measured {measured.get(key)} fixture {expected.get(key)}"
            )
    if measured.get("baseline_092") != expected.get("baseline_092"):
        reasons.append("baseline_092 differs")
    return reasons


def _group_reasons(measured: dict, expected: dict) -> list[str]:
    measured_rows = {row["group"]: row for row in measured.get("groups", [])}
    expected_rows = {row["group"]: row for row in expected.get("groups", [])}
    reasons = []
    for name in GROUP_ORDER:
        if measured_rows.get(name) != expected_rows.get(name):
            reasons.append(f"group {name} differs")
    return reasons


# These variables override `git -C` or inject configuration that can
# point the census at another repository.
_GIT_LOCATION_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_NAMESPACE",
    "GIT_PREFIX",
    "GIT_CEILING_DIRECTORIES",
    "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_SYSTEM",
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT",
)


def git_env() -> dict[str, str]:
    """Return the environment without inherited repository locations."""
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in _GIT_LOCATION_VARS
    }
    environment["GIT_NO_REPLACE_OBJECTS"] = "1"
    return environment


def _git(root: Path, *args: str) -> bytes:
    return _run_git(root, args).stdout


def _run_git(
    root: Path,
    args: tuple[str, ...],
    *,
    input: bytes | None = None,
    stdout: int | BinaryIO = subprocess.PIPE,
) -> subprocess.CompletedProcess[bytes]:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *args],
            input=input,
            stdout=stdout,
            stderr=subprocess.PIPE,
            check=False,
            env=git_env(),
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise CensusError(
            f"git {' '.join(args)} timed out after {GIT_TIMEOUT_SECONDS}s"
        ) from exc
    if result.returncode != 0:
        err = result.stderr.decode(errors="replace").strip()
        raise CensusError(err or f"git {' '.join(args)} failed")
    return result


if __name__ == "__main__":
    sys.exit(main())
