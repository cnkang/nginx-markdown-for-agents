"""Tests for record_observation.py."""

from __future__ import annotations

import pathlib

import pytest

from tools.release.observation import record_observation as recorder
from tools.release.observation.observation_contract import load_rows, validate_text
from tools.release.observation.tests import ledger_fixtures as fixtures

DAY = "2026-12-15"


def _request(**overrides) -> recorder.ObservationRequest:
    kwargs = {
        "run_id": "49300000001",
        "attempt": "1",
        "sha": fixtures.CANDIDATE_SHA,
        "expected_sha": fixtures.CANDIDATE_SHA,
        "tag": fixtures.CANDIDATE_TAG,
        "date_utc": DAY,
        "workflow": "weekly-observation.yml",
        "event": "workflow_dispatch",
        "scope": ("14 fuzz targets", "30-minute soak"),
        "status": "success",
        "recorded_at": "2026-12-15T05:30:00Z",
    }
    kwargs.update(overrides)
    return recorder.ObservationRequest(**kwargs)


def _build(**overrides) -> dict:
    return recorder.build_row(_request(**overrides))


def _argv(ledger: pathlib.Path, *extra: str) -> list[str]:
    return [
        "--ledger",
        str(ledger),
        "--run-id",
        "49300000001",
        "--attempt",
        "1",
        "--sha",
        fixtures.CANDIDATE_SHA,
        "--expected-sha",
        fixtures.CANDIDATE_SHA,
        "--tag",
        fixtures.CANDIDATE_TAG,
        "--date",
        DAY,
        "--workflow",
        "weekly-observation.yml",
        "--scope",
        "14 fuzz targets",
        *extra,
    ]


def test_build_row_matches_the_ledger_field_contract():
    row = _build()

    assert row["date_utc"] == DAY
    assert row["candidate_sha"] == fixtures.CANDIDATE_SHA
    assert row["tag"] == fixtures.CANDIDATE_TAG
    assert row["run_id"] == 49300000001
    assert row["run_attempt"] == 1
    assert row["source"] == "weekly-observation.yml workflow_dispatch"
    assert row["event"] == "workflow_dispatch"
    assert row["head_branch"] == fixtures.CANDIDATE_TAG
    assert row["status"] == "success"
    assert row["scope"] == ["14 fuzz targets", "30-minute soak"]
    assert row["counts_as_observation_day"] is True
    assert row["recorded_at"] == "2026-12-15T05:30:00Z"


def test_appended_row_is_a_valid_one_day_observation(tmp_path):
    ledger = tmp_path / "ledger.jsonl"

    assert recorder.append_row(ledger, _build()) == 1

    text = ledger.read_text(encoding="utf-8")
    result = validate_text(
        text,
        candidate_tag=fixtures.CANDIDATE_TAG,
        expected_sha=fixtures.CANDIDATE_SHA,
    )
    assert result.errors == ()
    assert result.elapsed_days == 1
    assert result.covered_dates == (DAY,)


def test_duplicate_same_day_is_refused(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    recorder.append_row(ledger, _build())

    duplicate = _build(run_id="49300000002", attempt="1")
    with pytest.raises(recorder.RecordError, match="duplicate observation"):
        recorder.append_row(ledger, duplicate)

    rows, errors, _ = load_rows(ledger.read_text(encoding="utf-8"))
    assert errors == []
    assert len(rows) == 1


def test_force_appends_the_duplicate_for_forensics(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    recorder.append_row(ledger, _build())

    assert recorder.append_row(
        ledger, _build(run_id="49300000002", attempt="1"), force=True
    ) == 2

    rows, errors, _ = load_rows(ledger.read_text(encoding="utf-8"))
    assert errors == []
    assert len(rows) == 2


def test_sha_must_match_the_pinned_candidate():
    with pytest.raises(recorder.RecordError, match="pinned candidate SHA"):
        _build(sha=fixtures.OTHER_SHA)


def test_force_does_not_bypass_the_sha_pin(tmp_path, capsys):
    ledger = tmp_path / "ledger.jsonl"

    rc = recorder.main(
        [
            "--ledger",
            str(ledger),
            "--run-id",
            "49300000001",
            "--sha",
            fixtures.OTHER_SHA,
            "--expected-sha",
            fixtures.CANDIDATE_SHA,
            "--tag",
            fixtures.CANDIDATE_TAG,
            "--date",
            DAY,
            "--workflow",
            "weekly-observation.yml",
            "--scope",
            "14 fuzz targets",
            "--force",
        ],
        repo_root=tmp_path,
    )

    assert rc == 1
    assert "pinned candidate SHA" in capsys.readouterr().err
    assert not ledger.exists()


def test_schedule_event_is_refused():
    with pytest.raises(recorder.RecordError, match="default branch"):
        _build(event="schedule")


def test_malformed_existing_ledger_is_not_extended(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text('{"date_utc":"2026-12-14"\n', encoding="utf-8")

    row = _build()
    with pytest.raises(recorder.RecordError, match="invalid rows"):
        recorder.append_row(ledger, row)

    assert ledger.read_text(encoding="utf-8").count("\n") == 1


def test_missing_final_newline_is_repaired(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    fixtures.write_ledger(ledger, [fixtures.observation_row("2026-12-14")])
    ledger.write_text(
        ledger.read_text(encoding="utf-8").rstrip("\n"), encoding="utf-8"
    )

    recorder.append_row(ledger, _build())

    rows, errors, _ = load_rows(ledger.read_text(encoding="utf-8"))
    assert errors == []
    assert len(rows) == 2


def test_failed_run_is_recorded_but_does_not_cover_a_day(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    recorder.append_row(ledger, _build(status="failure"))

    result = validate_text(
        ledger.read_text(encoding="utf-8"),
        candidate_tag=fixtures.CANDIDATE_TAG,
        expected_sha=fixtures.CANDIDATE_SHA,
    )
    assert result.errors == ()
    assert result.elapsed_days == 0
    assert any("status failure" in note for note in result.notes)


def test_main_records_inside_the_repository_root(tmp_path, capsys):
    ledger = tmp_path / "ledger.jsonl"

    assert recorder.main(_argv(ledger), repo_root=tmp_path) == 0

    assert ledger.exists()
    assert f"recorded {DAY} run 49300000001 at {ledger}:1" in capsys.readouterr().out


def test_main_refuses_a_ledger_outside_the_repository_root(tmp_path, capsys):
    root = tmp_path / "repo"
    root.mkdir()
    ledger = tmp_path / "outside.jsonl"

    assert recorder.main(_argv(ledger), repo_root=root) == 1

    assert "escapes root" in capsys.readouterr().err
    assert not ledger.exists()


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"date_utc": "２０２６-12-14"}, "date must be YYYY-MM-DD"),
        ({"date_utc": "2026-12-32"}, "not a calendar day"),
        ({"run_id": "not-a-run"}, "run ID must be a positive integer"),
        ({"attempt": "0"}, "run attempt must be a positive integer"),
        ({"scope": []}, "at least one --scope value"),
        ({"tag": "1.0.0-rc.2"}, "candidate tag must start with 'v'"),
        ({"status": "unknown"}, "status must be one of"),
        ({"workflow": "  "}, "workflow must be a non-empty string"),
    ],
)
def test_malformed_row_input_is_rejected(overrides, message):
    with pytest.raises(recorder.RecordError, match=message):
        _build(**overrides)
