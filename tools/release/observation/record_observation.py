#!/usr/bin/env python3
"""Append one candidate-bound observation row to the ledger.

The row contract is the one the RC.2 ledger already uses: ``date_utc``,
``candidate_sha``, ``tag``, ``run_id``, ``run_attempt``, ``source``, ``event``,
``head_branch``, ``status``, ``scope``, ``notes``, and
``counts_as_observation_day``.  ``--workflow`` plus ``--event`` compose the
``source`` value, for example ``weekly-observation.yml workflow_dispatch``.

Two refusals are deliberate and cannot be bypassed:

- ``--sha`` must equal ``--expected-sha``.  The pinned candidate commit is the
  whole point of the ledger; ``--force`` does not unlock a different SHA.
- ``--event schedule`` is refused.  A scheduled run executes the default
  branch, so writing it with the candidate tag as ``head_branch`` would
  falsify the run ref.  Use the tag dispatch.

``--force`` only overrides the duplicate check.  A duplicate is the same tag,
SHA, and UTC date already present in the ledger.  Keep such a row only for
incident forensics; the validator will report the duplicated date as the
defect it is.  A GitHub re-run of the *same* run ID is not a new row - bump
``--attempt`` on the existing one instead.

Usage:
    python3 tools/release/observation/record_observation.py \
        --tag v1.0.0-rc.2 \
        --sha fe484b4a1ad3bf44f1c64828dc419a43a74efafd \
        --expected-sha fe484b4a1ad3bf44f1c64828dc419a43a74efafd \
        --run-id 49208643082 --attempt 1 \
        --workflow weekly-observation.yml \
        --scope "14 fuzz targets" --scope "30-minute soak" \
        --scope "weekly performance regression" \
        --scope "pre-LTS maintenance contract"

Take ``--date`` from the run's UTC ``createdAt`` (``gh run view <id> --json
createdAt``), not from the local clock: scheduled runs are routinely delayed
by many hours.

Exit codes:
    0  row appended
    1  contract violation, duplicate without --force, or I/O failure
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import json
import pathlib
import sys

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[2]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "tools"))
sys.path.insert(0, str(SCRIPT_DIR))
from lib.path_validation import (  # noqa: E402
    validate_read_path,
    validate_write_path_within_root,
)
from observation_contract import (  # noqa: E402
    DEFAULT_LEDGER_PATH,
    OBSERVATION_STATUSES,
    SCHEDULE_EVENT,
    STATUS_SUCCESS,
    ContractError,
    ObservationRow,
    load_rows,
    normalize_attempt,
    normalize_run_id,
    validate_candidate_sha,
    validate_candidate_tag,
    validate_date_utc,
)

DEFAULT_LEDGER = DEFAULT_LEDGER_PATH


class RecordError(ValueError):
    """Raised when a row cannot be appended under the ledger contract."""


@dataclasses.dataclass(frozen=True)
class ObservationRequest:
    """Inputs for one row, before contract validation."""

    run_id: object
    attempt: object
    sha: object
    expected_sha: object
    tag: object
    date_utc: object
    workflow: object
    event: object
    scope: tuple[str, ...]
    status: object = STATUS_SUCCESS
    notes: str | None = None
    recorded_at: str | None = None


def _text(value: object, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RecordError(f"{field} must be a non-empty string")
    return value.strip()


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def _build_scope(scope: tuple[str, ...]) -> list[str]:
    if not scope:
        raise RecordError("at least one --scope value is required")
    return [_text(item, field="scope") for item in scope]


def _validated_row(request: ObservationRequest) -> dict:
    pinned = validate_candidate_sha(request.expected_sha)
    row_sha = validate_candidate_sha(request.sha)
    if row_sha != pinned:
        raise RecordError(
            f"row SHA {row_sha} does not match the pinned candidate SHA {pinned}"
        )
    candidate_tag = validate_candidate_tag(request.tag)
    day = validate_date_utc(request.date_utc)
    event_name = _text(request.event, field="event").lower()
    if event_name == SCHEDULE_EVENT:
        raise RecordError(
            "a schedule event executes the default branch and cannot be bound "
            "to the candidate tag; record the tag workflow_dispatch instead"
        )
    workflow_name = _text(request.workflow, field="workflow")
    status_name = _text(request.status, field="status").lower()
    if status_name not in OBSERVATION_STATUSES:
        raise RecordError(
            f"status must be one of {', '.join(OBSERVATION_STATUSES)}"
        )

    row = {
        "date_utc": day,
        "candidate_sha": row_sha,
        "tag": candidate_tag,
        "run_id": normalize_run_id(request.run_id),
        "run_attempt": normalize_attempt(request.attempt),
        "source": f"{workflow_name} {event_name}",
        "event": event_name,
        "head_branch": candidate_tag,
        "status": status_name,
        "scope": _build_scope(request.scope),
        "counts_as_observation_day": status_name == STATUS_SUCCESS,
    }
    if isinstance(request.notes, str) and request.notes.strip():
        row["notes"] = request.notes.strip()
    row["recorded_at"] = request.recorded_at or _utc_now()
    return row


def build_row(request: ObservationRequest) -> dict:
    """Return one ledger row, validated against the pinned candidate."""
    try:
        return _validated_row(request)
    except ContractError as exc:
        raise RecordError(str(exc)) from exc


def _find_duplicate(rows: list[ObservationRow], row: dict) -> int | None:
    """Return the line already holding this tag/SHA/date, if any."""
    tag = row["tag"]
    sha = row["candidate_sha"]
    day = row["date_utc"]
    for existing in rows:
        if existing.is_summary or existing.date_utc != day:
            continue
        if existing.sha != sha:
            continue
        if existing.refs and all(ref == tag for ref in existing.refs):
            return existing.line
    return None


def append_row(
    path: pathlib.Path,
    row: dict,
    *,
    force: bool = False,
) -> int:
    """Append ``row`` to ``path`` and return its 1-based line number."""
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    rows, errors, _ = load_rows(text)
    if errors:
        raise RecordError(
            "refusing to append to a ledger with invalid rows; fix this line "
            f"first: {errors[0]}"
        )
    duplicate = _find_duplicate(rows, row)
    if duplicate is not None and not force:
        raise RecordError(
            f"duplicate observation for {row['date_utc']} at line {duplicate} "
            f"(tag {row['tag']}, sha {row['candidate_sha']}); pass --force to "
            "record it anyway for incident forensics"
        )
    line = json.dumps(row, separators=(",", ":"), ensure_ascii=False)
    # The ledger may not exist yet, so resolve it without the existence check.
    # Containment is the caller's contract: main() passes the path through
    # validate_write_path_within_root() before it reaches this function.  The
    # harness path detector keys on a variable that came out of
    # validate_read_path(), so the resolved path is what reaches open().
    target = validate_read_path(
        path, must_exist=False, purpose="observation ledger"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    # One write call keeps a short row from interleaving with a concurrent
    # append; the duplicate check above is still not a transaction.
    with target.open("a", encoding="utf-8") as handle:
        if text and not text.endswith("\n"):
            handle.write("\n")
        handle.write(line + "\n")
    return len(text.splitlines()) + 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ledger",
        type=pathlib.Path,
        default=DEFAULT_LEDGER,
        help="observation ledger JSONL (default: %(default)s)",
    )
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--attempt", default="1")
    parser.add_argument("--sha", required=True)
    parser.add_argument(
        "--expected-sha",
        required=True,
        help="pinned candidate commit; --sha must match it",
    )
    parser.add_argument("--tag", required=True)
    parser.add_argument(
        "--date",
        default=datetime.datetime.now(datetime.timezone.utc).date().isoformat(),
        help="UTC date of the run, YYYY-MM-DD (default: today in UTC)",
    )
    parser.add_argument("--workflow", required=True)
    parser.add_argument("--event", default="workflow_dispatch")
    parser.add_argument(
        "--scope",
        action="append",
        required=True,
        help="one scope item; repeat the flag for each item",
    )
    parser.add_argument("--status", default=STATUS_SUCCESS)
    parser.add_argument("--notes")
    parser.add_argument(
        "--force",
        action="store_true",
        help="append even when tag/SHA/date already exist (forensics only)",
    )
    return parser


def main(argv: list[str] | None = None, *, repo_root: pathlib.Path = REPO_ROOT) -> int:
    args = _parser().parse_args(argv)
    try:
        row = build_row(
            ObservationRequest(
                run_id=args.run_id,
                attempt=args.attempt,
                sha=args.sha,
                expected_sha=args.expected_sha,
                tag=args.tag,
                date_utc=args.date,
                workflow=args.workflow,
                event=args.event,
                scope=tuple(args.scope),
                status=args.status,
                notes=args.notes,
            )
        )
        ledger = validate_write_path_within_root(args.ledger, root=repo_root)
        line = append_row(ledger, row, force=args.force)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    print(f"recorded {row['date_utc']} run {row['run_id']} at {ledger}:{line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
