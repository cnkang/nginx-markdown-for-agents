"""Regression checks for the mixed-traffic benchmark tool."""

import json
from unittest.mock import Mock

import pytest

from tools.perf import docker_module_benchmark as mixed_base
from tools.perf import mixed_traffic_benchmark as mixed


def test_parse_mix_accepts_integer_ratios():
    assert mixed.parse_mix("95:5") == (95, 5)
    assert mixed.parse_mix(" 50 : 50 ") == (50, 50)
    assert mixed.parse_mix("0:7") == (0, 7)


@pytest.mark.parametrize(
    "text", ["95", "95:5:1", "a:b", "0:0", "-1:5", "1.5:2"]
)
def test_parse_mix_rejects_malformed_ratios(text):
    with pytest.raises(Exception):
        mixed.parse_mix(text)


def test_mix_label_is_stable():
    assert mixed.mix_label(95, 5) == "95_5"
    assert mixed.mix_label(0, 2000) == "0_2000"


@pytest.mark.parametrize("requests", [100, 1000, 2000])
@pytest.mark.parametrize("html_share,markdown_share", [(95, 5), (80, 20), (50, 50)])
def test_build_plan_carries_exact_proportions(
    requests, html_share, markdown_share
):
    plan = mixed.build_plan(requests, html_share, markdown_share, seed=7)

    assert len(plan) == requests
    html_count = plan.count(mixed.HTML_TYPE)
    assert html_count == round(requests * html_share / (html_share + markdown_share))
    assert plan.count(mixed.MARKDOWN_TYPE) == requests - html_count


def test_build_plan_is_reproducible_and_ordered_by_seed():
    first = mixed.build_plan(200, 95, 5, seed=11)
    again = mixed.build_plan(200, 95, 5, seed=11)
    other = mixed.build_plan(200, 95, 5, seed=12)

    assert first == again
    assert first != other


def test_build_plan_supports_a_pure_control_arm():
    plan = mixed.build_plan(50, 0, 50, seed=1)

    assert set(plan) == {mixed.MARKDOWN_TYPE}


def test_summarize_representation_counts_errors():
    summary = mixed.summarize_representation([(0.01, 0.02), None, (0.03, 0.04)], 1.0)

    assert summary["requests"] == 3
    assert summary["succeeded"] == 2
    assert summary["error_rate"] == pytest.approx(1 / 3)
    assert summary["measured_requests_per_second"] == pytest.approx(2.0)
    # Two samples: the p50 index is ceil(2 * 50 / 100) - 1 = 0, so it is the
    # faster sample, not an interpolated midpoint.
    assert summary["latency"]["p50_ms"] == pytest.approx(20.0)


def test_summarize_arm_reports_both_representations():
    samples = {
        mixed.HTML_TYPE: [(0.01, 0.02), (0.01, 0.02)],
        mixed.MARKDOWN_TYPE: [(0.04, 0.05)],
    }

    summary = mixed.summarize_arm(samples, 0.5, 1234)

    assert summary["html"]["succeeded"] == 2
    assert summary["markdown"]["succeeded"] == 1
    assert summary["measured_requests_per_second"] == pytest.approx(6.0)
    assert summary["error_rate"] == 0.0
    assert summary["cpu_usec_delta"] == 1234


def test_ratio_rejects_missing_values():
    assert mixed.ratio(2.0, 4.0) == pytest.approx(0.5)
    assert mixed.ratio(2.0, 0) is None
    assert mixed.ratio(None, 4.0) is None


def test_degradation_compares_html_against_the_control():
    control = {
        "html": {
            "measured_requests_per_second": 100.0,
            "latency": {"p95_ms": 10.0, "p99_ms": 20.0},
            "ttfb": {"p95_ms": 5.0},
        }
    }
    arm = {
        "html": {
            "measured_requests_per_second": 90.0,
            "latency": {"p95_ms": 12.0, "p99_ms": 25.0},
            "ttfb": {"p95_ms": 6.0},
        }
    }

    ratios = mixed.degradation(arm, control)

    assert ratios["html_throughput_ratio"] == pytest.approx(0.9)
    assert ratios["html_p95_latency_ratio"] == pytest.approx(1.2)
    assert ratios["html_p99_latency_ratio"] == pytest.approx(1.25)
    assert ratios["html_p95_ttfb_ratio"] == pytest.approx(1.2)


def test_degradation_is_empty_without_a_control():
    assert mixed.degradation({"html": {}}, {}) == {}


def test_main_writes_control_and_mix_arms(monkeypatch, tmp_path):
    output = tmp_path / "mixed.json"
    monkeypatch.setattr(mixed, "validate_image_reference", lambda value: value)
    # The shared report writer resolves containment against its own module's
    # root, so the test has to move that root, not this module's copy.
    monkeypatch.setattr(mixed_base, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(mixed, "resolve_local_image", lambda reference: "sha256:" + "a" * 64)
    monkeypatch.setattr(
        mixed,
        "docker",
        Mock(
            side_effect=[
                json.dumps(
                    [
                        {
                            "RepoDigests": [],
                            "Architecture": "arm64",
                            "Config": {"Labels": {}},
                        }
                    ]
                ),
                "b" * 64,
                "{}",
            ]
        ),
    )
    measured = []

    def fake_measure(image_id, root, plan, concurrency):
        measured.append(plan)
        return mixed.summarize_arm(
            {accept: [(0.01, 0.02)] for accept in set(plan)}, 0.1, 10
        )

    monkeypatch.setattr(mixed, "measure_arm", fake_measure)

    code = mixed.main(
        [
            "--image=nginx:local",
            "--requests=20",
            "--concurrency=2",
            "--mix=90:10",
            "--output",
            str(output),
        ]
    )

    assert code == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["control_arm"] == "20_0"
    assert set(report["arms"]) == {"20_0", "90_10"}
    assert report["arms"]["20_0"]["html_degradation_vs_control"] == {}
    assert report["arms"]["90_10"]["html_degradation_vs_control"]
    assert len(measured) == 2
    assert measured[0] == [mixed.HTML_TYPE] * 20
