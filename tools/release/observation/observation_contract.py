"""Contract for candidate-bound observation ledger rows.

A row is one GitHub Actions run that observed a release candidate.  The
existing RC.2 ledger (``docs/evidence/1.0.0-rc.2/post-publication/
observation-ledger.jsonl``) stores these fields:

    date_utc       UTC date of the run (YYYY-MM-DD)
    candidate_sha  40-character lowercase commit SHA the run executed
    source         "<workflow> <event>", e.g. "weekly-observation.yml
                   workflow_dispatch"
    run_id         GitHub Actions run ID
    event          GitHub event that triggered the run
    head_branch    ref the run checked out
    status         success / failure / cancelled (IN_PROGRESS for the
                   one window-summary row)
    scope          list of what the run exercised
    notes          optional free text
    counts_as_rc2_observation_day
                   optional boolean saying whether the row covers a day

Two aliases are accepted on read so the validator also works on rows exported
straight from ``gh run view --json``:

- ``head_sha`` is accepted as a synonym for ``candidate_sha``.  Both may be
  present but must agree.
- ``tag`` and ``ref`` are accepted alongside ``head_branch``.  All present run
  refs must agree, and only a row whose refs all equal the candidate tag can
  cover a day.

Coverage rule
-------------
A row covers one UTC day when all of these hold:

1. it is not a window-summary row (status ``in_progress``);
2. ``status`` is ``success``;
3. its SHA equals the pinned candidate SHA;
4. its event is not ``schedule`` and its refs name the candidate tag;
5. no ``counts_as_*_observation_day`` flag is explicitly ``false``.

Rule 4 is the important one.  GitHub's ``schedule`` trigger always executes the
default branch, so a scheduled run can never be a candidate observation - even
when the default branch happens to point at the candidate commit.  That is
exactly the RC.2 ledger's 2026-12-12 row: a nightly schedule at ``fe484b4a``
while ``main`` was there, recorded with ``counts_as_rc2_observation_day:
false``.  It is kept as context and must not move the clock.

A false count flag is honored because it can only shrink the window.  A true
count flag on a row that fails rules 1-4 is an error: that is the shape of a
row trying to pass a default-branch run off as candidate evidence.

Duplicates
----------
One observation per UTC date.  A GitHub re-run of the same run ID is an
attempt bump on the existing row (``run_attempt``), not a new row.  A second
dispatch on a date that already has an observation row is a duplicate and is
rejected; ``record_observation.py --force`` exists to preserve such a row for
incident forensics, and the validator then reports the duplicate as the defect
it is.
"""

from __future__ import annotations

import dataclasses
import datetime
import json
import pathlib
import re
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
if str(REPO_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tools"))
from lib.semver import is_release_version  # noqa: E402

SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$", re.ASCII)
DATE_PATTERN = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$", re.ASCII)

STATUS_SUCCESS = "success"
OBSERVATION_STATUSES = ("success", "failure", "cancelled")
SUMMARY_STATUSES = frozenset({"in_progress"})
ALLOWED_STATUSES = OBSERVATION_STATUSES + tuple(sorted(SUMMARY_STATUSES))

SHA_FIELDS = ("candidate_sha", "head_sha")
REF_FIELDS = ("tag", "head_branch", "ref")
COUNT_FLAG_PREFIX = "counts_as_"
COUNT_FLAG_SUFFIX = "observation_day"
SCHEDULE_EVENT = "schedule"

# Gap enumeration is a convenience for humans; never walk a hostile range.
MAX_GAP_DATES = 31
MAX_GAP_SCAN_DAYS = 400

# The RC.2 ledger is the only candidate ledger in the tree today.  Both tools
# default here so a bare invocation reads and writes the same record.
DEFAULT_LEDGER_PATH = (
    REPO_ROOT
    / "docs"
    / "evidence"
    / "1.0.0-rc.2"
    / "post-publication"
    / "observation-ledger.jsonl"
)


class ContractError(ValueError):
    """Raised when a caller-supplied value breaks the observation contract."""


@dataclasses.dataclass(frozen=True)
class ObservationRow:
    """One parsed ledger line, normalized for validation."""

    line: int
    status: str
    is_summary: bool
    date_utc: str | None = None
    sha: str | None = None
    refs: tuple[str, ...] = ()
    event: str | None = None
    count_flag: bool | None = None


@dataclasses.dataclass(frozen=True)
class LedgerValidation:
    """Result of validating a whole ledger against one candidate."""

    rows: int
    observation_rows: int
    summary_rows: int
    blank_lines: int
    covered_dates: tuple[str, ...]
    span_days: int
    gap_days: int
    gap_dates: tuple[str, ...]
    errors: tuple[str, ...]
    notes: tuple[str, ...]

    @property
    def elapsed_days(self) -> int:
        """Number of distinct UTC dates covered by candidate-bound successes."""
        return len(self.covered_dates)

    def is_complete(self, min_days: int) -> bool:
        """Return whether the covered window meets the required minimum."""
        return self.elapsed_days >= min_days


def validate_candidate_tag(value: object) -> str:
    """Return the candidate tag when it is ``v<semver>``, else raise."""
    if not isinstance(value, str) or not value.startswith("v"):
        raise ContractError(
            "candidate tag must start with 'v', for example v1.0.0-rc.2"
        )
    if not is_release_version(value[1:]):
        raise ContractError(
            f"candidate tag {value!r} is not v<major>.<minor>.<patch> with an "
            "optional prerelease suffix"
        )
    return value


def validate_candidate_sha(value: object) -> str:
    """Return the SHA when it is 40 lowercase hex characters, else raise."""
    if not isinstance(value, str) or not SHA_PATTERN.fullmatch(value):
        raise ContractError(
            "candidate SHA must be exactly 40 lowercase hexadecimal characters"
        )
    return value


def validate_date_utc(value: object) -> str:
    """Return the UTC date when it is a real ``YYYY-MM-DD`` day, else raise."""
    if not isinstance(value, str) or not DATE_PATTERN.fullmatch(value):
        raise ContractError("date must be YYYY-MM-DD")
    try:
        datetime.date.fromisoformat(value)
    except ValueError as exc:
        raise ContractError(f"date {value!r} is not a calendar day") from exc
    return value


def _positive_int(value: object, label: str) -> int:
    """Return a positive integer from an int or digit string."""
    message = f"{label} must be a positive integer"
    if isinstance(value, bool):
        raise ContractError(message)
    if isinstance(value, int):
        if value > 0:
            return value
        raise ContractError(message)
    if isinstance(value, str) and value.isdigit():
        # A hostile ledger can carry more digits than int() accepts.
        try:
            number = int(value)
        except ValueError as exc:
            raise ContractError(message) from exc
        if number > 0:
            return number
    raise ContractError(message)


def normalize_run_id(value: object) -> int:
    """Return a positive GitHub run ID from an int or digit string."""
    return _positive_int(value, "run ID")


def normalize_attempt(value: object) -> int:
    """Return a positive run attempt number from an int or digit string."""
    return _positive_int(value, "run attempt")


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _text(value: object) -> str | None:
    """Return the stripped string, or None when it is missing or blank."""
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _parse_sha(raw: dict, issues: list[str]) -> str | None:
    found: list[str] = []
    for field in SHA_FIELDS:
        if field not in raw:
            continue
        value = raw[field]
        if not isinstance(value, str) or not SHA_PATTERN.fullmatch(value):
            issues.append(
                f"field {field!r} must be 40 lowercase hexadecimal characters"
            )
            continue
        found.append(value)
    if not found:
        return None
    if len(set(found)) > 1:
        issues.append("candidate_sha and head_sha disagree")
        return None
    return found[0]


def _parse_refs(
    raw: dict, issues: list[str], *, required: bool
) -> tuple[str, ...]:
    refs: list[str] = []
    for field in REF_FIELDS:
        if field not in raw:
            continue
        value = _text(raw[field])
        if value is None:
            issues.append(f"field {field!r} must be a non-empty string")
            continue
        refs.append(value)
    if not refs:
        if required:
            issues.append("missing required field: tag or head_branch")
    elif len(set(refs)) > 1:
        issues.append(
            "run refs disagree: " + ", ".join(repr(ref) for ref in sorted(set(refs)))
        )
    return tuple(refs)


def _parse_count_flag(raw: dict, issues: list[str]) -> bool | None:
    flags: list[bool] = []
    for key, value in raw.items():
        if not (key.startswith(COUNT_FLAG_PREFIX) and key.endswith(COUNT_FLAG_SUFFIX)):
            continue
        if not isinstance(value, bool):
            issues.append(f"field {key!r} must be a boolean")
            continue
        flags.append(value)
    if not flags:
        return None
    if len(set(flags)) > 1:
        issues.append("counts_as_*_observation_day flags disagree")
        return None
    return flags[0]


def _parse_status(raw: dict, issues: list[str]) -> tuple[str, bool]:
    value = _text(raw.get("status"))
    if value is None:
        issues.append("missing required field: status")
        return "", False
    status = value.lower()
    if status not in ALLOWED_STATUSES:
        issues.append(
            f"status {value!r} is not one of {', '.join(ALLOWED_STATUSES)}"
        )
        return status, False
    return status, status in SUMMARY_STATUSES


def _parse_date(raw: dict, issues: list[str], *, required: bool) -> str | None:
    if "date_utc" not in raw:
        if required:
            issues.append("missing required field: date_utc")
        return None
    try:
        return validate_date_utc(raw["date_utc"])
    except ContractError as exc:
        issues.append(f"field 'date_utc' {exc}")
        return None


def _parse_observation_fields(
    raw: dict, issues: list[str], *, sha: str | None
) -> None:
    """Check the fields only an observation row must carry."""
    if sha is None and not any(field in raw for field in SHA_FIELDS):
        issues.append("missing required field: candidate_sha")
    if "run_id" not in raw:
        issues.append("missing required field: run_id")
    else:
        try:
            normalize_run_id(raw["run_id"])
        except ContractError as exc:
            issues.append(f"field 'run_id': {exc}")
    if "run_attempt" in raw:
        try:
            normalize_attempt(raw["run_attempt"])
        except ContractError as exc:
            issues.append(f"field 'run_attempt': {exc}")
    if "source" not in raw:
        issues.append("missing required field: source")
    elif not _is_text(raw["source"]):
        issues.append("field 'source' must be a non-empty string")
    if "scope" not in raw:
        issues.append("missing required field: scope")
    elif not isinstance(raw["scope"], list) or not raw["scope"]:
        issues.append("field 'scope' must be a non-empty list of strings")
    elif not all(_is_text(item) for item in raw["scope"]):
        issues.append("field 'scope' must contain only non-empty strings")


def parse_row(raw: dict, line: int) -> tuple[ObservationRow, list[str]]:
    """Parse one decoded JSON object into a row plus its field-level issues."""
    issues: list[str] = []
    status, is_summary = _parse_status(raw, issues)
    date_utc = _parse_date(raw, issues, required=not is_summary)
    sha = _parse_sha(raw, issues)
    refs = _parse_refs(raw, issues, required=not is_summary)
    count_flag = _parse_count_flag(raw, issues)

    event = None
    if "event" in raw:
        event = _text(raw["event"])
        if event is None:
            issues.append("field 'event' must be a non-empty string")
        else:
            event = event.lower()

    if not is_summary:
        _parse_observation_fields(raw, issues, sha=sha)

    row = ObservationRow(
        line=line,
        status=status,
        is_summary=is_summary,
        date_utc=date_utc,
        sha=sha,
        refs=refs,
        event=event,
        count_flag=count_flag,
    )
    return row, issues


def load_rows(text: str) -> tuple[list[ObservationRow], list[str], int]:
    """Decode JSONL text into rows, line-numbered issues, and blank count."""
    rows: list[ObservationRow] = []
    errors: list[str] = []
    blank = 0
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            blank += 1
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(
                f"line {number}: unparsable JSON ({exc.msg} at column {exc.colno})"
            )
            continue
        if not isinstance(raw, dict):
            errors.append(f"line {number}: row must be a JSON object")
            continue
        row, issues = parse_row(raw, number)
        errors.extend(f"line {number}: {issue}" for issue in issues)
        rows.append(row)
    return rows, errors, blank


def _candidate_binding(row: ObservationRow, candidate_tag: str) -> tuple[bool, str]:
    """Return whether the run refs bind this row to the candidate tag."""
    if row.event == SCHEDULE_EVENT:
        return False, (
            "scheduled runs execute the default branch, not the candidate tag"
        )
    if not row.refs:
        return False, "row has no run ref"
    foreign = sorted({ref for ref in row.refs if ref != candidate_tag})
    if foreign:
        return False, (
            f"run ref {foreign[0]!r} is not the candidate tag {candidate_tag!r}"
        )
    return True, ""


def _gap_report(covered: tuple[str, ...]) -> tuple[int, int, tuple[str, ...]]:
    """Return (span_days, gap_days, first gap dates) for covered dates."""
    if not covered:
        return 0, 0, ()
    first = datetime.date.fromisoformat(covered[0])
    last = datetime.date.fromisoformat(covered[-1])
    span = (last - first).days + 1
    present = set(covered)
    gap_days = span - len(present)
    if span > MAX_GAP_SCAN_DAYS:
        return span, gap_days, ()
    gaps = tuple(
        day.isoformat()
        for day in (first + datetime.timedelta(days=offset) for offset in range(span))
        if day.isoformat() not in present
    )
    return span, gap_days, gaps[:MAX_GAP_DATES]


def _check_row_identity(
    row: ObservationRow, tag: str, sha: str
) -> tuple[bool, str | None]:
    """Return (row can be admitted, identity error) for one row."""
    if row.is_summary:
        if row.sha is not None and row.sha != sha:
            return False, (
                f"line {row.line}: head_sha {row.sha} does not match the "
                f"pinned candidate SHA {sha}"
            )
        return False, None

    # A missing or malformed SHA already produced a field error in the parser.
    if row.sha is None:
        return False, None
    if row.sha != sha:
        return False, (
            f"line {row.line}: head_sha {row.sha} does not match the pinned "
            f"candidate SHA {sha}"
        )
    # schedule always executes the default branch; a tag ref here is a lie.
    if row.event == SCHEDULE_EVENT and tag in row.refs:
        return False, (
            f"line {row.line}: a schedule event cannot run on the candidate "
            f"tag ref {tag!r}"
        )
    return True, None


def _admit_observation(
    row: ObservationRow,
    tag: str,
    first_seen: dict[str, int],
    errors: list[str],
    notes: list[str],
) -> str | None:
    """Return the covered date when the row counts, recording why if not."""
    if row.date_utc is None:
        return None
    if row.date_utc in first_seen:
        errors.append(
            f"line {row.line}: duplicate observation for {row.date_utc} "
            f"(first recorded at line {first_seen[row.date_utc]})"
        )
        return None
    first_seen[row.date_utc] = row.line

    bound, reason = _candidate_binding(row, tag)
    if row.count_flag is True and (not bound or row.status != STATUS_SUCCESS):
        detail = reason or f"status {row.status}"
        errors.append(
            f"line {row.line}: counts_as_*_observation_day is true but the "
            f"row cannot cover a day ({detail})"
        )
        return None
    if not bound:
        notes.append(f"line {row.line}: {reason}; row does not cover a day")
        return None
    if row.status != STATUS_SUCCESS:
        notes.append(
            f"line {row.line}: status {row.status}; row does not cover a day"
        )
        return None
    if row.count_flag is False:
        notes.append(
            f"line {row.line}: counts_as_*_observation_day is false; row "
            "does not cover a day"
        )
        return None
    return row.date_utc


def validate_text(
    text: str,
    *,
    candidate_tag: str,
    expected_sha: str,
) -> LedgerValidation:
    """Validate one ledger's text against a pinned candidate identity."""
    tag = validate_candidate_tag(candidate_tag)
    sha = validate_candidate_sha(expected_sha)
    rows, errors, blank = load_rows(text)
    observation_rows = [row for row in rows if not row.is_summary]
    summary_rows = [row for row in rows if row.is_summary]

    notes: list[str] = []
    covered: list[str] = []
    first_seen: dict[str, int] = {}

    for row in rows:
        usable, error = _check_row_identity(row, tag, sha)
        if error is not None:
            errors.append(error)
        if not usable:
            continue
        day = _admit_observation(row, tag, first_seen, errors, notes)
        if day is not None:
            covered.append(day)

    covered_dates = tuple(sorted(covered))
    span, gap_days, gap_dates = _gap_report(covered_dates)
    return LedgerValidation(
        rows=len(rows),
        observation_rows=len(observation_rows),
        summary_rows=len(summary_rows),
        blank_lines=blank,
        covered_dates=covered_dates,
        span_days=span,
        gap_days=gap_days,
        gap_dates=gap_dates,
        errors=tuple(errors),
        notes=tuple(notes),
    )
