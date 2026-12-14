"""Fixture builders shared by the observation ledger tests."""

from __future__ import annotations

import datetime
import json
import pathlib

from tools.release.observation.observation_contract import validate_text

CANDIDATE_TAG = "v1.0.0-rc.2"
CANDIDATE_SHA = "fe484b4a1ad3bf44f1c64828dc419a43a74efafd"
OTHER_SHA = "bb74a63c" + "0" * 32
START_DATE = datetime.date(2026, 12, 14)


def days(count: int, start: datetime.date = START_DATE) -> list[str]:
    """Return ``count`` consecutive UTC dates starting at ``start``."""
    return [(start + datetime.timedelta(days=index)).isoformat()
            for index in range(count)]


def observation_row(day: str, **overrides) -> dict:
    """Return one valid candidate-bound observation row for ``day``."""
    offset = (datetime.date.fromisoformat(day) - START_DATE).days
    row = {
        "date_utc": day,
        "candidate_sha": CANDIDATE_SHA,
        "tag": CANDIDATE_TAG,
        "run_id": 49300000000 + offset,
        "run_attempt": 1,
        "source": "weekly-observation.yml workflow_dispatch",
        "event": "workflow_dispatch",
        "head_branch": CANDIDATE_TAG,
        "status": "success",
        "scope": ["14 fuzz targets"],
        "counts_as_observation_day": True,
    }
    row.update(overrides)
    return row


def ledger_text(rows: list[dict]) -> str:
    """Serialize rows as compact JSONL."""
    return "".join(
        json.dumps(row, separators=(",", ":")) + "\n" for row in rows
    )


def write_ledger(
    path: pathlib.Path,
    rows: list[dict] | None = None,
    *,
    text: str | None = None,
) -> pathlib.Path:
    """Write a ledger fixture and return its path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if text is not None:
        path.write_text(text, encoding="utf-8")
    else:
        path.write_text(ledger_text(rows or []), encoding="utf-8")
    return path


def validate(rows: list[dict]):
    """Validate serialized rows against the fixture candidate."""
    return validate_text(
        ledger_text(rows),
        candidate_tag=CANDIDATE_TAG,
        expected_sha=CANDIDATE_SHA,
    )
