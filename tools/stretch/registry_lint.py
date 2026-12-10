#!/usr/bin/env python3
"""Lint the bounded bug registry.

A closed class may not keep an unclassified row or a gap. An open class
may stay unclassified. The scope stays bounded. all-commits fails.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


SEED_NAME = "registry_seed.json"
CLOSED = {"property", "existing_test", "not_a_behavior", "counterexample"}
OPEN_ROW = {None, "", "unclassified", "gap"}


def problems(seed: dict) -> list[str]:
    """Return lint failures. Empty means the seed is acceptable."""
    reasons = []
    if seed.get("scope") != "bounded":
        reasons.append("scope is not bounded")
    status = seed.get("class_status")
    if not isinstance(status, dict):
        reasons.append("class_status is missing")
        return reasons
    rows = seed.get("rows") or []
    for name, state in status.items():
        if state == "open":
            continue
        if state != "closed":
            reasons.append(f"{name} status {state} is not open or closed")
            continue
        reasons.extend(_closed_problems(name, rows))
    return reasons


def closed_classes(seed: dict) -> list[str]:
    """Class names the seed marks closed, in sorted order."""
    status = seed.get("class_status") or {}
    return sorted(name for name, state in status.items() if state == "closed")


def main(argv: list[str] | None = None) -> int:
    """Check the registry seed."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 0 when the seed passes")
    args = parser.parse_args(argv)
    if not args.check:
        print("registry_lint: pass --check", file=sys.stderr)
        return 2
    seed = json.loads(_seed_path().read_text(encoding="utf-8"))
    reasons = problems(seed)
    if reasons:
        print("\n".join(reasons), file=sys.stderr)
        return 1
    closed = closed_classes(seed)
    print(f"scope {seed.get('scope')}")
    print(f"closed {len(closed)}")
    for name in closed:
        print(f"class {name} closed")
    return 0


def _closed_problems(name: str, rows: list[dict]) -> list[str]:
    group = [row for row in rows if row.get("class") == name]
    if not group:
        return [f"closed class {name} has a gap"]
    reasons = []
    for row in group:
        disposition = row.get("disposition")
        if disposition in OPEN_ROW:
            reasons.append(f"{row.get('id')} is unclassified in closed class {name}")
        elif disposition not in CLOSED:
            reasons.append(f"{row.get('id')} disposition {disposition} is not a closed disposition")
    return reasons


def _seed_path() -> Path:
    return Path(__file__).resolve().parent / SEED_NAME


if __name__ == "__main__":
    sys.exit(main())
