#!/usr/bin/env python3
"""Lint the bounded bug registry.

A closed class may not keep an unclassified row or a gap. An open class
may stay unclassified, including when no class is closed. A row whose
class is missing from class_status fails. The seed rows must match the
bounded extract. all-commits fails.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bug_registry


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
    if not isinstance(rows, list):
        reasons.append("seed rows are missing")
        return reasons
    reasons.extend(_undeclared(rows, set(status)))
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


def corpus_problems(seed: dict, extracted: list[dict]) -> list[str]:
    """Fail when the seed rows are not the bounded extract."""
    rows = seed.get("rows")
    if not isinstance(rows, list):
        return ["seed rows are missing"]
    if bug_registry.identity(rows) != bug_registry.identity(extracted):
        return ["seed rows differ from the bounded extract"]
    return []


def main(argv: list[str] | None = None) -> int:
    """Check the registry seed."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 0 when the seed passes")
    args = parser.parse_args(argv)
    if not args.check:
        print("registry_lint: pass --check", file=sys.stderr)
        return 2
    try:
        seed = json.loads(_seed_path().read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"registry_lint: cannot read seed: {exc}", file=sys.stderr)
        return 1
    reasons = problems(seed)
    reasons.extend(_extracted_problems(seed))
    if reasons:
        print("\n".join(reasons), file=sys.stderr)
        return 1
    closed = closed_classes(seed)
    print(f"scope {seed.get('scope')}")
    print(f"closed {len(closed)}")
    for name in closed:
        print(f"class {name} closed")
    return 0


def _undeclared(rows: list, declared: set[str]) -> list[str]:
    reasons = []
    for row in rows:
        if isinstance(row, dict) and row.get("class") in declared:
            continue
        row_id = row.get("id") if isinstance(row, dict) else "row"
        klass = row.get("class") if isinstance(row, dict) else None
        reasons.append(f"{row_id} class {klass} is not in class_status")
    return reasons


def _extracted_problems(seed: dict) -> list[str]:
    try:
        extracted = bug_registry._extract_repo(bug_registry._repo_root())
    except bug_registry.RegistryError as exc:
        return [str(exc)]
    return corpus_problems(seed, extracted)


def _closed_problems(name: str, rows: list[dict]) -> list[str]:
    group = [row for row in rows if isinstance(row, dict) and row.get("class") == name]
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
