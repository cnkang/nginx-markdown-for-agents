"""Regression checks for the repeated-measurement reducer."""

import json

import pytest

from tools.perf import docker_module_benchmark as report_writer
from tools.perf import summarize_repeats as reducer


def report(**overrides):
    """Return one minimal benchmark report."""
    base = {
        "tool": "tools/perf/example.py",
        "image_id": "sha256:" + "a" * 64,
        "module_sha256": "b" * 64,
        "architecture": "arm64",
        "concurrency": 4,
        "scenarios": {
            "html_off": {"requests_per_second": 100.0, "latency": {"p95_ms": 2.0}},
            "html_on": {"requests_per_second": 90.0, "latency": {"p95_ms": 2.2}},
        },
    }
    base.update(overrides)
    return base


def write(tmp_path, name, payload):
    path = tmp_path / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


@pytest.fixture
def reports_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(reducer, "REPORTS_DIR", tmp_path)
    return tmp_path


def test_reduces_each_numeric_leaf_to_median_min_max(reports_dir):
    payloads = [
        report(scenarios={"html_off": {"requests_per_second": value}})
        for value in (100.0, 90.0, 110.0)
    ]
    for index, payload in enumerate(payloads):
        write(reports_dir, f"run-{index}.json", payload)

    reports, identity = reducer.load_reports([f"run-{index}.json" for index in range(3)])
    metrics = reducer.reduce_reports(reports)

    assert identity["architecture"] == "arm64"
    assert metrics["scenarios.html_off.requests_per_second"] == {
        "count": 3,
        "median": 100.0,
        "min": 90.0,
        "max": 110.0,
    }


def test_a_single_report_is_not_a_repeat(reports_dir):
    write(reports_dir, "one.json", report())

    with pytest.raises(reducer.RepeatsError, match="at least two reports"):
        reducer.load_reports(["one.json"])


@pytest.mark.parametrize(
    "override",
    [
        {"image_id": "sha256:" + "c" * 64},
        {"module_sha256": "d" * 64},
        {"architecture": "amd64"},
        {"concurrency": 8},
    ],
)
def test_a_changed_identity_field_is_refused(reports_dir, override):
    write(reports_dir, "first.json", report())
    write(reports_dir, "second.json", report(**override))

    with pytest.raises(reducer.RepeatsError, match="does not repeat"):
        reducer.load_reports(["first.json", "second.json"])


def test_the_differing_field_is_named(reports_dir, capsys):
    write(reports_dir, "first.json", report())
    write(reports_dir, "second.json", report(architecture="amd64"))

    with pytest.raises(reducer.RepeatsError) as error:
        reducer.load_reports(["first.json", "second.json"])

    assert "architecture" in str(error.value)


def test_measurement_values_may_differ(reports_dir):
    write(reports_dir, "first.json", report())
    write(
        reports_dir,
        "second.json",
        report(scenarios={"html_off": {"requests_per_second": 999.0}}),
    )

    reports, _ = reducer.load_reports(["first.json", "second.json"])

    assert len(reports) == 2


@pytest.mark.parametrize(
    "name", ["../etc/passwd", "a/b.json", "report name.json", ""]
)
def test_report_names_cannot_escape_the_directory(reports_dir, name):
    with pytest.raises(ValueError):
        reducer.report_path(name)


def test_report_path_is_relative_to_the_reports_directory(reports_dir):
    assert reducer.report_path("run-1.json") == reports_dir / "run-1.json"


def test_boolean_leaves_are_ignored(reports_dir):
    payload = report()
    payload["scenarios"]["html_off"]["converged"] = True
    metrics = reducer.reduce_reports([payload, payload])

    assert "scenarios.html_off.converged" not in metrics


def test_main_writes_a_summary(reports_dir, monkeypatch):
    # The shared writer resolves containment against its own module root.
    monkeypatch.setattr(report_writer, "REPO_ROOT", reports_dir)
    for index in range(3):
        write(reports_dir, f"run-{index}.json", report(scenarios={"a": {"b": index}}))
    output = reports_dir / "summary.json"

    code = reducer.main(
        ["run-0.json", "run-1.json", "run-2.json", "--output", str(output)]
    )

    assert code == 0
    summary = json.loads(output.read_text(encoding="utf-8"))
    assert summary["repeat_count"] == 3
    assert summary["metrics"]["scenarios.a.b"]["median"] == 1.0


def test_main_refuses_a_missing_report(reports_dir, capsys):
    write(reports_dir, "run-1.json", report())
    output = reports_dir / "summary.json"

    code = reducer.main(["run-1.json", "absent.json", "--output", str(output)])

    assert code == 1
    assert "FAIL" in capsys.readouterr().err
