#!/usr/bin/env python3
"""Check the eight LTS-R018 invariant rows and their test paths.

The initial label is unlabeled. A later change may replace that label.
This check does not add a proof tool.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


REQUIRED_IDS = tuple(f"lts-r018:{number}" for number in range(1, 9))
SEED_NAME = "invariant_seed.json"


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
