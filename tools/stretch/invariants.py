#!/usr/bin/env python3
"""Check the eight LTS-R018 invariant rows and their feasibility labels.

proof-feasible needs a function path. counterexample-search needs a reason
and a pointer. unlabeled fails. This check does not add a proof tool.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path


REQUIRED_IDS = tuple(f"lts-r018:{number}" for number in range(1, 9))
SEED_NAME = "invariant_seed.json"
FEASIBLE = "proof-feasible"
SEARCH = "counterexample-search"
LABELS = {FEASIBLE, SEARCH}
GIT_TIMEOUT_SECONDS = 60
STREAM_POSTCOMMIT_TEST = "components/nginx-module/tests/unit/stream_postcommit_test.c"
# Mapping of each invariant to its claim and the test that covers it.
EXPECTED_ROWS = {
    "lts-r018:1": (
        "Headers precede body bytes.",
        "components/nginx-module/tests/unit/stream_commit_test.c",
    ),
    "lts-r018:2": (
        "NGX_AGAIN suspends and resumes without duplicate or overwritten data.",
        STREAM_POSTCOMMIT_TEST,
    ),
    "lts-r018:3": (
        "NGX_DONE is terminal.",
        STREAM_POSTCOMMIT_TEST,
    ),
    "lts-r018:4": (
        "Commit and delivery latches are set only after successful downstream delivery.",
        STREAM_POSTCOMMIT_TEST,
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
    "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_SYSTEM",
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT",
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
        reasons.extend(_label_problems(row, present))
    return reasons


def _label_problems(row: dict, present: set[str]) -> list[str]:
    label = row.get("label")
    row_id = row.get("id")
    if not isinstance(label, str) or label not in LABELS:
        return [f"{row_id} label {label} is not proof-feasible or counterexample-search"]
    if label == FEASIBLE:
        return _function_problems(row_id, row.get("function_path"), present)
    return _search_problems(row_id, row, present)


def _function_problems(row_id: object, function_path: object, present: set[str]) -> list[str]:
    if not isinstance(function_path, str) or function_path.strip() not in present:
        return [f"{row_id} proof-feasible has no function path"]
    return []


def _search_problems(row_id: object, row: dict, present: set[str]) -> list[str]:
    reason = str(row.get("reason") or "").strip()
    pointer = row.get("pointer")
    pointer_text = pointer.strip() if isinstance(pointer, str) else ""
    if not reason or pointer_text not in present:
        return [f"{row_id} counterexample-search needs a reason and an in-repo pointer"]
    return []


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
    for label, count in label_counts(seed).items():
        print(f"label {label} {count}")
    for row in seed["rows"]:
        print(f"{row['id']}\t{row['label']}\t{row['test_path']}")
    return 0


def label_counts(seed: dict) -> dict[str, int]:
    """Count rows by label. Non-string labels are omitted."""
    labels = []
    for row in seed.get("rows", []):
        label = row.get("label")
        if isinstance(label, str) and label:
            labels.append(label)
    return dict(sorted(Counter(labels).items()))


def _present(root: Path, seed: dict) -> set[str]:
    found = set()
    for row in seed.get("rows", []):
        for key in ("test_path", "function_path", "pointer"):
            path = row.get(key)
            if _contained_file(root, path):
                found.add(path.strip())
    return found


def _contained_file(root: Path, raw: object) -> bool:
    """True when raw is a file whose resolved path stays inside root."""
    if not isinstance(raw, str) or "\0" in raw:
        return False
    text = raw.strip()
    if not text or Path(text).is_absolute():
        return False
    root_real = root.resolve()
    try:
        candidate = (root_real / text).resolve()
        candidate.relative_to(root_real)
    except (OSError, ValueError):
        return False
    return candidate.is_file()


def _load_seed() -> dict:
    path = Path(__file__).resolve().parent / SEED_NAME
    if not path.is_file():
        raise InventoryError(f"missing seed {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InventoryError(f"cannot read seed {path}: {exc}") from exc


def _repo_root() -> Path:
    start = Path(__file__).resolve().parent
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in GIT_LOCATION_VARS
    }
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    try:
        result = subprocess.run(
            ["git", "-C", str(start), "rev-parse", "--show-toplevel"],
            capture_output=True,
            env=env,
            check=False,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise InventoryError(
            f"git rev-parse timed out after {GIT_TIMEOUT_SECONDS}s"
        ) from exc
    if result.returncode != 0:
        raise InventoryError(result.stderr.strip() or "git rev-parse failed")
    return Path(result.stdout.removesuffix("\n"))


if __name__ == "__main__":
    sys.exit(main())
