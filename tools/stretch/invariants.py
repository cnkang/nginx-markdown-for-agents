#!/usr/bin/env python3
"""Check the eight LTS-R018 invariant rows and their test paths.

The initial label is unlabeled. A later change may replace that label.
This check does not add a proof tool.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


REQUIRED_IDS = tuple(f"lts-r018:{number}" for number in range(1, 9))
SEED_NAME = "invariant_seed.json"
# Mapping of each invariant to its claim and the test that covers it.
EXPECTED_ROWS = {
    "lts-r018:1": (
        "Headers precede body bytes.",
        "components/nginx-module/tests/unit/stream_commit_test.c",
    ),
    "lts-r018:2": (
        "NGX_AGAIN suspends and resumes without duplicate or overwritten data.",
        "components/nginx-module/tests/unit/stream_postcommit_test.c",
    ),
    "lts-r018:3": (
        "NGX_DONE is terminal.",
        "components/nginx-module/tests/unit/stream_postcommit_test.c",
    ),
    "lts-r018:4": (
        "Commit and delivery latches are set only after successful downstream delivery.",
        "components/nginx-module/tests/unit/stream_postcommit_test.c",
    ),
    "lts-r018:5": (
        "Disconnect, backpressure, subrequest, and cleanup release request-lifetime buffers.",
        "components/nginx-module/tests/unit/stream_replay_test.c",
    ),
    "lts-r018:6": (
        "Allocation, free, NULL, bounds, and overflow stay inside their checks.",
        "components/nginx-module/tests/unit/streaming_replay_overflow_security_test.c",
    ),
    "lts-r018:7": (
        "FFI NULL and empty inputs, panic containment, ownership, and ABI match.",
        "components/rust-converter/tests/ffi_test.rs",
    ),
    "lts-r018:8": (
        "Event-site metrics keep decision and delivery counters separate.",
        "components/nginx-module/tests/unit/metrics_v1_renderer_test.c",
    ),
}


GIT_LOCATION_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
    "GIT_PREFIX",
    "GIT_CEILING_DIRECTORIES",
)


class InventoryError(Exception):
    """The invariant inventory could not be checked."""


def problems(seed: dict, present: set[str]) -> list[str]:
    """Return why the inventory fails. Empty means the eight rows resolve."""
    rows = seed.get("rows", [])
    ids = [row.get("id") for row in rows]
    reasons = []
    if tuple(ids) != REQUIRED_IDS:
        reasons.append("row ids are not the eight LTS-R018 ids")
    for row in rows:
        path = row.get("test_path")
        expected = EXPECTED_ROWS.get(row.get("id"))
        if expected is not None:
            if row.get("claim") != expected[0]:
                reasons.append(f"claim mismatch for {row.get('id')}")
            if path != expected[1]:
                reasons.append(f"test path mismatch for {row.get('id')}")
        if not isinstance(path, str) or path not in present:
            reasons.append(f"missing test path {path}")
    return reasons


def main(argv: list[str] | None = None) -> int:
    """Check the seed against the work tree."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 0 when the eight paths resolve")
    args = parser.parse_args(argv)
    if not args.check:
        print("invariants: pass --check", file=sys.stderr)
        return 2
    try:
        root = _repo_root()
        seed = _load_seed()
        found = _present(root, seed)
    except InventoryError as exc:
        print(f"invariants: {exc}", file=sys.stderr)
        return 1
    reasons = problems(seed, found)
    if reasons:
        print("\n".join(reasons), file=sys.stderr)
        return 1
    print(f"rows {len(seed['rows'])}")
    for row in seed["rows"]:
        print(f"{row['id']}\t{row['label']}\t{row['test_path']}")
    return 0


def _present(root: Path, seed: dict) -> set[str]:
    found = set()
    for row in seed.get("rows", []):
        path = row.get("test_path")
        if not isinstance(path, str) or not path:
            continue
        if Path(path).is_absolute():
            continue
        target = (root / path).resolve()
        if target.is_relative_to(root.resolve()) and target.is_file():
            found.add(path)
    return found


def _load_seed() -> dict:
    path = Path(__file__).resolve().parent / SEED_NAME
    if not path.is_file():
        raise InventoryError(f"missing seed {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _repo_root() -> Path:
    start = Path(__file__).resolve().parent
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in GIT_LOCATION_VARS
    }
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    result = subprocess.run(
        ["git", "-C", str(start), "rev-parse", "--show-toplevel"],
        capture_output=True,
        env=env,
        check=False,
        text=True,
    )
    if result.returncode != 0:
        raise InventoryError(result.stderr.strip() or "git rev-parse failed")
    return Path(result.stdout.strip())


if __name__ == "__main__":
    sys.exit(main())
