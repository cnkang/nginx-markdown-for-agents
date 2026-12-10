#!/usr/bin/env python3
"""Check the eight LTS-R018 invariant rows and their feasibility labels.

proof-feasible needs a function path. counterexample-search needs a reason
and a pointer. unlabeled fails. This check does not add a proof tool.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path


REQUIRED_IDS = tuple(f"lts-r018:{number}" for number in range(1, 9))
SEED_NAME = "invariant_seed.json"
FEASIBLE = "proof-feasible"
SEARCH = "counterexample-search"
LABELS = {FEASIBLE, SEARCH}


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
        if path not in present:
            reasons.append(f"missing test path {path}")
        reasons.extend(_label_problems(row, present))
    return reasons


def _label_problems(row: dict, present: set[str]) -> list[str]:
    label = row.get("label")
    row_id = row.get("id")
    if label not in LABELS:
        return [f"{row_id} label {label} is not proof-feasible or counterexample-search"]
    if label == FEASIBLE:
        function_path = row.get("function_path")
        if not function_path or function_path not in present:
            return [f"{row_id} proof-feasible has no function path"]
        return []
    reason = str(row.get("reason") or "").strip()
    pointer = str(row.get("pointer") or "").strip()
    if not reason or not pointer:
        return [f"{row_id} counterexample-search needs a reason and a pointer"]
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
    """Count rows by label."""
    counts = Counter(row.get("label") for row in seed.get("rows", []))
    return dict(sorted((label, count) for label, count in counts.items() if label))


def _present(root: Path, seed: dict) -> set[str]:
    found = set()
    for row in seed.get("rows", []):
        for key in ("test_path", "function_path"):
            path = row.get(key)
            if path and (root / path).is_file():
                found.add(path)
    return found


def _load_seed() -> dict:
    path = Path(__file__).resolve().parent / SEED_NAME
    if not path.is_file():
        raise InventoryError(f"missing seed {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _repo_root() -> Path:
    start = Path(__file__).resolve().parent
    result = subprocess.run(
        ["git", "-C", str(start), "rev-parse", "--show-toplevel"],
        capture_output=True,
        check=False,
        text=True,
    )
    if result.returncode != 0:
        raise InventoryError(result.stderr.strip() or "git rev-parse failed")
    return Path(result.stdout.strip())


if __name__ == "__main__":
    sys.exit(main())
