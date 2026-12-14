"""Tests for validate_candidate_observation.py."""

from __future__ import annotations

import json

from tools.release.observation import validate_candidate_observation as validator
from tools.release.observation.tests import ledger_fixtures as fixtures


def _run(path, *extra: str) -> int:
    return validator.main(
        [
            "--ledger",
            str(path),
            "--candidate-tag",
            fixtures.CANDIDATE_TAG,
            "--expected-sha",
            fixtures.CANDIDATE_SHA,
            *extra,
        ]
    )


def test_happy_path_21_day_ledger_is_complete(tmp_path, capsys):
    rows = [fixtures.observation_row(day) for day in fixtures.days(21)]
    path = fixtures.write_ledger(tmp_path / "ledger.jsonl", rows)

    assert _run(path) == 0

    out = capsys.readouterr().out
    assert "covered days: 21" in out
    assert f"covered dates: {fixtures.days(21)[0]} .. {fixtures.days(21)[-1]}" in out
    assert "verdict: COMPLETE" in out


def test_incomplete_window_fails_by_default(tmp_path, capsys):
    rows = [fixtures.observation_row(day) for day in fixtures.days(20)]
    path = fixtures.write_ledger(tmp_path / "ledger.jsonl", rows)

    assert _run(path) == 1

    captured = capsys.readouterr()
    assert "window incomplete: 20 covered day(s) < required 21" in captured.err
    assert "verdict: INCOMPLETE" in captured.out


def test_check_elapsed_reports_incomplete_without_failing(tmp_path, capsys):
    rows = [fixtures.observation_row(day) for day in fixtures.days(20)]
    path = fixtures.write_ledger(tmp_path / "ledger.jsonl", rows)

    assert _run(path, "--check-elapsed") == 0

    captured = capsys.readouterr()
    assert captured.err == ""
    assert "covered days: 20" in captured.out
    assert "verdict: INCOMPLETE" in captured.out


def test_check_elapsed_still_rejects_wrong_sha(tmp_path, capsys):
    rows = [fixtures.observation_row(day) for day in fixtures.days(20)]
    rows.append(
        fixtures.observation_row(
            fixtures.days(21)[20], candidate_sha=fixtures.OTHER_SHA
        )
    )
    path = fixtures.write_ledger(tmp_path / "ledger.jsonl", rows)

    assert _run(path, "--check-elapsed") == 1

    err = capsys.readouterr().err
    assert "does not match the pinned candidate SHA" in err
    assert fixtures.OTHER_SHA in err


def test_main_branch_schedule_row_does_not_move_the_clock(tmp_path, capsys):
    rows = [fixtures.observation_row(day) for day in fixtures.days(20)]
    schedule_day = fixtures.days(21)[20]
    scheduled = fixtures.observation_row(
        schedule_day,
        event="schedule",
        head_branch="main",
        counts_as_observation_day=False,
    )
    scheduled.pop("tag")
    rows.append(scheduled)
    path = fixtures.write_ledger(tmp_path / "ledger.jsonl", rows)

    assert _run(path) == 1

    captured = capsys.readouterr()
    assert "covered days: 20" in captured.out
    assert "scheduled runs execute the default branch" in captured.out
    assert "window incomplete" in captured.err


def test_schedule_row_claiming_to_count_is_rejected(tmp_path, capsys):
    rows = [fixtures.observation_row(day) for day in fixtures.days(21)]
    scheduled = fixtures.observation_row(
        fixtures.days(22)[21],
        event="schedule",
        head_branch="main",
        counts_as_observation_day=True,
    )
    scheduled.pop("tag")
    rows.append(scheduled)
    path = fixtures.write_ledger(tmp_path / "ledger.jsonl", rows)

    assert _run(path, "--check-elapsed") == 1

    err = capsys.readouterr().err
    assert "counts_as_*_observation_day is true but the row cannot cover a day" in err


def test_duplicate_utc_date_is_rejected(tmp_path, capsys):
    rows = [fixtures.observation_row(day) for day in fixtures.days(21)]
    duplicate_day = fixtures.days(21)[5]
    rows.append(
        fixtures.observation_row(duplicate_day, run_id=49999999999, run_attempt=2)
    )
    path = fixtures.write_ledger(tmp_path / "ledger.jsonl", rows)

    assert _run(path, "--check-elapsed") == 1

    err = capsys.readouterr().err
    assert f"duplicate observation for {duplicate_day}" in err
    assert "first recorded at line 6" in err


def test_malformed_json_line_is_rejected(tmp_path, capsys):
    text = fixtures.ledger_text(
        [fixtures.observation_row(day) for day in fixtures.days(21)]
    )
    path = fixtures.write_ledger(
        tmp_path / "ledger.jsonl", text=text + '{"truncated":\n'
    )

    assert _run(path, "--check-elapsed") == 1

    err = capsys.readouterr().err
    assert "line 22: unparsable JSON" in err


def test_missing_required_field_is_rejected(tmp_path, capsys):
    rows = [fixtures.observation_row(day) for day in fixtures.days(21)]
    rows[2].pop("run_id")
    path = fixtures.write_ledger(tmp_path / "ledger.jsonl", rows)

    assert _run(path, "--check-elapsed") == 1

    assert "line 3: missing required field: run_id" in capsys.readouterr().err


def test_missing_candidate_sha_is_rejected(tmp_path, capsys):
    rows = [fixtures.observation_row(day) for day in fixtures.days(21)]
    rows[3].pop("candidate_sha")
    path = fixtures.write_ledger(tmp_path / "ledger.jsonl", rows)

    assert _run(path, "--check-elapsed") == 1

    assert (
        "line 4: missing required field: candidate_sha"
        in capsys.readouterr().err
    )


def test_unbounded_run_id_is_rejected_without_crashing(tmp_path, capsys):
    rows = [fixtures.observation_row(day) for day in fixtures.days(21)]
    rows[0]["run_id"] = "9" * 5000
    path = fixtures.write_ledger(tmp_path / "ledger.jsonl", rows)

    assert _run(path, "--check-elapsed") == 1

    assert (
        "field 'run_id': run ID must be a positive integer"
        in capsys.readouterr().err
    )


def test_invalid_calendar_date_is_rejected(tmp_path, capsys):
    rows = [fixtures.observation_row(day) for day in fixtures.days(21)]
    rows[0]["date_utc"] = "2026-12-32"
    path = fixtures.write_ledger(tmp_path / "ledger.jsonl", rows)

    assert _run(path, "--check-elapsed") == 1

    assert "is not a calendar day" in capsys.readouterr().err


def test_json_output_reports_the_window(tmp_path, capsys):
    rows = [fixtures.observation_row(day) for day in fixtures.days(21)]
    path = fixtures.write_ledger(tmp_path / "ledger.jsonl", rows)

    assert _run(path, "--json") == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["covered_days"] == 21
    assert payload["complete"] is True
    assert payload["ok"] is True
    assert payload["errors"] == []
    assert payload["min_days"] == 21


def test_malformed_candidate_tag_is_rejected(tmp_path, capsys):
    path = fixtures.write_ledger(
        tmp_path / "ledger.jsonl",
        [fixtures.observation_row(day) for day in fixtures.days(21)],
    )

    rc = validator.main(
        [
            "--ledger",
            str(path),
            "--candidate-tag",
            "1.0.0-rc.2",
            "--expected-sha",
            fixtures.CANDIDATE_SHA,
        ]
    )

    assert rc == 1
    assert "candidate tag must start with 'v'" in capsys.readouterr().err


def test_negative_min_days_is_rejected(tmp_path, capsys):
    path = fixtures.write_ledger(tmp_path / "ledger.jsonl", [])
    assert validator.main(
        [
            "--ledger",
            str(path),
            "--candidate-tag",
            fixtures.CANDIDATE_TAG,
            "--expected-sha",
            fixtures.CANDIDATE_SHA,
            "--min-days",
            "-1",
        ]
    ) == 1
    assert "--min-days must be zero or greater" in capsys.readouterr().err
