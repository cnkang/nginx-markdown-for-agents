#!/usr/bin/env python3
"""Validate a candidate-bound observation ledger.

The ledger is the clock that gates GA: it must show a continuous run of days
observed on the candidate's immutable commit.  This validator is deliberately
stricter than "count the success rows" because the RC.2 ledger already
contains a default-branch nightly schedule at the candidate SHA.  That row is
context, not an observation day: GitHub's ``schedule`` trigger always executes
the default branch, so it never exercises the tag ref even when the commit
matches.

Checks (all fail closed):

- every row parses as a JSON object and carries the required fields;
- every row's ``candidate_sha`` (or ``head_sha`` alias) equals the pinned SHA;
- one observation per UTC date, no duplicate days;
- statuses come from the allowed set;
- the covered count is the number of distinct UTC dates with a
  candidate-bound success row, optionally gated on ``--min-days``.

Usage:
    python3 tools/release/observation/validate_candidate_observation.py \
        --candidate-tag v1.0.0-rc.2 \
        --expected-sha fe484b4a1ad3bf44f1c64828dc419a43a74efafd

    # Ask "is the window complete?" without failing on an incomplete window.
    python3 tools/release/observation/validate_candidate_observation.py \
        --candidate-tag v1.0.0-rc.2 \
        --expected-sha fe484b4a1ad3bf44f1c64828dc419a43a74efafd \
        --check-elapsed --json

Exit codes:
    0  ledger valid; the window is complete unless --check-elapsed was given
    1  ledger invalid, candidate identity malformed, or window incomplete
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[2]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "tools"))
sys.path.insert(0, str(SCRIPT_DIR))
from lib.path_validation import validate_read_path  # noqa: E402
from observation_contract import (  # noqa: E402
    DEFAULT_LEDGER_PATH,
    ContractError,
    LedgerValidation,
    validate_text,
)

DEFAULT_LEDGER = DEFAULT_LEDGER_PATH


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ledger",
        type=pathlib.Path,
        default=DEFAULT_LEDGER,
        help="observation ledger JSONL (default: %(default)s)",
    )
    parser.add_argument("--candidate-tag", required=True)
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument(
        "--min-days",
        type=int,
        default=21,
        help="covered days required for a complete window (default: 21)",
    )
    parser.add_argument(
        "--check-elapsed",
        action="store_true",
        help="report an incomplete window without failing; integrity errors "
        "still fail",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit the validation result as one JSON document on stdout",
    )
    return parser


def _payload(
    ledger: pathlib.Path,
    candidate_tag: str,
    expected_sha: str,
    result: LedgerValidation,
    complete: bool,
    min_days: int,
) -> dict:
    return {
        "ledger": str(ledger),
        "candidate_tag": candidate_tag,
        "expected_sha": expected_sha,
        "rows": result.rows,
        "observation_rows": result.observation_rows,
        "summary_rows": result.summary_rows,
        "blank_lines": result.blank_lines,
        "covered_days": result.elapsed_days,
        "covered_dates": list(result.covered_dates),
        "first_covered": result.covered_dates[0] if result.covered_dates else None,
        "last_covered": result.covered_dates[-1] if result.covered_dates else None,
        "span_days": result.span_days,
        "gap_days": result.gap_days,
        "gap_dates": list(result.gap_dates),
        "min_days": min_days,
        "complete": complete,
        "ok": not result.errors and complete,
        "errors": list(result.errors),
        "notes": list(result.notes),
    }


def _print_report(
    ledger: pathlib.Path,
    candidate_tag: str,
    expected_sha: str,
    result: LedgerValidation,
    complete: bool,
    min_days: int,
) -> None:
    print(f"ledger: {ledger}")
    print(f"candidate: {candidate_tag} @ {expected_sha}")
    print(
        f"rows: {result.rows} total ({result.observation_rows} observation, "
        f"{result.summary_rows} summary, {result.blank_lines} blank)"
    )
    print(f"covered days: {result.elapsed_days} (minimum {min_days})")
    if result.covered_dates:
        print(
            f"covered dates: {result.covered_dates[0]} .. "
            f"{result.covered_dates[-1]}"
        )
    else:
        print("covered dates: none")
    if result.span_days:
        print(f"span: {result.span_days} day(s), {result.gap_days} uncovered")
    if result.gap_dates:
        print("uncovered dates: " + ", ".join(result.gap_dates))
    for note in result.notes:
        print(f"note: {note}")
    if result.errors:
        verdict = "INVALID"
    else:
        verdict = "COMPLETE" if complete else "INCOMPLETE"
    print(f"verdict: {verdict}")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.min_days < 0:
        print("FAIL: --min-days must be zero or greater", file=sys.stderr)
        return 1

    try:
        ledger = validate_read_path(args.ledger, purpose="observation ledger")
        text = ledger.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    try:
        result = validate_text(
            text,
            candidate_tag=args.candidate_tag,
            expected_sha=args.expected_sha,
        )
    except ContractError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    complete = result.is_complete(args.min_days)
    if args.json:
        payload = _payload(
            ledger, args.candidate_tag, args.expected_sha, result, complete,
            args.min_days,
        )
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        _print_report(
            ledger, args.candidate_tag, args.expected_sha, result, complete,
            args.min_days,
        )

    for error in result.errors:
        print(f"FAIL: {error}", file=sys.stderr)
    if result.errors:
        return 1
    if not complete and not args.check_elapsed:
        print(
            f"FAIL: window incomplete: {result.elapsed_days} covered day(s) "
            f"< required {args.min_days}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
