# pylint: disable=too-many-lines
# pylint: disable=import-error
# pylint: disable=wrong-import-position
# pylint: disable=protected-access
"""Unit tests for the active module performance evidence release gate.

Covers:
  - GO verdict when all metrics within thresholds
  - NO_GO verdict with specific threshold breach identification
  - Graceful degradation when NGINX_BIN unavailable (non-blocking exit 75)
  - --allow-skip-module flag in blocking mode

Run:
    python3 -m pytest tools/perf/tests/test_evidence_gate.py -q

Requirements: 9.1, 9.3, 9.4
"""

import copy
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import evidence_gate
from evidence_gate import (
    EX_SKIP_NOT_PRESENT,
    _RC_RE,
    _RELEASE_TAG_RE,
    _check_skipped_scenarios,
    _check_missing_scenarios,
    _check_scenario_completion,
    _check_path_coverage,
    _check_environment_compatibility,
    _canonical_baseline_fallback_violations,
    _fallback_rate_consistency_violations,
    _baseline_policy_violations,
    _compute_memory_slope,
    _conservative_normalized_truth_violations,
    _extract_evidence_metrics,
    _extract_memory_points,
    _nginx_bin_available,
    _raw_artifact_binding_violations,
    _scenario_source_environment_violations,
    _sha256_file,
    _strict_json_equal,
    _validate_benchmark_evidence,
    validate_read_path,
    _write_output,
    main,
    parse_args,
)
from threshold_engine import evaluate_module_level


def test_memory_points_require_measured_input_bytes():
    """Scenarios without peak RSS evidence produce no memory points.

    Previously, worker_rss_mb was used as a fallback.  Now peak_rss_bytes
    and baseline_rss_bytes are required — without them, the point is
    None so the gate reports MISSING_EVIDENCE rather than masking
    missing evidence.
    """
    scenarios = [
        {"name": "plain-small", "metrics": {"worker_rss_mb": 12.0}},
        {
            "name": "large-body",
            "metrics": {"worker_rss_mb": 24.0, "input_bytes": 1_048_516},
        },
    ]

    # Neither scenario has peak_rss_bytes/baseline_rss_bytes, so both
    # produce no memory point.
    assert _extract_memory_points(scenarios) == []


def test_memory_points_with_peak_evidence():
    """Scenarios with peak/baseline RSS produce valid memory points."""
    scenarios = [
        {
            "name": "large-body",
            "metrics": {
                "input_bytes": 1_048_516,
                "baseline_rss_bytes": 10 * 1024 * 1024,
                "peak_rss_bytes": 24 * 1024 * 1024,
            },
        },
    ]

    assert _extract_memory_points(scenarios) == [
        (1_048_516.0, 14 * 1024 * 1024),
    ]


@pytest.mark.parametrize("input_bytes", [True, 1.5, "1048516"])
def test_memory_points_reject_non_integer_input_counts(input_bytes):
    """Memory evidence requires an integer byte count, never coercion."""
    scenarios = [{
        "name": "large-body",
        "metrics": {
            "input_bytes": input_bytes,
            "baseline_rss_bytes": 10 * 1024 * 1024,
            "peak_rss_bytes": 24 * 1024 * 1024,
        },
    }]

    assert _extract_memory_points(scenarios) == []


def test_memory_points_prefer_peak_rss_delta():
    """Peak RSS delta is preferred over post-run RSS.

    The point should be (input_bytes, peak - baseline), not
    (input_bytes, worker_rss_mb * 1024 * 1024).
    """
    scenarios = [
        {
            "name": "large-body",
            "metrics": {
                "input_bytes": 1_048_516,
                "baseline_rss_bytes": 10 * 1024 * 1024,
                "peak_rss_bytes": 15 * 1024 * 1024,
                "worker_rss_mb": 24.0,
            },
        },
    ]

    points = _extract_memory_points(scenarios)
    assert len(points) == 1
    assert points[0] == (1_048_516.0, 5 * 1024 * 1024)


def test_memory_points_zero_delta_is_valid_evidence():
    """When peak == baseline (delta=0), the point is (input_bytes, 0.0).

    A delta of 0 is valid evidence (no memory growth), not missing
    evidence.  It must NOT fall back to post-run RSS.
    """
    scenarios = [
        {
            "name": "large-body",
            "metrics": {
                "input_bytes": 1_048_516,
                "baseline_rss_bytes": 10 * 1024 * 1024,
                "peak_rss_bytes": 10 * 1024 * 1024,
                "worker_rss_mb": 10.0,
            },
        },
    ]

    points = _extract_memory_points(scenarios)
    assert len(points) == 1
    assert points[0] == (1_048_516.0, 0.0)


def test_memory_points_no_peak_evidence_returns_none():
    """When peak RSS evidence is absent, returns None (NOT post-run RSS).

    Missing peak evidence must be treated as MISSING_EVIDENCE by the
    gate, not silently masked by falling back to worker_rss_mb.
    """
    scenarios = [
        {
            "name": "large-body",
            "metrics": {
                "input_bytes": 1_048_516,
                "worker_rss_mb": 24.0,
            },
        },
    ]

    points = _extract_memory_points(scenarios)
    assert points == []


def test_memory_points_peak_below_baseline_returns_none():
    """When peak < baseline (sampler error), returns None."""
    scenarios = [
        {
            "name": "large-body",
            "metrics": {
                "input_bytes": 1_048_516,
                "baseline_rss_bytes": 15 * 1024 * 1024,
                "peak_rss_bytes": 10 * 1024 * 1024,
            },
        },
    ]

    points = _extract_memory_points(scenarios)
    assert points == []


def test_memory_slope_is_rss_per_input_byte():
    """Slope is ΔRSS_bytes / Δinput_bytes, not a dimensionless percentage.

    For two points:
      (1 MB input, 1 MB RSS) and (2 MB input, 1.5 MB RSS)
    slope = (1.5 - 1.0) / (2.0 - 1.0) = 0.5 bytes RSS per byte input
    """
    points = [
        (1_048_576.0, 1_048_576.0),
        (2_097_152.0, 1_572_864.0),
    ]
    slope = _compute_memory_slope(points)
    # 0.5 bytes RSS per input byte
    assert abs(slope - 0.5) < 0.001


def test_memory_slope_single_point_returns_zero():
    """With fewer than 2 points, slope is 0.0 (insufficient data)."""
    assert _compute_memory_slope([(1.0, 1.0)]) == 0.0
    assert _compute_memory_slope([]) == 0.0


def test_tag_release_job_supplies_module_enabled_nginx():
    """Tag release job must supply module-enabled NGINX variables."""
    workflow_path = (
        Path(__file__).resolve().parents[3]
        / ".github"
        / "workflows"
        / "release-packages.yml"
    )
    workflow = (
        validate_read_path(workflow_path, purpose="release workflow")
        .read_text(encoding="utf-8")
    )

    # The public top-level `build` target produces both artifacts across the
    # supported matrix. `binary` is only an objs/Makefile target in 1.24.0.
    assert "make -j\"$(nproc)\" build" in workflow, (
        "Build step must run the portable top-level `make build` target"
    )
    assert "make -j\"$(nproc)\" binary modules" not in workflow
    # Must verify artifacts exist before copying (prevents silent failures
    # when only one target is built).
    assert "Verify build artifacts exist" in workflow, (
        "Build job must verify both nginx binary and module .so exist "
        "before copying"
    )
    assert "test -x \"${NGINX_SRC}/objs/nginx\"" in workflow, (
        "Build job must verify objs/nginx is executable"
    )
    assert 'cp "${NGINX_SRC}/objs/nginx" build/nginx' in workflow
    # The release benchmark uses hey. The Brotli E2E scenario covers
    # HTTP/1.0 buffered fallback separately.
    assert "hey" in workflow.split()
    assert "--mount type=bind,src=/usr/bin/hey,dst=/usr/bin/hey,readonly" in workflow
    # The release gate must download a single canonical NGINX version's
    # artifact by exact name, NOT use a wildcard pattern with merge-multiple
    # (which causes filename collisions when multiple NGINX versions produce
    # the same build/nginx and build/ngx_http_markdown_filter_module.so names).
    assert "Determine canonical benchmark NGINX version" in workflow, (
        "Release gate must explicitly select a canonical benchmark NGINX "
        "version to avoid artifact filename collisions"
    )
    assert "normalize_compatibility_document" in workflow, (
        "Benchmark selection must read the matrix through the compatibility "
        "normalizer: the evidence normalizer drops owner_workflow / "
        "support_tier / release_blocking, which the selection filter reads, "
        "leaving the version set empty and failing the step"
    )
    assert "normalize_document(" not in workflow, (
        "Benchmark selection must not read the matrix through the evidence "
        "normalizer (it drops the release-metadata keys the filter reads)"
    )
    assert "benchmark-runtime-${{ steps.bench-nginx.outputs.bench_nginx_version }}-amd64" in workflow, (
        "Release gate must download the canonical benchmark runtime artifact "
        "by exact name, not a wildcard pattern with merge-multiple"
    )
    assert "NGINX_BIN: ${{ github.workspace }}/module-runtime/nginx" in workflow
    assert (
        "MODULE_SO: ${{ github.workspace }}"
        "/module-runtime/ngx_http_markdown_filter_module.so"
    ) in workflow
    assert "BENCHMARK_NGINX_VERSION" in workflow, (
        "Release gate must record the benchmark NGINX version for evidence"
    )
    assert "docker run --rm" in workflow
    assert (
        "--env NGINX_BIN=/workspace/module-runtime/nginx" in workflow
    )
    assert "libxcrypt" in workflow
    # 0.9.2 evidence is the only blocking performance gate. The 0.9.1
    # prerequisite was removed: its baseline records the tables.html fixture as
    # 0.9.1 shipped it (2164 bytes) and 64eed148 corrected the fixture to 2248
    # bytes, so input_bytes could never match and every run stopped in
    # MISSING_EVIDENCE before 092 was reached.
    assert (
        workflow.count("make release-perf-evidence-blocking BASELINE_VERSION=hey")
        == 1
    ), "Tag release must run the hey blocking evidence gate exactly once"
    assert "BASELINE_VERSION=091" not in workflow, (
        "the unrunnable 0.9.1 gate must not return to the release workflow"
    )
    assert "RELEASE_GATE_ALLOW_SKIP_MODULE=1" not in workflow


def test_benchmark_selection_resolves_release_blocking_versions():
    """The canonical benchmark step must resolve at least one version.

    The step filters release-matrix.json entries by the legacy
    release-metadata keys (owner_workflow / support_tier /
    release_blocking).  Reading the matrix through the compatibility
    normalizer preserves those keys; the evidence normalizer drops them
    by design, which would leave the version set empty and fail the step
    before any benchmark runs.
    """
    repo_root = Path(__file__).resolve().parents[3]
    from tools.release.matrix.normalize_matrix import (
        canonical_arch,
        normalize_compatibility_document,
    )

    matrix = normalize_compatibility_document(
        json.loads(
            (repo_root / "tools" / "release-matrix.json").read_text(
                encoding="utf-8"
            )
        )
    )
    owner = ".github/workflows/release-packages.yml"
    amd64 = {
        e["nginx_version"]
        for e in matrix["entries"]
        if canonical_arch(e["target"]) == "x86_64"
        and e.get("owner_workflow") == owner
        and e.get("support_tier") == "supported"
        and e.get("libc") == "glibc"
        and e.get("release_blocking") is True
    }
    assert amd64, (
        "benchmark selection resolved no release-blocking amd64 versions"
    )


def test_manual_module_baseline_workflow_uses_canonical_native_runtime():
    """Manual baseline bootstrap produces auditable native module evidence."""
    workflow_path = (
        Path(__file__).resolve().parents[3]
        / ".github"
        / "workflows"
        / "nightly-perf.yml"
    )
    workflow = (
        validate_read_path(workflow_path, purpose="nightly perf workflow")
        .read_text(encoding="utf-8")
    )

    assert "bootstrap_module_baseline" in workflow
    assert (
        "if: ${{ !(github.event_name == 'workflow_dispatch' "
        "&& inputs.bootstrap_module_baseline) }}"
    ) in workflow
    assert "name: Canonical Module Performance" in workflow
    assert "runs-on: ubuntu-24.04" in workflow
    assert '[[ "$(uname -m)" == "x86_64" ]]' in workflow
    assert "Determine canonical benchmark NGINX version" in workflow
    assert "release/performance/canonical-environment.json" in workflow
    assert "hey" in workflow.split()
    assert "components: rustfmt,clippy" in workflow, (
        "Canonical job must install repository-required Rust components with "
        "the toolchain instead of deferring rustup to cargo install"
    )
    assert "tools/perf/run_module_benchmark.sh" in workflow
    assert "perf/reports/module-candidate.json" in workflow
    assert "_validate_benchmark_evidence" in workflow
    assert "make perf-evidence-check" in workflow
    assert "make release-gates-check-canonical" in workflow
    assert "module-performance-${{ github.sha }}" in workflow


def test_module_baseline_contains_completed_environment_consistent_scenarios():
    """The checked-in canonical baseline contains eight completed scenarios
    that all share its declared canonical environment (linux-x86_64, ab,
    NGINX 1.30.4), including the Brotli streaming path.
    """
    baseline_path = (
        Path(__file__).resolve().parents[3]
        / "perf"
        / "baselines"
        / "module-baseline-091.json"
    )
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    scenarios = baseline["module_benchmark"]["scenarios"]
    by_name = {scenario["name"]: scenario for scenario in scenarios}

    # Keep the complete eight-scenario contract explicit to prevent drift.
    for name in (
        "plain-small",
        "chunked-medium",
        "gzip-large",
        "large-body",
        "streaming-first",
        "gzip-streaming-first",
        "deflate-streaming-first",
        "brotli-streaming-first",
    ):
        assert name in by_name, f"baseline missing scenario: {name}"
        assert by_name[name]["status"] == "completed"
        assert by_name[name]["metrics"]["input_bytes"] > 0
        assert by_name[name]["metrics"]["baseline_rss_bytes"] > 0
        assert by_name[name]["metrics"]["peak_rss_bytes"] > 0

    assert "scenario_sources" not in baseline.get("baseline_policy", {}), (
        "the canonical baseline must be environment-consistent; scenarios "
        "measured in a diverging environment belong in a separate baseline "
        "file with its own truthful environment identity"
    )

    assert baseline["module_benchmark"]["nginx_version"].startswith(
        "nginx version: nginx/"
    )
    assert baseline["module_benchmark"]["nginx_version"] == (
        "nginx version: nginx/1.30.4"
    )
    streaming = by_name["streaming-first"]["metrics"]
    assert streaming["input_bytes"] == 1_048_516
    assert streaming["streaming_path_hits"] > 0
    assert streaming["streaming_ratio"] == 1.0
    assert streaming["streaming_fallback_total"] == 0
    assert streaming["copied_output_total"] > 0

    # Verify decompression path evidence in compressed streaming scenarios
    if "gzip-streaming-first" in by_name:
        gzip_s = by_name["gzip-streaming-first"]["metrics"]
        assert gzip_s["decompression_streaming_total"] > 0, (
            "gzip-streaming-first must prove gzip streaming decompression ran"
        )
        assert gzip_s["streaming_path_hits"] > 0

    if "deflate-streaming-first" in by_name:
        deflate_s = by_name["deflate-streaming-first"]["metrics"]
        assert deflate_s["decompression_streaming_total"] > 0, (
            "deflate-streaming-first must prove deflate streaming decompression ran"
        )
        assert deflate_s["streaming_path_hits"] > 0

    brotli_s = by_name["brotli-streaming-first"]["metrics"]
    assert brotli_s["decompression_streaming_total"] > 0, (
        "brotli-streaming-first must prove Brotli streaming decompression ran"
    )
    assert brotli_s["streaming_path_hits"] > 0
    assert brotli_s["precommit_failopen_total"] == 0
    assert brotli_s["streaming_requests_total"] > 0


def test_brotli_baseline_preserves_its_own_environment_identity():
    """The split brotli baseline keeps its truthful NGINX 1.30.4 environment
    identity and retained raw artifact provenance, and its scenario metrics
    remain verbatim copies of the retained raw report."""
    repo_root = Path(__file__).resolve().parents[3]
    baseline_path = repo_root / "perf" / "baselines" / "module-baseline-brotli-091.json"
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))

    mb = baseline["module_benchmark"]
    assert mb["platform"] == "linux-x86_64"
    assert mb["load_generator"] == "ab"
    assert mb["nginx_version"] == "nginx version: nginx/1.30.4"
    assert "execution_mode" in mb

    scenarios = mb["scenarios"]
    assert [scenario["name"] for scenario in scenarios] == ["brotli-streaming-first"]
    brotli = scenarios[0]
    assert brotli["status"] == "completed"
    metrics = brotli["metrics"]
    assert metrics["decompression_streaming_total"] > 0, (
        "brotli-streaming-first must prove brotli streaming decompression ran"
    )
    assert metrics["streaming_path_hits"] > 0
    assert metrics["precommit_failopen_total"] == 0
    assert metrics["streaming_requests_total"] > 0

    policy = baseline["baseline_policy"]
    assert policy["source_artifact"] == (
        "perf/baselines/module-baseline-brotli-091-raw.json"
    )
    raw_path = repo_root / policy["source_artifact"]
    assert raw_path.exists(), "the retained raw brotli artifact must exist"
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    raw_metrics = raw["module_benchmark"]["scenarios"][0]["metrics"]
    assert metrics == raw_metrics, (
        "brotli baseline metrics must remain verbatim copies of the retained "
        "raw report"
    )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_module_thresholds_cfg():
    """Return a thresholds config with module_level section."""
    return {
        "module_level": {
            "p50_latency_small_pct": 10,
            "p95_latency_small_pct": 15,
            "p50_latency_large_pct": 5,
            "ttfb_streaming_large_pct": 10,
            "fallback_rate_abs": 0.05,
            "memory_slope_pct": 20,
        },
    }


def _make_passing_metrics():
    """Return current metrics that are within all thresholds (no regression)."""
    return {
        "p50_latency_small_pct": 1.0,
        "p95_latency_small_pct": 1.5,
        "p50_latency_large_pct": 5.0,
        "ttfb_streaming_large_pct": 3.0,
        "fallback_rate_abs": 0.02,
        "memory_slope_pct": 0.5,
    }


def _make_baseline_metrics():
    """Return baseline metrics matching the passing current metrics."""
    return {
        "p50_latency_small_pct": 1.0,
        "p95_latency_small_pct": 1.5,
        "p50_latency_large_pct": 5.0,
        "ttfb_streaming_large_pct": 3.0,
        "fallback_rate_abs": 0.01,
        "memory_slope_pct": 0.5,
    }


def _make_breaching_metrics():
    """Return current metrics that breach thresholds."""
    return {
        "p50_latency_small_pct": 1.5,   # +50% vs baseline (threshold: 10%)
        "p95_latency_small_pct": 2.0,   # +33% vs baseline (threshold: 15%)
        "p50_latency_large_pct": 5.0,
        "ttfb_streaming_large_pct": 3.0,
        "fallback_rate_abs": 0.10,      # 10% > 5% threshold
        "memory_slope_pct": 0.5,
    }


def _make_benchmark_report(scenarios=None):
    """Build a minimal benchmark report for testing."""
    if scenarios is None:
        scenarios = [
            {
                "name": "plain-small",
                "status": "completed",
                "metrics": {
                    "latency_p50_ms": 1.0,
                    "latency_p95_ms": 1.5,
                    "ttfb_p50_ms": 0.8,
                    "fallback_rate": 0.01,
                    "worker_rss_mb": 47.68,
                },
            },
            {
                "name": "gzip-large",
                "status": "completed",
                "metrics": {
                    "latency_p50_ms": 5.0,
                    "latency_p95_ms": 7.0,
                    "ttfb_p50_ms": 3.0,
                    "fallback_rate": 0.01,
                    "worker_rss_mb": 76.29,
                },
            },
        ]
    return {
        "module_benchmark": {
            "version": "1.0.0",
            "scenarios": scenarios,
        },
    }


def _load_canonical_module_baseline():
    """Return an isolated copy of the checked-in eight-scenario baseline."""
    baseline_path = (
        Path(__file__).resolve().parents[3]
        / "perf"
        / "baselines"
        / "module-baseline-091.json"
    )
    return copy.deepcopy(json.loads(baseline_path.read_text(encoding="utf-8")))


def _copy_canonical_raw_artifact(root: Path) -> None:
    """Provide the retained raw artifact for a temporary repo root."""
    raw_source = (
        Path(__file__).resolve().parents[3]
        / "perf" / "baselines" / "module-baseline-091-raw.json"
    )
    raw_dir = root / "perf" / "baselines"
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / "module-baseline-091-raw.json").write_bytes(
        raw_source.read_bytes()
    )


def _scenario(report, name):
    """Return a named canonical module scenario for mutation tests."""
    return next(
        scenario
        for scenario in report["module_benchmark"]["scenarios"]
        if scenario["name"] == name
    )


# ---------------------------------------------------------------------------
# Test: GO verdict when all metrics within thresholds
# ---------------------------------------------------------------------------

class TestGoVerdict:
    """Validates: Requirements 9.1 — GO verdict when all metrics pass."""

    def test_evaluate_module_level_returns_go_when_all_pass(self):
        """evaluate_module_level returns GO when all metrics within thresholds."""
        current = _make_passing_metrics()
        baseline = _make_baseline_metrics()
        cfg = _make_module_thresholds_cfg()

        result = evaluate_module_level(current, baseline, cfg)

        assert result["verdict"] == "GO"
        assert result["breaches"] == []
        assert len(result["results"]) == 6
        for entry in result["results"]:
            assert entry["status"] in ("pass", "skipped")

    def test_go_when_metrics_identical_to_baseline(self):
        """Zero deviation (identical metrics) produces GO verdict."""
        metrics = _make_passing_metrics()
        cfg = _make_module_thresholds_cfg()

        result = evaluate_module_level(metrics, metrics.copy(), cfg)

        assert result["verdict"] == "GO"
        assert result["breaches"] == []

    def test_go_with_slight_improvement(self):
        """Slight improvement (lower latency) still produces GO."""
        baseline = _make_baseline_metrics()
        current = {**baseline, "p50_latency_small_pct": 0.9}  # 10% improvement
        cfg = _make_module_thresholds_cfg()

        result = evaluate_module_level(current, baseline, cfg)

        assert result["verdict"] == "GO"

    def test_go_with_fallback_at_threshold_boundary(self):
        """Fallback rate exactly at threshold (5%) still passes."""
        baseline = _make_baseline_metrics()
        current = {**_make_passing_metrics(), "fallback_rate_abs": 0.05}
        cfg = _make_module_thresholds_cfg()

        result = evaluate_module_level(current, baseline, cfg)

        assert result["verdict"] == "GO"


# ---------------------------------------------------------------------------
# Test: NO_GO with specific threshold breach identification
# ---------------------------------------------------------------------------

class TestNoGoVerdict:
    """Validates: Requirements 9.1 — NO_GO with breach identification."""

    def test_no_go_on_latency_regression(self):
        """Large latency regression triggers NO_GO with breach details."""
        baseline = _make_baseline_metrics()
        current = _make_breaching_metrics()
        cfg = _make_module_thresholds_cfg()

        result = evaluate_module_level(current, baseline, cfg)

        assert result["verdict"] == "NO_GO"
        assert len(result["breaches"]) > 0
        breach_metrics = [b["metric"] for b in result["breaches"]]
        assert "p50_latency_small_pct" in breach_metrics

    def test_no_go_identifies_fallback_rate_breach(self):
        """Fallback rate exceeding 5% absolute cap triggers NO_GO."""
        baseline = _make_baseline_metrics()
        current = {**_make_passing_metrics(), "fallback_rate_abs": 0.08}
        cfg = _make_module_thresholds_cfg()

        result = evaluate_module_level(current, baseline, cfg)

        assert result["verdict"] == "NO_GO"
        breach_metrics = [b["metric"] for b in result["breaches"]]
        assert "fallback_rate_abs" in breach_metrics
        # Verify breach includes threshold and actual value
        fallback_breach = next(
            b for b in result["breaches"] if b["metric"] == "fallback_rate_abs"
        )
        assert fallback_breach["threshold"] == 0.05
        assert fallback_breach["actual"] == 0.08

    def test_no_go_identifies_memory_slope_breach(self):
        """Memory slope exceeding +20% triggers NO_GO."""
        baseline = _make_baseline_metrics()
        # Memory slope: current=0.7, baseline=0.5, deviation=40% > 20% threshold
        current = {**_make_passing_metrics(), "memory_slope_pct": 0.7}
        baseline_with_slope = {**baseline, "memory_slope_pct": 0.5}
        cfg = _make_module_thresholds_cfg()

        result = evaluate_module_level(current, baseline_with_slope, cfg)

        assert result["verdict"] == "NO_GO"
        breach_metrics = [b["metric"] for b in result["breaches"]]
        assert "memory_slope_pct" in breach_metrics

    def test_no_go_breach_contains_threshold_and_actual(self):
        """Each breach entry includes metric, threshold, and actual deviation."""
        baseline = _make_baseline_metrics()
        # p95: 2.0 vs 1.5 = +33% deviation, threshold is 15%
        current = {**_make_passing_metrics(), "p95_latency_small_pct": 2.0}
        cfg = _make_module_thresholds_cfg()

        result = evaluate_module_level(current, baseline, cfg)

        assert result["verdict"] == "NO_GO"
        p95_breach = next(
            b for b in result["breaches"] if b["metric"] == "p95_latency_small_pct"
        )
        assert "threshold" in p95_breach
        assert "actual" in p95_breach
        assert p95_breach["threshold"] == 15
        assert p95_breach["actual"] > 15  # deviation exceeds threshold

    def test_multiple_breaches_all_identified(self):
        """When multiple thresholds are breached, all are reported."""
        baseline = _make_baseline_metrics()
        current = _make_breaching_metrics()
        cfg = _make_module_thresholds_cfg()

        result = evaluate_module_level(current, baseline, cfg)

        assert result["verdict"] == "NO_GO"
        # Should have at least 2 breaches (p50 +50%, fallback >5%)
        assert len(result["breaches"]) >= 2


# ---------------------------------------------------------------------------
# Test: Graceful degradation when NGINX_BIN unavailable
# ---------------------------------------------------------------------------

class TestGracefulDegradation:
    """Validates: Requirements 9.3 — exit 75 when NGINX_BIN unset in non-blocking."""

    def test_non_blocking_exits_75_when_nginx_bin_unset(self, monkeypatch, tmp_path):
        """Non-blocking mode exits with code 75 (SKIP_NOT_PRESENT) when NGINX_BIN unset."""
        monkeypatch.delenv("NGINX_BIN", raising=False)
        monkeypatch.setattr(evidence_gate, "REPO_ROOT", tmp_path)
        output_path = tmp_path / "evidence.json"

        exit_code = main([
            "--mode", "non-blocking",
            "--output", str(output_path),
        ])

        assert exit_code == EX_SKIP_NOT_PRESENT
        assert exit_code == 75

    def test_non_blocking_skip_produces_evidence_pack(self, monkeypatch, tmp_path):
        """Skip produces an evidence pack JSON with skipped=true."""
        monkeypatch.delenv("NGINX_BIN", raising=False)
        monkeypatch.setattr(evidence_gate, "REPO_ROOT", tmp_path)
        output_path = tmp_path / "evidence.json"

        main(["--mode", "non-blocking", "--output", str(output_path)])

        assert output_path.exists()
        pack = json.loads(output_path.read_text(encoding="utf-8"))
        assert pack["skipped"] is True
        assert pack["verdict"] == "SKIPPED"
        assert "NGINX_BIN" in pack["skip_reason"]

    def test_blocking_exits_1_without_allow_skip(self, monkeypatch):
        """Blocking mode exits 1 when NGINX_BIN unset and --allow-skip-module not provided."""
        monkeypatch.delenv("NGINX_BIN", raising=False)

        exit_code = main(["--mode", "blocking"])

        assert exit_code == 1

    def test_nginx_bin_available_returns_false_when_unset(self, monkeypatch):
        """_nginx_bin_available returns False when NGINX_BIN env is not set."""
        monkeypatch.delenv("NGINX_BIN", raising=False)
        assert _nginx_bin_available() is False

    def test_nginx_bin_available_returns_false_for_nonexistent_path(self, monkeypatch):
        """_nginx_bin_available returns False when NGINX_BIN points to nonexistent file."""
        monkeypatch.setenv("NGINX_BIN", "/nonexistent/nginx")
        assert _nginx_bin_available() is False

    def test_nginx_bin_available_returns_false_for_non_executable_file(
        self, monkeypatch, tmp_path
    ):
        """_nginx_bin_available rejects present files without execute permission."""
        nginx_bin = tmp_path / "nginx"
        nginx_bin.write_text("#!/bin/sh\n", encoding="utf-8")
        nginx_bin.chmod(0o600)
        monkeypatch.setenv("NGINX_BIN", str(nginx_bin))

        assert _nginx_bin_available() is False


# ---------------------------------------------------------------------------
# Test: --allow-skip-module flag in blocking mode
# ---------------------------------------------------------------------------

class TestAllowSkipModule:
    """Validates: Requirements 9.4 — --allow-skip-module flag in blocking mode."""

    def test_blocking_with_allow_skip_exits_0(self, monkeypatch, tmp_path):
        """Blocking mode with --allow-skip-module exits 0 when NGINX_BIN unset."""
        monkeypatch.delenv("NGINX_BIN", raising=False)
        monkeypatch.delenv("GITHUB_REF", raising=False)
        monkeypatch.delenv("CI_COMMIT_TAG", raising=False)
        monkeypatch.delenv("RELEASE_VERSION", raising=False)
        monkeypatch.setattr(evidence_gate, "REPO_ROOT", tmp_path)
        output_path = tmp_path / "evidence.json"

        exit_code = main([
            "--mode", "blocking",
            "--allow-skip-module",
            "--output", str(output_path),
        ])

        assert exit_code == 0

    def test_blocking_with_allow_skip_produces_skipped_evidence(self, monkeypatch, tmp_path):
        """Blocking + --allow-skip-module produces evidence pack with skipped=true."""
        monkeypatch.delenv("NGINX_BIN", raising=False)
        monkeypatch.delenv("GITHUB_REF", raising=False)
        monkeypatch.delenv("CI_COMMIT_TAG", raising=False)
        monkeypatch.delenv("RELEASE_VERSION", raising=False)
        monkeypatch.setattr(evidence_gate, "REPO_ROOT", tmp_path)
        output_path = tmp_path / "evidence.json"

        main([
            "--mode", "blocking",
            "--allow-skip-module",
            "--output", str(output_path),
        ])

        assert output_path.exists()
        pack = json.loads(output_path.read_text(encoding="utf-8"))
        assert pack["skipped"] is True
        assert pack["verdict"] == "SKIPPED"
        assert "--allow-skip-module" in pack["skip_reason"]

    @pytest.mark.parametrize(
        "tag_ref",
        ["refs/tags/v0.9.1-rc.1", "refs/tags/v0.9.1"],
    )
    def test_release_tags_reject_allow_skip_module(
        self, monkeypatch, tag_ref
    ):
        """Development skip must never satisfy an RC or release-tag gate."""
        monkeypatch.delenv("NGINX_BIN", raising=False)
        monkeypatch.delenv("CI_COMMIT_TAG", raising=False)
        monkeypatch.delenv("RELEASE_VERSION", raising=False)
        monkeypatch.setenv("GITHUB_REF", tag_ref)

        exit_code = main([
            "--mode", "blocking",
            "--allow-skip-module",
        ])

        assert exit_code == 1

    def test_parse_args_allow_skip_module_default_false(self):
        """--allow-skip-module defaults to False when not provided."""
        args = parse_args(["--mode", "blocking"])
        assert args.allow_skip_module is False

    def test_parse_args_allow_skip_module_true(self):
        """--allow-skip-module is True when explicitly provided."""
        args = parse_args(["--mode", "blocking", "--allow-skip-module"])
        assert args.allow_skip_module is True


# ---------------------------------------------------------------------------
# Test: Evidence pack output validation
# ---------------------------------------------------------------------------


class TestEvidenceOutputValidation:  # pylint: disable=too-few-public-methods
    """Validate evidence output format and content."""


    def test_write_output_rejects_path_outside_repo(self, tmp_path):
        """Caller-controlled output path cannot escape the repo root."""
        outside_path = tmp_path / "evidence.json"
        output_path = str(outside_path)
        evidence = {"verdict": "GO"}

        with pytest.raises(ValueError):
            _write_output(evidence, output_path)


# ---------------------------------------------------------------------------
# Test: Release-candidate tag detection
# ---------------------------------------------------------------------------


class TestReleaseCandidateTagPattern:
    """Release-candidate tag matching stays bounded and explicit."""

    @pytest.mark.parametrize(
        "value",
        [
            "0.9.1-rc",
            "v0.9.1-rc",
            "0.9.1-rc.1",
            "refs/tags/v0.9.1-rc.1",
        ],
    )
    def test_rc_tag_pattern_accepts_supported_forms(self, value):
        """Supported release-candidate tag forms match."""
        assert _RC_RE.search(value)

    @pytest.mark.parametrize(
        "value",
        [
            "0.9.1",
            "v0.9.1",
            "refs/heads/dev/wip-0.9.1-rc.1",
            "refs/tags/v0.9.1-rc.1-extra",
        ],
    )
    def test_rc_tag_pattern_rejects_non_tags(self, value):
        """Non-RC and non-tag-like strings do not match."""
        assert _RC_RE.search(value) is None


class TestReleaseTagPattern:
    """Formal release tag matching for evidence gate enforcement."""

    @pytest.mark.parametrize(
        "value",
        [
            "0.9.1",
            "v0.9.1",
            "v0.8.3",
            "refs/tags/v0.9.1",
        ],
    )
    def test_release_tag_pattern_accepts_formal_tags(self, value):
        """Supported formal release tag forms match."""
        assert _RELEASE_TAG_RE.search(value)

    @pytest.mark.parametrize(
        "value",
        [
            "0.9.1-rc",
            "v0.9.1-rc.1",
            "refs/heads/dev/wip-0.9.1",
            "refs/tags/v0.9.1-rc.1",
            "0.9.1-rc.1-extra",
        ],
    )
    def test_release_tag_pattern_rejects_non_release(self, value):
        """RC tags and non-release strings do not match formal release pattern."""
        assert _RELEASE_TAG_RE.search(value) is None


class TestRCAndReleaseTagEnforcement:
    """Both RC and formal release tags must enforce evidence gate."""

    @pytest.mark.parametrize(
        "value",
        [
            "0.9.1-rc",
            "v0.9.1-rc",
            "0.9.1-rc.1",
            "refs/tags/v0.9.1-rc.1",
        ],
    )
    def test_rc_tag_rejected_by_release_tag_re(self, value):
        """RC tags are NOT matched by _RELEASE_TAG_RE."""
        assert _RELEASE_TAG_RE.search(value) is None

    @pytest.mark.parametrize(
        "value",
        [
            "0.9.1-rc",
            "v0.9.1-rc.1",
            "refs/tags/v0.9.1-rc.1",
            "0.9.1",
            "v0.9.1",
            "refs/tags/v0.9.1",
        ],
    )
    def test_rc_and_release_tags_match_rc_re(self, value):
        """RC tags must match _RC_RE, formal release tags must match _RELEASE_TAG_RE."""
        is_rc = _RC_RE.search(value) is not None
        is_release = _RELEASE_TAG_RE.search(value) is not None
        assert is_rc or is_release, f"tag {value} matched neither RC nor release pattern"


class TestToolResolution:
    """PATH-shadowable helper execution must never be used (perf-evidence F4)."""

    def test_resolve_tool_rejects_missing_binary(self, monkeypatch):
        """A command absent from PATH must not resolve."""
        monkeypatch.setattr(evidence_gate.shutil, "which", lambda name: None)
        assert evidence_gate._resolve_tool("nonexistent-tool") is None

    def test_resolve_tool_rejects_untracked_location(self, monkeypatch):
        """A candidate outside a trusted system root must be rejected."""
        untrusted = "/tmp/untrusted/tool"
        monkeypatch.setattr(evidence_gate.shutil, "which", lambda name: untrusted)
        assert evidence_gate._is_trusted_tool_path(untrusted) is False
        assert evidence_gate._resolve_tool("tool") is None

    def test_resolve_tool_accepts_trusted_location(self, monkeypatch):
        """A candidate inside a trusted system root resolves to its real path."""
        trusted = "/usr/bin/env"
        monkeypatch.setattr(evidence_gate.shutil, "which", lambda name: trusted)
        monkeypatch.setattr(evidence_gate.os.path, "isfile", lambda path: True)
        monkeypatch.setattr(evidence_gate.os, "access", lambda path, mode: True)
        monkeypatch.setattr(evidence_gate.os.path, "realpath", lambda path: trusted)
        monkeypatch.setattr(evidence_gate.os, "geteuid", lambda: 1000)
        resolved = evidence_gate._resolve_tool("env")
        assert resolved is not None
        assert evidence_gate.os.path.isabs(resolved)

    def test_resolve_tool_accepts_user_owned_when_non_root(self, monkeypatch):
        """A user-owned executable inside a trusted root is accepted when
        running as a non-root user (Homebrew toolchains), matching the
        resolve_tool policy in run_module_benchmark.sh."""
        trusted = "/usr/bin/env"
        monkeypatch.setattr(evidence_gate.shutil, "which", lambda name: trusted)
        monkeypatch.setattr(evidence_gate.os.path, "isfile", lambda path: True)
        monkeypatch.setattr(evidence_gate.os, "access", lambda path, mode: True)
        monkeypatch.setattr(evidence_gate.os.path, "realpath", lambda path: trusted)
        monkeypatch.setattr(evidence_gate.os, "geteuid", lambda: 1000)
        user_owned = os.stat_result(
            (0o100755, 0, 0, 0, 1000, 1000, 0, 0, 0, 0)
        )
        monkeypatch.setattr(evidence_gate.os, "stat", lambda path: user_owned)
        assert evidence_gate._resolve_tool("env") is not None

    def test_resolve_tool_rejects_non_root_owner_when_root(self, monkeypatch):
        """Ownership validation applies when running as root."""
        trusted = "/usr/bin/env"
        monkeypatch.setattr(evidence_gate.shutil, "which", lambda name: trusted)
        monkeypatch.setattr(evidence_gate.os.path, "isfile", lambda path: True)
        monkeypatch.setattr(evidence_gate.os, "access", lambda path, mode: True)
        monkeypatch.setattr(evidence_gate.os.path, "realpath", lambda path: trusted)
        monkeypatch.setattr(evidence_gate.os, "geteuid", lambda: 0)
        user_owned = os.stat_result(
            (0o100755, 0, 0, 0, 1000, 1000, 0, 0, 0, 0)
        )
        monkeypatch.setattr(evidence_gate.os, "stat", lambda path: user_owned)
        assert evidence_gate._resolve_tool("env") is None

    def test_resolve_tool_accepts_user_owned_parent_when_non_root(self, monkeypatch):
        """A non-root-owned, non-writable chain directory is accepted when
        running as a non-root user; the writability walk still applies."""
        trusted = "/usr/bin/env"
        monkeypatch.setattr(evidence_gate.shutil, "which", lambda name: trusted)
        monkeypatch.setattr(evidence_gate.os.path, "isfile", lambda path: True)
        monkeypatch.setattr(evidence_gate.os, "access", lambda path, mode: True)
        monkeypatch.setattr(evidence_gate.os.path, "realpath", lambda path: trusted)
        monkeypatch.setattr(evidence_gate.os, "geteuid", lambda: 1000)
        root_owned = os.stat_result((0o100755, 0, 0, 0, 0, 0, 0, 0, 0, 0))
        user_dir = os.stat_result((0o040755, 0, 0, 0, 1000, 1000, 0, 0, 0, 0))

        def fake_stat(path):
            return root_owned if path == trusted else user_dir

        monkeypatch.setattr(evidence_gate.os, "stat", fake_stat)
        assert evidence_gate._resolve_tool("env") is not None

    def test_resolve_tool_rejects_non_root_owned_parent_when_root(self, monkeypatch):
        """A non-root-owned, non-writable chain directory must reject the
        helper when running as root: its owner could rename the helper
        between validation and execution."""
        trusted = "/usr/bin/env"
        monkeypatch.setattr(evidence_gate.shutil, "which", lambda name: trusted)
        monkeypatch.setattr(evidence_gate.os.path, "isfile", lambda path: True)
        monkeypatch.setattr(evidence_gate.os, "access", lambda path, mode: True)
        monkeypatch.setattr(evidence_gate.os.path, "realpath", lambda path: trusted)
        monkeypatch.setattr(evidence_gate.os, "geteuid", lambda: 0)
        root_owned = os.stat_result((0o100755, 0, 0, 0, 0, 0, 0, 0, 0, 0))
        user_dir = os.stat_result((0o040755, 0, 0, 0, 1000, 1000, 0, 0, 0, 0))

        def fake_stat(path):
            return root_owned if path == trusted else user_dir

        monkeypatch.setattr(evidence_gate.os, "stat", fake_stat)
        assert evidence_gate._resolve_tool("env") is None

    def test_resolve_tool_rejects_writable_parent_directory(self, monkeypatch):
        """A group/other-writable parent directory must reject the helper."""
        trusted = "/usr/bin/env"
        monkeypatch.setattr(evidence_gate.shutil, "which", lambda name: trusted)
        monkeypatch.setattr(evidence_gate.os.path, "isfile", lambda path: True)
        monkeypatch.setattr(evidence_gate.os, "access", lambda path, mode: True)
        monkeypatch.setattr(evidence_gate.os.path, "realpath", lambda path: trusted)
        root_owned = os.stat_result((0o100755, 0, 0, 0, 0, 0, 0, 0, 0, 0))
        writable_dir = os.stat_result((0o040777, 0, 0, 0, 0, 0, 0, 0, 0, 0))

        def fake_stat(path):
            return root_owned if path == trusted else writable_dir

        monkeypatch.setattr(evidence_gate.os, "stat", fake_stat)
        assert evidence_gate._resolve_tool("env") is None

    def test_git_functions_use_resolved_binary(self, monkeypatch):
        """git subprocess invocations must use the resolved absolute path."""
        captured = []

        def fake_run(cmd, **kwargs):
            captured.append(cmd[0])
            return type(
                "Proc",
                (),
                {"returncode": 0, "stdout": "abc123\n", "stderr": ""},
            )()

        monkeypatch.setattr(evidence_gate.subprocess, "run", fake_run)
        monkeypatch.setattr(
            evidence_gate, "_git_bin", lambda: "/usr/bin/git"
        )
        assert evidence_gate._get_git_commit() == "abc123"
        assert captured
        assert captured[0] == "/usr/bin/git"

    def test_git_bin_returns_none_when_untrusted(self, monkeypatch):
        """An untrusted git candidate must yield 'unknown', never a bare run."""
        monkeypatch.setattr(
            evidence_gate, "_resolve_tool", lambda name: None
        )
        assert evidence_gate._git_bin() is None
        assert evidence_gate._get_git_commit() == "unknown"

    def test_evidence_pack_records_resolved_git_toolchain(self, monkeypatch):
        """The evidence pack must record the resolved git path (F4)."""
        monkeypatch.setattr(
            evidence_gate, "_git_bin", lambda: "/usr/bin/git"
        )
        pack = evidence_gate._build_evidence_pack(
            None, "GO", [], [], skipped=False, skip_reason=""
        )
        assert pack["toolchain"]["git"] == "/usr/bin/git"

    def test_benchmark_invocation_uses_resolved_bash(self, monkeypatch, tmp_path):
        """The harness must not re-enter PATH through an env-based shebang."""
        script = tmp_path / "tools" / "perf" / "run_module_benchmark.sh"
        script.parent.mkdir(parents=True)
        script.write_text("#!/usr/bin/env bash\n", encoding="utf-8")
        monkeypatch.setattr(evidence_gate, "REPO_ROOT", tmp_path)
        monkeypatch.setattr(
            evidence_gate,
            "_resolve_tool",
            lambda name: "/usr/bin/bash" if name == "bash" else None,
        )
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            return type("Proc", (), {"returncode": 75, "stderr": "skipped"})()

        monkeypatch.setattr(evidence_gate.subprocess, "run", fake_run)
        rc, stderr = evidence_gate._run_module_benchmark(tmp_path / "out.json")

        assert rc == 75
        assert stderr == "skipped"
        assert captured["cmd"][0] == "/usr/bin/bash"

    def test_wrapper_uses_fixed_python_with_hostile_path(self, tmp_path):
        """The public wrapper must not select Python from PATH."""
        wrapper = evidence_gate.REPO_ROOT / "tools" / "perf" / "run_evidence_gate.sh"
        env = os.environ.copy()
        env["PATH"] = str(tmp_path)
        env.pop("NGINX_BIN", None)
        env["EVIDENCE_GATE_MODE"] = "non-blocking"
        env["MODULE_BASELINE_VERSION"] = "092"

        result = subprocess.run(
            [str(wrapper)],
            cwd=evidence_gate.REPO_ROOT,
            capture_output=True,
            text=True,
            env=env,
            timeout=20,
            check=False,
        )

        assert result.returncode == 0
        assert "SKIP_NOT_PRESENT" in result.stderr


# ---------------------------------------------------------------------------
# Test: Evidence metric extraction from benchmark reports
# ---------------------------------------------------------------------------

class TestEvidenceMetricExtraction:
    """Test _extract_evidence_metrics correctly parses benchmark reports."""

    def test_extracts_small_scenario_latency(self):
        """Extracts p50 and p95 from small scenario."""
        report = _make_benchmark_report()
        metrics = _extract_evidence_metrics(report)

        assert "p50_latency_small_pct" in metrics
        assert metrics["p50_latency_small_pct"] == 1.0
        assert "p95_latency_small_pct" in metrics
        assert metrics["p95_latency_small_pct"] == 1.5

    def test_extracts_large_scenario_metrics(self):
        """Extracts p50 and TTFB from large scenario."""
        report = _make_benchmark_report()
        metrics = _extract_evidence_metrics(report)

        assert "p50_latency_large_pct" in metrics
        assert metrics["p50_latency_large_pct"] == 5.0
        assert "ttfb_streaming_large_pct" in metrics
        assert metrics["ttfb_streaming_large_pct"] == 3.0

    def test_computes_fallback_rate(self):
        """Computes fallback rate from the worst critical streaming scenario."""
        report = _make_benchmark_report(scenarios=[
            {
                "name": name,
                "metrics": {
                    "streaming_requests_total": requests,
                    "precommit_failopen_total": failopen,
                },
            }
            for name, failopen, requests in (
                ("streaming-first", 10, 1000),
                ("gzip-streaming-first", 5, 500),
                ("deflate-streaming-first", 1, 50),
                ("brotli-streaming-first", 2, 200),
            )
        ])
        metrics = _extract_evidence_metrics(report)

        expected_rate = 1 / 50
        assert metrics["fallback_rate_abs"] == pytest.approx(expected_rate, abs=1e-6)

    def test_empty_report_returns_empty_metrics(self):
        """Empty report produces empty metrics dictionary."""
        metrics = _extract_evidence_metrics({})
        assert metrics == {}

    @pytest.mark.parametrize(
        "degraded_scenario",
        ["gzip-streaming-first", "deflate-streaming-first", "brotli-streaming-first"],
    )
    def test_codec_fallback_controls_absolute_rate(self, degraded_scenario):
        """Any critical streaming codec regression controls the gate rate."""
        scenarios = []
        for name in (
            "streaming-first",
            "gzip-streaming-first",
            "deflate-streaming-first",
            "brotli-streaming-first",
        ):
            failopen = 100 if name == degraded_scenario else 0
            scenarios.append({
                "name": name,
                "metrics": {
                    "streaming_requests_total": 100,
                    "precommit_failopen_total": failopen,
                },
            })

        metrics = _extract_evidence_metrics({"scenarios": scenarios})

        assert metrics["fallback_rate_abs"] == 1.0
        result = evaluate_module_level(
            {**_make_passing_metrics(), **metrics},
            _make_baseline_metrics(),
            _make_module_thresholds_cfg(),
        )
        assert result["verdict"] == "NO_GO"

    def test_critical_streaming_fallback_uses_maximum_codec_rate(self):
        """Healthy critical scenarios expose their maximum real fail-open rate."""
        scenarios = [
            {
                "name": name,
                "metrics": {
                    "streaming_requests_total": 100,
                    "precommit_failopen_total": failopen,
                },
            }
            for name, failopen in (
                ("streaming-first", 0),
                ("gzip-streaming-first", 2),
                ("deflate-streaming-first", 4),
                ("brotli-streaming-first", 1),
            )
        ]

        metrics = _extract_evidence_metrics({"scenarios": scenarios})

        assert metrics["fallback_rate_abs"] == pytest.approx(0.04)

    def test_missing_codec_fallback_counts_remain_missing_evidence(self):
        """Missing real fallback counters must not be interpreted as zero."""
        scenarios = [
            {
                "name": name,
                "metrics": {
                    "streaming_requests_total": 100,
                    **({} if name == "gzip-streaming-first" else {
                        "precommit_failopen_total": 0,
                    }),
                },
            }
            for name in (
                "streaming-first",
                "gzip-streaming-first",
                "deflate-streaming-first",
                "brotli-streaming-first",
            )
        ]

        metrics = _extract_evidence_metrics({"scenarios": scenarios})

        assert "fallback_rate_abs" not in metrics

    def test_missing_critical_metric_causes_missing_evidence_verdict(self):
        """When a critical metric is missing, the verdict must be MISSING_EVIDENCE."""
        current = _make_passing_metrics()
        current.pop("p50_latency_small_pct")  # Remove critical metric
        baseline = _make_baseline_metrics()
        cfg = _make_module_thresholds_cfg()

        result = evaluate_module_level(current, baseline, cfg)

        assert result["verdict"] == "MISSING_EVIDENCE"
        missing_entries = [r for r in result["results"] if r["status"] == "missing_evidence"]
        assert len(missing_entries) == 1
        assert missing_entries[0]["metric"] == "p50_latency_small_pct"

    def test_first_run_without_baseline_explains_non_comparable_thresholds(self):
        """When no baseline is available, percentage thresholds are clearly marked and explained."""
        current = _make_passing_metrics()
        baseline = {}  # Empty/missing baseline
        cfg = _make_module_thresholds_cfg()

        result = evaluate_module_level(current, baseline, cfg, has_baseline=False)

        # Without a baseline, percentage thresholds cannot be compared and
        # must surface as missing evidence instead of silently passing.
        assert result["verdict"] == "MISSING_EVIDENCE"

        # Absolute caps like fallback_rate_abs should still be evaluated and pass
        fallback_entry = next(r for r in result["results"] if r["metric"] == "fallback_rate_abs")
        assert fallback_entry["status"] == "pass"

        # Percentage deviation metrics like p50_latency_small_pct
        # should be marked as missing evidence with explanations
        p50_entry = next(r for r in result["results"] if r["metric"] == "p50_latency_small_pct")
        assert p50_entry["status"] == "missing_evidence"
        assert "missing baseline" in p50_entry["reason"]


def test_report_scenarios_handles_non_dict_reports():
    """Non-dict inputs must produce an empty scenario list, not raise."""
    assert evidence_gate._report_scenarios({}) == []
    assert evidence_gate._report_scenarios(None) == []
    assert evidence_gate._report_scenarios("not a dict") == []
    assert evidence_gate._report_scenarios({"scenarios": [{"name": "a"}]}) == [
        {"name": "a"}
    ]


def test_environment_identity_fields_reject_non_string_values():
    """Non-string environment fields fail cleanly instead of raising on .startswith."""
    report = {
        "module_benchmark": {
            "platform": "ubuntu-latest",
            "load_generator": None,
            "nginx_version": 12345,
        }
    }
    violations = evidence_gate._validate_benchmark_evidence(report, "candidate")
    reasons = " ".join(reason for _, reason in violations)
    assert "load_generator" in reasons or "nginx_version" in reasons


def test_report_scenarios_ignores_malformed_module_benchmark():
    """A non-dict module_benchmark must be reported, not crash later checks."""
    violations = evidence_gate._validate_benchmark_evidence(
        {"module_benchmark": ["not", "a", "dict"]},
        "candidate",
    )
    assert any("module_benchmark" in v[0] for v in violations)


class TestSkippedCriticalScenarios:
    """Blocking mode must fail when critical scenarios are skipped."""

    def test_skipped_large_body_detected(self):
        """Skipped large-body scenario is detected."""
        report = {
            "scenarios": [
                {"name": "plain-small", "status": "pass"},
                {"name": "large-body", "status": "skipped", "reason": "fixture_not_found"},
                {"name": "streaming-first", "status": "pass"},
            ]
        }
        skipped = _check_skipped_scenarios(report)
        assert len(skipped) == 1
        assert skipped[0][0] == "large-body"
        assert skipped[0][1] == "fixture_not_found"

    def test_all_pass_no_skipped(self):
        """No skipped critical scenarios returns empty list."""
        report = {
            "scenarios": [
                {"name": "plain-small", "status": "pass"},
                {"name": "large-body", "status": "pass"},
                {"name": "streaming-first", "status": "pass"},
            ]
        }
        assert _check_skipped_scenarios(report) == []

    def test_eight_scenario_contract_rejects_skipped_chunked_medium(self):
        """The eight-scenario release contract makes chunked-medium blocking."""
        report = {
            "scenarios": [
                {"name": "plain-small", "status": "pass"},
                {"name": "chunked-medium", "status": "skipped", "reason": "fixture_not_found"},
                {"name": "large-body", "status": "pass"},
                {"name": "streaming-first", "status": "pass"},
            ]
        }
        assert _check_skipped_scenarios(report) == [
            ("chunked-medium", "fixture_not_found")
        ]

    def test_empty_report_no_skipped(self):
        """Empty report has no skipped scenarios."""
        assert _check_skipped_scenarios({}) == []


# ---------------------------------------------------------------------------
# Path-coverage invariants (Requirement: critical scenarios must actually
# exercise their target production paths, not just report "completed")
# ---------------------------------------------------------------------------

class TestPathCoverageInvariants:
    """Blocking mode must reject evidence when target paths were not hit."""

    def test_streaming_first_with_zero_streaming_ratio_is_violation(self):
        """streaming-first with streaming_ratio=0 and zero_copy=0 is rejected."""
        report = {
            "module_benchmark": {
                "scenarios": [
                    {
                        "name": "streaming-first",
                        "status": "completed",
                        "scenario_config": "explicit-streaming",
                        "compression": "none",
                        "transfer_encoding": "chunked",
                        "metrics": {
                            "streaming_ratio": 0.0,
                            "fullbuffer_ratio": 1.0,
                            "streaming_path_hits": 0,
                            "zero_copy_output_total": 0,
                            "copied_output_total": 0,
                        },
                    },
                ]
            }
        }
        violations = _check_path_coverage(report)
        assert len(violations) == 6
        names = {v[0] for v in violations}
        assert names == {"streaming-first"}

    def test_streaming_first_with_valid_path_is_not_violation(self):
        """streaming-first with streaming_ratio>0 and zero_copy>0 passes."""
        report = {
            "module_benchmark": {
                "scenarios": [
                    {
                        "name": "streaming-first",
                        "status": "completed",
                        "scenario_config": "explicit-streaming",
                        "compression": "none",
                        "transfer_encoding": "chunked",
                        "metrics": {
                            "streaming_ratio": 0.8,
                            "fullbuffer_ratio": 0.2,
                            "streaming_path_hits": 820,
                            "streaming_requests_total": 1000,
                            "precommit_failopen_total": 50,
                            "zero_copy_output_total": 500,
                            "copied_output_total": 0,
                        },
                    },
                ]
            }
        }
        assert _check_path_coverage(report) == []

    def test_streaming_first_missing_failopen_counter_is_violation(self):
        """Uncompressed streaming evidence must include the fallback numerator."""
        report = _load_canonical_module_baseline()
        _scenario(report, "streaming-first")["metrics"].pop(
            "precommit_failopen_total"
        )

        violations = _check_path_coverage(report)

        assert any(
            name == "streaming-first" and metric == "fallback_rate"
            for name, metric, _label in violations
        )

    def test_gzip_large_without_decompression_is_violation(self):
        """gzip-large must show decompression_fullbuffer_total > 0."""
        report = {
            "module_benchmark": {
                "scenarios": [
                    {
                        "name": "gzip-large",
                        "status": "completed",
                        "scenario_config": "explicit-defaults",
                        "compression": "gzip",
                        "transfer_encoding": "identity",
                        "metrics": {
                            "decompression_fullbuffer_total": 0,
                            "fullbuffer_path_hits": 0,
                        },
                    },
                ]
            }
        }
        violations = _check_path_coverage(report)
        assert len(violations) == 2
        assert all(v[0] == "gzip-large" for v in violations)

    def test_gzip_large_with_decompression_is_not_violation(self):
        """gzip-large with decompression_fullbuffer_total > 0 passes."""
        report = {
            "module_benchmark": {
                "scenarios": [
                    {
                        "name": "gzip-large",
                        "status": "completed",
                        "scenario_config": "explicit-defaults",
                        "compression": "gzip",
                        "transfer_encoding": "identity",
                        "metrics": {
                            "decompression_fullbuffer_total": 1030,
                            "fullbuffer_path_hits": 1030,
                        },
                    },
                ]
            }
        }
        assert _check_path_coverage(report) == []

    def test_skipped_scenario_not_checked_for_path_coverage(self):
        """Skipped scenarios are not subject to path-coverage checks."""
        report = {
            "module_benchmark": {
                "scenarios": [
                    {
                        "name": "streaming-first",
                        "status": "skipped",
                        "metrics": {},
                    },
                ]
            }
        }
        assert _check_path_coverage(report) == []

    def test_current_baseline_passes_compressed_path_coverage(self):
        """The regenerated baseline exercises every required module path."""
        baseline_path = (
            Path(__file__).resolve().parents[3]
            / "perf"
            / "baselines"
            / "module-baseline-091.json"
        )
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        assert _check_path_coverage(baseline) == []


# ---------------------------------------------------------------------------
# Baseline evidence integrity validation (Requirement: baseline must pass
# the same integrity checks as the current report)
# ---------------------------------------------------------------------------

class TestBaselineEvidenceIntegrity:
    """Baselines must pass the same integrity checks as current evidence."""

    def test_current_baseline_has_no_integrity_gaps(self):
        """The regenerated canonical eight-scenario baseline is complete."""
        baseline_path = (
            Path(__file__).resolve().parents[3]
            / "perf"
            / "baselines"
            / "module-baseline-091.json"
        )
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        violations = _validate_benchmark_evidence(baseline, role="baseline")

        assert violations == []

    def test_current_contract_rejects_legacy_profile_metadata(self):
        """A non-0.9.1 report cannot reintroduce the removed profile field."""
        report = {
            "module_benchmark": {
                "scenarios": [{
                    "name": "plain-small",
                    "profile": "balanced",
                }],
            },
            "baseline_policy": {
                "source_git_commit": "a" * 40,
                "source_artifact": "perf/baselines/module-baseline-092-raw.json",
            },
        }

        violations = evidence_gate._legacy_scenario_contract_violations(
            report, role="current"
        )

        assert violations == [(
            "current.scenario_metadata",
            "plain-small: legacy profile field is not part of the 0.9.2 "
            "evidence contract; use scenario_config",
        )]

    @pytest.mark.parametrize(
        ("scenario", "field", "value"),
        [
            ("plain-small", "scenario_config", "explicit-streaming"),
            ("plain-small", "compression", "gzip"),
            ("plain-small", "transfer_encoding", "chunked"),
            ("chunked-medium", "scenario_config", "explicit-streaming"),
            ("chunked-medium", "compression", "gzip"),
            ("chunked-medium", "transfer_encoding", "identity"),
            ("gzip-large", "transfer_encoding", "chunked"),
            ("large-body", "scenario_config", "explicit-streaming"),
            ("large-body", "compression", "gzip"),
            ("large-body", "transfer_encoding", "chunked"),
            ("streaming-first", "scenario_config", "explicit-defaults"),
            ("streaming-first", "compression", "gzip"),
            ("streaming-first", "transfer_encoding", "identity"),
            ("brotli-streaming-first", "scenario_config", "explicit-defaults"),
            ("brotli-streaming-first", "compression", "gzip"),
            ("brotli-streaming-first", "transfer_encoding", "identity"),
        ],
    )
    def test_all_scenario_metadata_mutations_fail_blocking_validation(
        self, scenario, field, value
    ):
        """Scenario metadata mutations must fail blocking validation."""
        report = _load_canonical_module_baseline()
        _scenario(report, scenario)[field] = value

        violations = _validate_benchmark_evidence(report, role="baseline")

        assert any(
            check == "baseline.path_coverage"
            and scenario in reason
            and f"metric={field}" in reason
            for check, reason in violations
        )

    @pytest.mark.parametrize(
        ("scenario", "metric"),
        [
            ("plain-small", "fullbuffer_path_hits"),
            ("chunked-medium", "fullbuffer_path_hits"),
            ("large-body", "fullbuffer_path_hits"),
            ("streaming-first", "streaming_path_hits"),
            ("gzip-large", "decompression_fullbuffer_total"),
            ("gzip-streaming-first", "decompression_streaming_total"),
            ("deflate-streaming-first", "decompression_streaming_total"),
            ("brotli-streaming-first", "decompression_streaming_total"),
        ],
    )
    def test_all_target_path_mutations_fail_blocking_validation(
        self, scenario, metric
    ):
        """Target path counter mutations must fail blocking validation."""
        report = _load_canonical_module_baseline()
        _scenario(report, scenario)["metrics"][metric] = 0

        violations = _validate_benchmark_evidence(report, role="baseline")

        assert any(
            check == "baseline.path_coverage"
            and scenario in reason
            and f"metric={metric}" in reason
            for check, reason in violations
        )

    @pytest.mark.parametrize("invalid", [None, True, "1", -1])
    @pytest.mark.parametrize(
        ("scenario", "metric"),
        [
            ("streaming-first", "copied_output_total"),
            ("streaming-first", "streaming_path_hits"),
            ("plain-small", "fullbuffer_path_hits"),
            ("gzip-large", "decompression_fullbuffer_total"),
            ("gzip-streaming-first", "decompression_streaming_total"),
        ],
    )
    def test_path_counters_require_nonnegative_integers(
        self, scenario, metric, invalid
    ):
        """Path counters must be non-negative integers."""
        report = _load_canonical_module_baseline()
        metrics = _scenario(report, scenario)["metrics"]
        if invalid is None:
            metrics.pop(metric)
        else:
            metrics[metric] = invalid

        violations = _validate_benchmark_evidence(report, role="baseline")

        assert any(
            check == "baseline.path_coverage"
            and scenario in reason
            for check, reason in violations
        )

    def test_current_verbatim_baseline_uses_retained_raw_artifact(self):
        """Verbatim baseline must reference the retained raw artifact."""
        report = _load_canonical_module_baseline()

        assert report["baseline_policy"]["type"] == "verbatim_run"
        assert report["baseline_policy"]["normalization"] == "none"
        assert report["baseline_policy"]["source_artifact"].endswith(
            "module-baseline-091-raw.json"
        )
        violations = _validate_benchmark_evidence(report, role="baseline")
        assert not any(
            check == "baseline.baseline_policy" for check, _reason in violations
        )

    @pytest.mark.parametrize(
        "field",
        [
            "source_git_commit",
            "source_run",
            "source_artifact",
            "adjustments",
            "adjustment_reason",
            "adjustment_date",
        ],
    )
    def test_conservative_normalized_baseline_requires_audit_metadata(self, field):
        """Conservative normalized baseline requires all audit metadata fields."""
        report = _load_canonical_module_baseline()
        policy = report["baseline_policy"]
        policy["type"] = "conservative_normalized"
        policy["normalization"] = "conservative"
        policy["source_artifact"] = "actions/runs/123/artifacts/456"
        policy.update(
            {
                "adjustments": {},
                "adjustment_reason": "test adjustment",
                "adjustment_date": "2026-07-28",
            }
        )
        policy.pop(field)

        violations = _validate_benchmark_evidence(report, role="baseline")

        assert any(
            check == "baseline.baseline_policy" and field in reason
            for check, reason in violations
        )

    @pytest.mark.parametrize("placeholder", ["", "not-recorded", "unknown"])
    def test_future_normalized_baseline_rejects_unlocatable_artifact(
        self, placeholder
    ):
        """Normalized baseline rejects unlocatable source artifact placeholders."""
        report = _load_canonical_module_baseline()
        policy = report["baseline_policy"]
        policy["type"] = "conservative_normalized"
        policy["normalization"] = "conservative"
        policy["source_artifact"] = placeholder

        violations = _validate_benchmark_evidence(report, role="baseline")

        assert any(
            check == "baseline.baseline_policy"
            and "source_artifact" in reason
            for check, reason in violations
        )

    @pytest.mark.parametrize(
        ("field", "value", "reason_fragment"),
        [
            ("precommit_failopen_total", None, "missing precommit_failopen_total"),
            ("precommit_failopen_total", "0", "must be an integer"),
            ("streaming_requests_total", None, "missing streaming_requests_total"),
            ("streaming_requests_total", 0, "must be > 0"),
        ],
    )
    def test_canonical_streaming_counters_are_complete_and_typed(
        self, field, value, reason_fragment,
    ):
        """Canonical fallback evidence distinguishes missing and invalid counters."""
        report = _load_canonical_module_baseline()
        metrics = _scenario(report, "streaming-first")["metrics"]
        if value is None:
            metrics.pop(field)
        else:
            metrics[field] = value

        violations = _validate_benchmark_evidence(report, role="baseline")

        assert any(
            check == "baseline.fallback_rate"
            and "streaming-first" in reason
            and reason_fragment in reason
            for check, reason in violations
        )


# ---------------------------------------------------------------------------
# Scenario source environment consistency: a baseline must never mix
# scenarios measured under a different environment than its top-level
# canonical environment claims.
# ---------------------------------------------------------------------------

class TestScenarioSourceEnvironment:
    """scenario_sources entries must prove a matching environment."""

    @staticmethod
    def _canonical_source(report: dict) -> dict:
        """Return the source environment declared by the canonical report."""
        module_benchmark = report["module_benchmark"]
        return {
            field: module_benchmark[field]
            for field in ("platform", "load_generator", "nginx_version")
        }

    def _baseline_with_source(self, source: dict) -> dict:
        report = _load_canonical_module_baseline()
        report["baseline_policy"]["scenario_sources"] = {
            "streaming-first": source
        }
        return report

    def test_matching_structured_environment_is_accepted(self):
        """Scenario source with matching environment is accepted."""
        canonical = _load_canonical_module_baseline()
        source = self._canonical_source(canonical)
        source["source_run"] = "same canonical run"
        report = self._baseline_with_source(source)

        assert _scenario_source_environment_violations(
            report, role="baseline"
        ) == []

    @pytest.mark.parametrize(
        ("field", "actual"),
        [
            ("platform", "darwin-arm64"),
            ("load_generator", "hey"),
            ("nginx_version", "nginx version: nginx/1.24.0"),
        ],
    )
    def test_diverging_source_environment_is_rejected(self, field, actual):
        """Scenario source with diverging environment field is rejected."""
        canonical = _load_canonical_module_baseline()
        source = self._canonical_source(canonical)
        source["source_run"] = "diverging source run"
        source[field] = actual
        report = self._baseline_with_source(source)

        violations = _scenario_source_environment_violations(
            report, role="baseline"
        )

        assert len(violations) == 1
        check, reason = violations[0]
        assert check == "baseline.baseline_policy"
        assert "streaming-first" in reason
        assert field in reason
        assert "does not match canonical environment" in reason

    @pytest.mark.parametrize(
        "field", ["platform", "load_generator", "nginx_version"]
    )
    def test_undeclared_source_environment_field_is_rejected(self, field):
        """Scenario source missing a required environment field is rejected."""
        canonical = _load_canonical_module_baseline()
        source = self._canonical_source(canonical)
        del source[field]
        report = self._baseline_with_source(source)

        violations = _scenario_source_environment_violations(
            report, role="baseline"
        )

        assert len(violations) == 1
        check, reason = violations[0]
        assert check == "baseline.baseline_policy"
        assert f"must declare {field}" in reason

    def test_source_entry_for_unknown_scenario_is_rejected(self):
        """Scenario source entry for an unknown scenario name is rejected."""
        report = _load_canonical_module_baseline()
        report["baseline_policy"]["scenario_sources"] = {
            "no-such-scenario": {
                **self._canonical_source(report),
            }
        }

        violations = _scenario_source_environment_violations(
            report, role="baseline"
        )

        assert any("no matching scenario" in reason for _check, reason in violations)

    def test_non_object_scenario_sources_is_rejected(self):
        """Non-object scenario_sources value is rejected."""
        report = _load_canonical_module_baseline()
        report["baseline_policy"]["scenario_sources"] = ["streaming-first"]

        violations = _scenario_source_environment_violations(
            report, role="baseline"
        )

        assert violations == [
            (
                "baseline.baseline_policy",
                "scenario_sources must be an object keyed by scenario name",
            )
        ]

    def test_mixed_environment_baseline_fails_full_validation(self):
        """A mixed-environment scenario merge surfaces in the blocking contract."""
        canonical = _load_canonical_module_baseline()
        source = self._canonical_source(canonical)
        source["nginx_version"] = "nginx version: nginx/1.24.0"
        source["source_run"] = "1000 requests at 2026-07-19T09:03:37Z"
        report = self._baseline_with_source(source)

        violations = _validate_benchmark_evidence(report, role="baseline")

        assert any(
            check == "baseline.baseline_policy"
            and "does not match canonical environment" in reason
            for check, reason in violations
        )

    def test_canonical_baseline_rejects_one_failopen_below_five_percent(self):
        """Canonical evidence requires zero fail-open, not merely <= 5 percent."""
        report = _load_canonical_module_baseline()
        metrics = _scenario(report, "streaming-first")["metrics"]
        metrics["streaming_requests_total"] = 1000
        metrics["precommit_failopen_total"] = 1

        violations = _validate_benchmark_evidence(report, role="baseline")

        assert any(
            check == "baseline.fallback_rate"
            and "actual=1" in reason
            for check, reason in violations
        )

    def test_current_evidence_allows_failopen_at_five_percent(self):
        """Non-canonical current evidence continues to use the 5 percent cap."""
        report = _load_canonical_module_baseline()
        metrics = _scenario(report, "streaming-first")["metrics"]
        metrics["streaming_requests_total"] = 1000
        metrics["precommit_failopen_total"] = 50
        metrics["fallback_rate"] = 0.05

        violations = _validate_benchmark_evidence(report, role="current")

        assert all("fallback_rate" not in reason for _check, reason in violations)

    @pytest.mark.parametrize(
        "name", ["gzip-streaming-first", "deflate-streaming-first"]
    )
    def test_compressed_streaming_missing_failopen_counter_still_fails(self, name):
        """Both compressed streaming paths keep the real fallback-counter contract."""
        report = _load_canonical_module_baseline()
        _scenario(report, name)["metrics"].pop("precommit_failopen_total")

        violations = _validate_benchmark_evidence(report, role="baseline")

        assert any(name in reason for _check, reason in violations)

    def _minimal_baseline_report(self) -> dict:
        """An eight-scenario baseline that passes path-coverage and memory checks."""
        scenario_defs = [
            ("plain-small", "balanced", "none", "identity", False),
            ("chunked-medium", "balanced", "none", "chunked", False),
            ("gzip-large", "balanced", "gzip", "identity", False),
            ("large-body", "balanced", "none", "identity", False),
            ("streaming-first", "streaming_first", "none", "chunked", True),
            ("gzip-streaming-first", "streaming_first", "gzip", "chunked", True),
            ("deflate-streaming-first", "streaming_first", "deflate", "chunked", True),
            ("brotli-streaming-first", "streaming_first", "brotli", "chunked", True),
        ]
        scenarios = []
        for name, profile, comp, te, streaming in scenario_defs:
            metrics = self._minimal_scenario_metrics(name, streaming)
            scenarios.append({
                "name": name,
                "status": "completed",
                "scenario_config": (
                    "explicit-streaming"
                    if profile == "streaming_first"
                    else "explicit-defaults"
                ),
                "compression": comp,
                "transfer_encoding": te,
                "metrics": metrics,
            })
        return {
            "module_benchmark": {
                "platform": "linux-x86_64",
                "load_generator": "ab",
                "nginx_version": "nginx version: nginx/1.24.0",
                "scenarios": scenarios,
            },
        }

    @staticmethod
    def _minimal_scenario_metrics(name: str, streaming: bool) -> dict:
        """Build the metrics dict for one minimal-baseline scenario."""
        metrics = {
            "fullbuffer_path_hits": 1030 if not streaming else 0,
            "streaming_path_hits": 1030 if streaming else 0,
            "streaming_ratio": 1.0 if streaming else 0.0,
            "fullbuffer_ratio": 0.0 if streaming else 1.0,
            "streaming_requests_total": 1030,
            "precommit_failopen_total": 0,
            "zero_copy_output_total": 500,
            "copied_output_total": 0,
            "input_bytes": 100,
            "baseline_rss_bytes": 1000,
            "peak_rss_bytes": 1100,
        }
        if name in ("gzip-large", "gzip-streaming-first"):
            metrics["decompression_streaming_total"] = (
                1030 if streaming else 0
            )
            metrics["decompression_fullbuffer_total"] = (
                1030 if not streaming else 0
            )
        return metrics

    @pytest.mark.parametrize(
        "type_value",
        ["", None, 0, 1234, "anything", "verbatim", "VERBATIM_RUN"],
    )
    def test_baseline_policy_rejects_unsupported_or_missing_type(self, type_value):
        """Unknown, empty, missing, and wrong-typed baseline_policy.type fail closed."""
        report = self._minimal_baseline_report()
        policy = {
            "source_git_commit": "0123456789abcdef0123456789abcdef01234567",
            "source_run": "actions/runs/999",
            "source_artifact": "perf/baselines/raw.json",
            "measurement_timestamp": "2026-01-01T00:00:00Z",
            "normalization": "none",
        }
        if type_value is not None:
            policy["type"] = type_value
        report["baseline_policy"] = policy
        violations = _validate_benchmark_evidence(report, role="baseline")
        assert any(
            check == "baseline.baseline_policy" and "type" in reason
            for check, reason in violations
        )

    def test_verbatim_baseline_requires_full_sha_and_none_normalization(self):
        """A verbatim_run policy must carry a 40-char SHA and normalization=none."""
        report = self._minimal_baseline_report()
        report["baseline_policy"] = {
            "type": "verbatim_run",
            "source_git_commit": "012345",
            "source_run": "actions/runs/999",
            "source_artifact": "perf/baselines/raw.json",
            "measurement_timestamp": "2026-01-01T00:00:00Z",
            "normalization": "adjusted",
        }
        violations = _validate_benchmark_evidence(report, role="baseline")
        assert any(
            "40-character SHA" in reason for _check, reason in violations
        )
        assert any(
            "normalization must be 'none'" in reason for _check, reason in violations
        )

    def test_verbatim_baseline_requires_measurement_timestamp(self):
        """A verbatim_run policy without measurement_timestamp is rejected."""
        report = self._minimal_baseline_report()
        report["baseline_policy"] = {
            "type": "verbatim_run",
            "source_git_commit": "0123456789abcdef0123456789abcdef01234567",
            "source_run": "actions/runs/999",
            "source_artifact": "perf/baselines/raw.json",
            "normalization": "none",
        }
        violations = _validate_benchmark_evidence(report, role="baseline")
        assert any("measurement_timestamp" in reason for _check, reason in violations)

    def test_conservative_normalized_still_requires_adjustment_fields(self):
        """A conservative_normalized policy must keep adjustment metadata."""
        report = self._minimal_baseline_report()
        report["baseline_policy"] = {
            "type": "conservative_normalized",
            "source_git_commit": "0123456789abcdef0123456789abcdef01234567",
            "source_run": "actions/runs/999",
            "source_artifact": "perf/baselines/raw.json",
        }
        violations = _validate_benchmark_evidence(report, role="baseline")
        for field in ("adjustments", "adjustment_reason", "adjustment_date"):
            assert any(field in reason for _check, reason in violations)

    def test_valid_baseline_requires_zero_canonical_failopen(self):
        """Canonical evidence passes at zero fail-open and rejects even 1%."""
        report = {
            "module_benchmark": {
                "nginx_version": "nginx/1.28.2",
                "platform": "linux-x86_64",
                "load_generator": "ab",
                "scenarios": [
                    {
                        "name": "plain-small",
                        "status": "completed",
                        "scenario_config": "explicit-defaults",
                        "compression": "none",
                        "transfer_encoding": "identity",
                        "metrics": {
                            "input_bytes": 100,
                            "baseline_rss_bytes": 1000,
                            "peak_rss_bytes": 1100,
                            "streaming_ratio": 0.0,
                            "fullbuffer_ratio": 1.0,
                            "fullbuffer_path_hits": 1,
                        },
                    },
                    {
                        "name": "large-body",
                        "status": "completed",
                        "scenario_config": "explicit-defaults",
                        "compression": "none",
                        "transfer_encoding": "identity",
                        "metrics": {
                            "input_bytes": 200,
                            "baseline_rss_bytes": 2000,
                            "peak_rss_bytes": 2200,
                            "fullbuffer_path_hits": 1,
                        },
                    },
                    {
                        "name": "chunked-medium",
                        "status": "completed",
                        "scenario_config": "explicit-defaults",
                        "compression": "none",
                        "transfer_encoding": "chunked",
                        "metrics": {
                            "input_bytes": 125,
                            "baseline_rss_bytes": 1250,
                            "peak_rss_bytes": 1400,
                            "fullbuffer_path_hits": 1,
                        },
                    },
                    {
                        "name": "streaming-first",
                        "status": "completed",
                        "scenario_config": "explicit-streaming",
                        "compression": "none",
                        "transfer_encoding": "chunked",
                        "metrics": {
                            "streaming_ratio": 0.8,
                            "fullbuffer_ratio": 0.2,
                            "streaming_path_hits": 820,
                            "streaming_requests_total": 1000,
                            "precommit_failopen_total": 0,
                            "zero_copy_output_total": 500,
                            "copied_output_total": 0,
                            "input_bytes": 300,
                            "baseline_rss_bytes": 3000,
                            "peak_rss_bytes": 3300,
                        },
                    },
                    {
                        "name": "gzip-large",
                        "status": "completed",
                        "scenario_config": "explicit-defaults",
                        "compression": "gzip",
                        "transfer_encoding": "identity",
                        "metrics": {
                            "decompression_fullbuffer_total": 1030,
                            "fullbuffer_path_hits": 1030,
                            "input_bytes": 150,
                            "baseline_rss_bytes": 1500,
                            "peak_rss_bytes": 1700,
                        },
                    },
                    {
                        "name": "gzip-streaming-first",
                        "status": "completed",
                        "scenario_config": "explicit-streaming",
                        "compression": "gzip",
                        "transfer_encoding": "chunked",
                        "metrics": {
                            "decompression_streaming_total": 800,
                            "streaming_path_hits": 1000,
                            "streaming_ratio": 1.0,
                            "fullbuffer_ratio": 0.0,
                            "streaming_requests_total": 1000,
                            "precommit_failopen_total": 0,
                            "zero_copy_output_total": 500,
                            "copied_output_total": 0,
                            "input_bytes": 300,
                            "baseline_rss_bytes": 3000,
                            "peak_rss_bytes": 3500,
                        },
                    },
                    {
                        "name": "deflate-streaming-first",
                        "status": "completed",
                        "scenario_config": "explicit-streaming",
                        "compression": "deflate",
                        "transfer_encoding": "chunked",
                        "metrics": {
                            "decompression_streaming_total": 800,
                            "streaming_path_hits": 1000,
                            "streaming_ratio": 1.0,
                            "fullbuffer_ratio": 0.0,
                            "streaming_requests_total": 1000,
                            "precommit_failopen_total": 0,
                            "zero_copy_output_total": 500,
                            "copied_output_total": 0,
                            "input_bytes": 300,
                            "baseline_rss_bytes": 3000,
                            "peak_rss_bytes": 3500,
                        },
                    },
                    {
                        "name": "brotli-streaming-first",
                        "status": "completed",
                        "scenario_config": "explicit-streaming",
                        "compression": "brotli",
                        "transfer_encoding": "chunked",
                        "metrics": {
                            "decompression_streaming_total": 800,
                            "streaming_path_hits": 1000,
                            "streaming_ratio": 1.0,
                            "fullbuffer_ratio": 0.0,
                            "streaming_requests_total": 1000,
                            "precommit_failopen_total": 0,
                            "zero_copy_output_total": 500,
                            "copied_output_total": 0,
                            "input_bytes": 300,
                            "baseline_rss_bytes": 3000,
                            "peak_rss_bytes": 3500,
                        },
                    },
                ],
            },
        }
        assert _canonical_baseline_fallback_violations(
            report, role="baseline"
        ) == []

        gzip_streaming = next(
            scenario
            for scenario in report["module_benchmark"]["scenarios"]
            if scenario["name"] == "gzip-streaming-first"
        )
        gzip_streaming["metrics"]["precommit_failopen_total"] = 10
        violations = _canonical_baseline_fallback_violations(
            report, role="baseline"
        )
        assert any(
            check == "baseline.fallback_rate"
            and "gzip-streaming-first" in reason
            for check, reason in violations
        )

    def test_fallback_rate_consistency_passes_when_matched(self):
        """No violation when stored fallback_rate equals derived value."""
        report = {
            "module_benchmark": {
                "scenarios": [
                    {
                        "name": "streaming-first",
                        "metrics": {
                            "fallback_rate": 0.0,
                            "streaming_fallback_total": 0,
                            "streaming_requests_total": 1030,
                            "precommit_failopen_total": 0,
                        },
                    },
                    {
                        "name": "chunked-medium",
                        "metrics": {
                            "fallback_rate": 0.05,
                            "streaming_fallback_total": 1030,
                            "streaming_requests_total": 100,
                            "precommit_failopen_total": 5,
                        },
                    },
                ],
            },
        }
        assert _fallback_rate_consistency_violations(
            report, role="baseline"
        ) == []

    @staticmethod
    def _fallback_report(**metrics):
        """Build one scenario with only the fallback-rate evidence fields."""
        return {
            "module_benchmark": {
                "scenarios": [{
                    "name": "fallback-case",
                    "metrics": metrics,
                }],
            },
        }

    def test_fallback_rate_consistency_fails_when_mismatched(self):
        """Violation when stored fallback_rate differs from derived value."""
        report = {
            "module_benchmark": {
                "scenarios": [
                    {
                        "name": "chunked-medium",
                        "metrics": {
                            "fallback_rate": 1.0,
                            "streaming_fallback_total": 0,
                            "streaming_requests_total": 1030,
                            "precommit_failopen_total": 0,
                        },
                    },
                ],
            },
        }
        violations = _fallback_rate_consistency_violations(
            report, role="baseline"
        )
        assert any(
            check == "baseline.fallback_rate_consistency"
            and "chunked-medium" in reason
            and "1.0" in reason
            for check, reason in violations
        )

    def test_fallback_rate_consistency_zero_requests(self):
        """No violation when streaming_requests_total is 0 and rate is 0."""
        report = self._fallback_report(
            fallback_rate=0.0,
            streaming_fallback_total=0,
            streaming_requests_total=0,
            precommit_failopen_total=0,
        )
        assert _fallback_rate_consistency_violations(
            report, role="baseline"
        ) == []

    def test_zero_requests_with_failopen_is_rejected(self):
        """A zero-request scenario cannot contain a fail-open event."""
        report = self._fallback_report(
            fallback_rate=0.0,
            streaming_requests_total=0,
            precommit_failopen_total=1,
        )
        violations = _fallback_rate_consistency_violations(report, "current")
        assert any(
            "field precommit_failopen_total" in reason
            and "expected='0 when streaming_requests_total is 0'" in reason
            for _check, reason in violations
        )

    def test_zero_requests_with_nonzero_rate_is_rejected(self):
        """The stored rate must be zero when there were no requests."""
        report = self._fallback_report(
            fallback_rate=0.1,
            streaming_requests_total=0,
            precommit_failopen_total=0,
        )
        violations = _fallback_rate_consistency_violations(report, "baseline")
        assert any(
            "field fallback_rate" in reason
            and "expected=0.0" in reason
            and "counter pair" in reason
            for _check, reason in violations
        )

    @pytest.mark.parametrize(
        "field",
        [
            "fallback_rate",
            "precommit_failopen_total",
            "streaming_requests_total",
        ],
    )
    def test_missing_fallback_rate_evidence_is_rejected(self, field):
        """Every scenario must carry all three fallback-rate fields."""
        values = {
            "fallback_rate": 0.0,
            "precommit_failopen_total": 0,
            "streaming_requests_total": 1030,
        }
        values.pop(field)
        violations = _fallback_rate_consistency_violations(
            self._fallback_report(**values), "baseline",
        )
        assert any(
            f"field {field}" in reason
            and "actual='<missing>'" in reason
            and "counter pair" in reason
            for _check, reason in violations
        )

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("fallback_rate", True),
            ("precommit_failopen_total", True),
            ("streaming_requests_total", False),
        ],
    )
    def test_boolean_fallback_evidence_is_rejected(self, field, value):
        """Booleans must not pass Python's integer or numeric checks."""
        values = {
            "fallback_rate": 0.0,
            "precommit_failopen_total": 0,
            "streaming_requests_total": 1030,
        }
        values[field] = value
        violations = _fallback_rate_consistency_violations(
            self._fallback_report(**values), "current",
        )
        assert any(f"field {field}" in reason for _check, reason in violations)

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("fallback_rate", "0.0"),
            ("precommit_failopen_total", "0"),
            ("streaming_requests_total", "1030"),
        ],
    )
    def test_string_fallback_evidence_is_rejected(self, field, value):
        """Numeric-looking strings are not valid JSON numeric evidence."""
        values = {
            "fallback_rate": 0.0,
            "precommit_failopen_total": 0,
            "streaming_requests_total": 1030,
        }
        values[field] = value
        violations = _fallback_rate_consistency_violations(
            self._fallback_report(**values), "baseline",
        )
        assert any(f"field {field}" in reason for _check, reason in violations)

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_nonfinite_stored_fallback_rate_is_rejected(self, value):
        """The validator explicitly rejects json.loads NaN/Infinity values."""
        report = self._fallback_report(
            fallback_rate=value,
            precommit_failopen_total=0,
            streaming_requests_total=1030,
        )
        violations = _fallback_rate_consistency_violations(report, "current")
        assert any(
            "field fallback_rate" in reason
            and "finite JSON number in [0.0, 1.0]" in reason
            for _check, reason in violations
        )

    @pytest.mark.parametrize("value", [-0.1, 1.000001])
    def test_stored_fallback_rate_must_be_bounded(self, value):
        """Stored fallback rates must stay in the closed unit interval."""
        report = self._fallback_report(
            fallback_rate=value,
            precommit_failopen_total=0,
            streaming_requests_total=1030,
        )
        violations = _fallback_rate_consistency_violations(report, "baseline")
        assert any(
            "field fallback_rate" in reason
            and "finite JSON number in [0.0, 1.0]" in reason
            for _check, reason in violations
        )

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("precommit_failopen_total", -1),
            ("streaming_requests_total", -1),
        ],
    )
    def test_negative_fallback_counter_is_rejected(self, field, value):
        """Counters are exact non-negative integers."""
        values = {
            "fallback_rate": 0.0,
            "precommit_failopen_total": 0,
            "streaming_requests_total": 1030,
        }
        values[field] = value
        violations = _fallback_rate_consistency_violations(
            self._fallback_report(**values), "current",
        )
        assert any(f"field {field}" in reason for _check, reason in violations)

    def test_failopen_counter_cannot_exceed_requests(self):
        """A counter pair with fail-open events above requests is invalid."""
        report = self._fallback_report(
            fallback_rate=0.0,
            precommit_failopen_total=101,
            streaming_requests_total=100,
        )
        violations = _fallback_rate_consistency_violations(report, "baseline")
        assert any(
            "field precommit_failopen_total" in reason
            and "expected='<= streaming_requests_total'" in reason
            and "101" in reason
            and "100" in reason
            for _check, reason in violations
        )

    @pytest.mark.parametrize("role", ["current", "baseline"])
    def test_fallback_rate_check_applies_to_current_and_baseline(self, role):
        """Both report roles execute the same strict consistency check."""
        report = self._fallback_report(
            fallback_rate=1.0,
            precommit_failopen_total=0,
            streaming_requests_total=1030,
        )
        violations = _validate_benchmark_evidence(report, role=role)
        assert any(
            check == f"{role}.fallback_rate_consistency"
            and "fallback-case" in reason
            and "field fallback_rate" in reason
            and "actual=1.0" in reason
            and "expected=0.0" in reason
            and "counter pair" in reason
            for check, reason in violations
        )

    def test_unknown_nginx_version_is_rejected(self):
        """An 'unknown' nginx_version fails evidence validation."""
        report = {
            "module_benchmark": {
                "nginx_version": "unknown (placeholder)",
                "scenarios": [
                    {
                        "name": "plain-small",
                        "status": "completed",
                        "metrics": {
                            "input_bytes": 100,
                            "baseline_rss_bytes": 1000,
                            "peak_rss_bytes": 1100,
                            "streaming_ratio": 0.0,
                            "fullbuffer_ratio": 1.0,
                        },
                    },
                    {
                        "name": "large-body",
                        "status": "completed",
                        "metrics": {
                            "input_bytes": 200,
                            "baseline_rss_bytes": 2000,
                            "peak_rss_bytes": 2200,
                        },
                    },
                    {
                        "name": "chunked-medium",
                        "status": "completed",
                        "scenario_config": "explicit-defaults",
                        "compression": "none",
                        "transfer_encoding": "chunked",
                        "metrics": {
                            "input_bytes": 10_000,
                            "baseline_rss_bytes": 10_000_000,
                            "peak_rss_bytes": 11_500_000,
                        },
                    },
                    {
                        "name": "streaming-first",
                        "status": "completed",
                        "scenario_config": "explicit-streaming",
                        "compression": "none",
                        "transfer_encoding": "chunked",
                        "metrics": {
                            "streaming_ratio": 0.8,
                            "fullbuffer_ratio": 0.2,
                            "streaming_path_hits": 820,
                            "zero_copy_output_total": 500,
                            "input_bytes": 300,
                            "baseline_rss_bytes": 3000,
                            "peak_rss_bytes": 3300,
                        },
                    },
                ],
            }
        }
        violations = _validate_benchmark_evidence(report, role="current")
        assert any("nginx_version" in v[0] for v in violations)


# ---------------------------------------------------------------------------
# Critical scenario completeness (subrequest): missing and incomplete scenarios
# ---------------------------------------------------------------------------

class TestCriticalScenarioCompleteness:
    """Critical scenarios must exist AND be completed — not just 'not skipped'."""

    def test_missing_large_body_detected(self):
        """A completely absent critical scenario is a violation."""
        report = {
            "scenarios": [
                {"name": "plain-small", "status": "completed"},
                {"name": "streaming-first", "status": "completed"},
            ]
        }
        missing = _check_missing_scenarios(report)
        assert "large-body" in missing

    def test_present_but_not_completed_detected(self):
        """A critical scenario with status != completed is incomplete."""
        report = {
            "scenarios": [
                {"name": "plain-small", "status": "completed"},
                {"name": "large-body", "status": "error"},
                {"name": "streaming-first", "status": "completed"},
            ]
        }
        incomplete = _check_scenario_completion(report)
        assert any(name == "large-body" for name, _ in incomplete)

    def test_all_completed_no_incomplete(self):
        """All eight critical release scenarios completed returns empty."""
        report = {
            "scenarios": [
                {"name": "plain-small", "status": "completed"},
                {"name": "chunked-medium", "status": "completed"},
                {"name": "large-body", "status": "completed"},
                {"name": "streaming-first", "status": "completed"},
                {"name": "gzip-large", "status": "completed"},
                {"name": "gzip-streaming-first", "status": "completed"},
                {"name": "deflate-streaming-first", "status": "completed"},
                {"name": "brotli-streaming-first", "status": "completed"},
            ]
        }
        assert _check_missing_scenarios(report) == []
        assert _check_scenario_completion(report) == []

    def test_eight_scenario_contract_rejects_missing_chunked_medium(self):
        """Removing chunked-medium produces missing evidence for the release gate."""
        report = _load_canonical_module_baseline()
        report["module_benchmark"]["scenarios"] = [
            scenario
            for scenario in report["module_benchmark"]["scenarios"]
            if scenario["name"] != "chunked-medium"
        ]

        violations = _validate_benchmark_evidence(report, role="current")

        assert (
            "current.scenario",
            "missing critical scenario: chunked-medium",
        ) in violations

    @pytest.mark.parametrize("status", ["failed", ""])
    def test_eight_scenario_contract_rejects_incomplete_chunked_medium(
        self, status,
    ):
        """Failed or empty chunked-medium status is incomplete evidence."""
        report = _load_canonical_module_baseline()
        _scenario(report, "chunked-medium")["status"] = status

        incomplete = _check_scenario_completion(report)

        assert ("chunked-medium", status or "empty") in incomplete

    def test_validate_rejects_missing_scenario(self):
        """_validate_benchmark_evidence flags a missing critical scenario."""
        report = {
            "module_benchmark": {
                "nginx_version": "nginx/1.28.2",
                "scenarios": [
                    {
                        "name": "plain-small",
                        "status": "completed",
                        "metrics": {
                            "input_bytes": 100,
                            "baseline_rss_bytes": 1000,
                            "peak_rss_bytes": 1100,
                        },
                    },
                    {
                        "name": "streaming-first",
                        "status": "completed",
                        "metrics": {
                            "streaming_ratio": 0.8,
                            "fullbuffer_ratio": 0.2,
                            "streaming_path_hits": 820,
                            "zero_copy_output_total": 500,
                            "input_bytes": 200,
                            "baseline_rss_bytes": 2000,
                            "peak_rss_bytes": 2200,
                        },
                    },
                    # large-body is MISSING
                ],
            }
        }
        violations = _validate_benchmark_evidence(report, role="current")
        missing_violations = [
            v for v in violations if "missing critical" in v[1]
        ]
        assert missing_violations


# ---------------------------------------------------------------------------
# Memory evidence completeness: >= 2 memory points required
# ---------------------------------------------------------------------------

class TestMemoryEvidenceCompleteness:
    """Blocking mode must reject reports with < 2 valid memory points."""

    def test_insufficient_memory_points_flagged(self):
        """A report with only 1 memory point fails validation."""
        report = {
            "module_benchmark": {
                "nginx_version": "nginx/1.28.2",
                "scenarios": [
                    {
                        "name": "plain-small",
                        "status": "completed",
                        "metrics": {
                            "input_bytes": 100,
                            "baseline_rss_bytes": 1000,
                            "peak_rss_bytes": 1100,
                            "streaming_ratio": 0.0,
                            "fullbuffer_ratio": 1.0,
                        },
                    },
                    {
                        "name": "large-body",
                        "status": "completed",
                        "metrics": {
                            "input_bytes": 200,
                            # No peak_rss_bytes → no memory point
                        },
                    },
                    {
                        "name": "streaming-first",
                        "status": "completed",
                        "metrics": {
                            "streaming_ratio": 0.8,
                            "fullbuffer_ratio": 0.2,
                            "streaming_path_hits": 820,
                            "zero_copy_output_total": 500,
                            "input_bytes": 300,
                            # No peak_rss_bytes → no memory point
                        },
                    },
                ],
            }
        }
        violations = _validate_benchmark_evidence(report, role="current")
        memory_violations = [
            v for v in violations if "memory_evidence" in v[0]
        ]
        assert memory_violations

    def test_sufficient_memory_points_pass(self):
        """A report with >= 2 memory points passes the memory check."""
        report = {
            "module_benchmark": {
                "nginx_version": "nginx/1.28.2",
                "scenarios": [
                    {
                        "name": "plain-small",
                        "status": "completed",
                        "metrics": {
                            "input_bytes": 100,
                            "baseline_rss_bytes": 1000,
                            "peak_rss_bytes": 1100,
                            "streaming_ratio": 0.0,
                            "fullbuffer_ratio": 1.0,
                        },
                    },
                    {
                        "name": "large-body",
                        "status": "completed",
                        "metrics": {
                            "input_bytes": 200,
                            "baseline_rss_bytes": 2000,
                            "peak_rss_bytes": 2200,
                        },
                    },
                    {
                        "name": "streaming-first",
                        "status": "completed",
                        "metrics": {
                            "streaming_ratio": 0.8,
                            "fullbuffer_ratio": 0.2,
                            "streaming_path_hits": 820,
                            "zero_copy_output_total": 500,
                            "input_bytes": 300,
                            "baseline_rss_bytes": 3000,
                            "peak_rss_bytes": 3300,
                        },
                    },
                ],
            }
        }
        violations = _validate_benchmark_evidence(report, role="current")
        memory_violations = [
            v for v in violations if "memory_evidence" in v[0]
        ]
        assert not memory_violations


# ---------------------------------------------------------------------------
# Environment compatibility: platform/load_generator/nginx_version match
# ---------------------------------------------------------------------------

class TestEnvironmentCompatibility:
    """Current and baseline environments must match for regression comparison."""

    def test_selected_baseline_version_changes_only_the_resolved_path(
        self, tmp_path, monkeypatch,
    ):
        """The 0.9.2 gate must read its generated baseline, not the 0.9.1 file."""
        baseline_path = (
            tmp_path / "perf" / "baselines" / "module-baseline-092.json"
        )
        baseline_path.parent.mkdir(parents=True)
        baseline_path.write_text(json.dumps({
            "module_benchmark": {
                "platform": "linux-x86_64",
                "load_generator": "ab",
                "nginx_version": "nginx version: nginx/1.24.0",
                "scenarios": [],
            },
        }), encoding="utf-8")
        current = {
            "module_benchmark": {
                "platform": "linux-x86_64",
                "load_generator": "ab",
                "nginx_version": "nginx version: nginx/1.24.0",
                "scenarios": [],
            },
        }

        monkeypatch.setenv("MODULE_BASELINE_VERSION", "092")
        monkeypatch.setattr(evidence_gate, "REPO_ROOT", tmp_path)
        monkeypatch.setattr(
            evidence_gate, "_validate_baseline_evidence",
            lambda *_args: None,
        )

        metrics, has_baseline, exit_rc = evidence_gate._resolve_baseline(
            current,
            parse_args(["--output", str(tmp_path / "evidence.json")]),
            blocking=False,
        )

        assert metrics == {}
        assert has_baseline is True
        assert exit_rc is None

    def test_release_gate_excluded_baseline_is_not_compared(
        self, tmp_path, monkeypatch, capsys,
    ):
        """An explicitly excluded baseline is validated but not used for thresholds."""
        baseline_path = (
            tmp_path / "perf" / "baselines" / "module-baseline-092.json"
        )
        baseline_path.parent.mkdir(parents=True)
        baseline_path.write_text(json.dumps({
            "module_benchmark": {
                "platform": "linux-x86_64",
                "load_generator": "ab",
                "nginx_version": "nginx version: nginx/1.24.0",
                "scenarios": [],
            },
            "baseline_policy": {
                "release_gate_eligible": False,
                "release_gate_exclusion_reason": "remeasure first",
            },
        }), encoding="utf-8")
        monkeypatch.setenv("MODULE_BASELINE_VERSION", "092")
        monkeypatch.setattr(evidence_gate, "REPO_ROOT", tmp_path)
        monkeypatch.setattr(
            evidence_gate, "_validate_baseline_evidence",
            lambda *_args: None,
        )
        # Pin the release-tag check to False so the assertion below is
        # independent of the environment (a tag on HEAD or a release env
        # var would otherwise change the blocking path).
        monkeypatch.setattr(evidence_gate, "_is_release_tag", lambda: False)

        metrics, has_baseline, exit_rc = evidence_gate._resolve_baseline(
            {},
            parse_args(["--output", str(tmp_path / "evidence.json")]),
            blocking=True,
        )

        assert metrics == {}
        assert has_baseline is False
        assert exit_rc is None
        assert "remeasure first" in capsys.readouterr().err

    def test_invalid_baseline_version_is_rejected(self, monkeypatch):
        """Unrecognized baseline versions must not become path components."""
        monkeypatch.setenv("MODULE_BASELINE_VERSION", "../../latest")

        with pytest.raises(ValueError, match="must be one of"):
            evidence_gate._module_baseline_version()

    def test_baseline_head_binding_requires_both_provenance_fields(
        self, monkeypatch,
    ):
        """The report and policy source must identify the same current HEAD."""
        monkeypatch.setattr(
            evidence_gate, "_get_git_commit_full", lambda: "c" * 40
        )
        report = {
            "module_benchmark": {"git_commit": "a" * 40},
            "baseline_policy": {"source_git_commit": "b" * 40},
        }

        violations = evidence_gate._baseline_head_violations(report)

        assert {violation[0] for violation in violations} == {
            "baseline.module_benchmark.git_commit",
            "baseline.baseline_policy.source_git_commit",
        }

    def test_stale_ineligible_baseline_fails_head_binding_before_bypass(
        self, tmp_path, monkeypatch, capsys,
    ):
        """An excluded stale baseline cannot silently bypass release binding."""
        baseline_path = (
            tmp_path / "perf" / "baselines" / "module-baseline-092.json"
        )
        baseline_path.parent.mkdir(parents=True)
        baseline_path.write_text(json.dumps({
            "module_benchmark": {"git_commit": "a" * 40},
            "baseline_policy": {
                "source_git_commit": "b" * 40,
                "release_gate_eligible": False,
                "release_gate_exclusion_reason": "remeasure first",
            },
        }), encoding="utf-8")
        monkeypatch.setenv("MODULE_BASELINE_VERSION", "092")
        monkeypatch.setenv("EVIDENCE_GATE_REQUIRE_BASELINE_HEAD", "1")
        monkeypatch.setattr(evidence_gate, "REPO_ROOT", tmp_path)
        monkeypatch.setattr(
            evidence_gate, "_get_git_commit_full", lambda: "c" * 40
        )

        _metrics, has_baseline, exit_rc = evidence_gate._resolve_baseline(
            {},
            parse_args(["--output", str(tmp_path / "evidence.json")]),
            blocking=True,
        )

        assert has_baseline is False
        assert exit_rc == 1
        assert "not bound to the current HEAD" in capsys.readouterr().err

    def test_missing_selected_baseline_reports_versioned_guidance(
        self, tmp_path, monkeypatch, capsys,
    ):
        """Release-tag failures must name the selected baseline file safely."""
        output_path = tmp_path / "evidence.json"
        monkeypatch.setenv("MODULE_BASELINE_VERSION", "092")
        monkeypatch.setenv("CI_COMMIT_TAG", "v0.9.2")
        monkeypatch.setattr(evidence_gate, "REPO_ROOT", tmp_path)

        _metrics, has_baseline, exit_rc = evidence_gate._resolve_baseline(
            {},
            parse_args(["--output", str(output_path)]),
            blocking=True,
        )

        assert has_baseline is False
        assert exit_rc == 1
        assert "module-baseline-092.json" in capsys.readouterr().err

    def test_non_blocking_incompatible_baseline_is_not_compared(
        self, tmp_path, monkeypatch, capsys,
    ):
        """Expose incompatible percentage evidence as missing in report-only mode.

        The fixture selects the legacy 0.9.1 baseline explicitly; production
        runs now select the 0.9.2 baseline by default.
        """
        monkeypatch.setenv("MODULE_BASELINE_VERSION", "091")
        baseline_path = (
            tmp_path / "perf" / "baselines" / "module-baseline-091.json"
        )
        baseline_path.parent.mkdir(parents=True)
        baseline_path.write_text(json.dumps({
            "module_benchmark": {
                "platform": "linux-x86_64",
                "load_generator": "ab",
                "nginx_version": "nginx version: nginx/1.24.0",
                "scenarios": [],
            },
        }), encoding="utf-8")
        current = {
            "module_benchmark": {
                "platform": "darwin-arm64",
                "load_generator": "hey",
                "nginx_version": "nginx version: nginx/1.28.2",
                "scenarios": [],
            },
        }

        monkeypatch.setattr(evidence_gate, "REPO_ROOT", tmp_path)
        monkeypatch.setattr(
            evidence_gate, "_validate_baseline_evidence",
            lambda *_args: None,
        )

        output_path = tmp_path / "perf" / "reports" / "evidence-091.json"
        metrics, has_baseline, exit_rc = evidence_gate._resolve_baseline(
            current,
            parse_args(["--output", str(output_path)]),
            blocking=False,
        )

        assert metrics == {}
        assert has_baseline is False
        assert exit_rc == 0
        evidence = json.loads(output_path.read_text(encoding="utf-8"))
        assert evidence["verdict"] == "MISSING_EVIDENCE"
        assert any(
            breach["metric"] == "baseline.percentage_thresholds"
            and "cannot evaluate percentage thresholds" in breach["reason"]
            for breach in evidence["breaches"]
        )
        stderr = capsys.readouterr().err.lower()
        assert "incompatible" in stderr
        assert "percentage thresholds cannot be evaluated" in stderr


class TestNonBlockingIntegrityVisibility:
    """Report-only gates must expose the same integrity failures as blocking."""

    @pytest.mark.parametrize(
        ("blocking", "expected_rc"),
        [(False, 0), (True, 1)],
    )
    def test_current_malformed_fallback_is_missing_evidence(
        self, tmp_path, monkeypatch, capsys, blocking, expected_rc,
    ):
        """A malformed current rate cannot produce a GO verdict."""
        report = _load_canonical_module_baseline()
        _scenario(report, "chunked-medium")["metrics"][
            "fallback_rate"
        ] = float("nan")
        output_path = tmp_path / "evidence-current.json"

        _copy_canonical_raw_artifact(tmp_path)
        monkeypatch.setattr(evidence_gate, "REPO_ROOT", tmp_path)
        monkeypatch.setattr(evidence_gate, "_nginx_bin_available", lambda: True)
        monkeypatch.setattr(
            evidence_gate,
            "_obtain_benchmark_report",
            lambda *_args: (report, None),
        )

        exit_code = main([
            "--mode", "blocking" if blocking else "non-blocking",
            "--output", str(output_path),
        ])

        assert exit_code == expected_rc
        evidence = json.loads(output_path.read_text(encoding="utf-8"))
        assert evidence["verdict"] == "MISSING_EVIDENCE"
        assert any(
            breach["metric"] == "current.fallback_rate_consistency"
            and "chunked-medium" in breach["reason"]
            for breach in evidence["breaches"]
        )
        stderr = capsys.readouterr().err
        assert "MISSING_EVIDENCE" in stderr
        assert "Evidence gate: GO" not in stderr

    @pytest.mark.parametrize(
        ("blocking", "expected_rc"),
        [(False, 0), (True, 1)],
    )
    def test_baseline_malformed_fallback_is_missing_evidence(
        self, tmp_path, monkeypatch, capsys, blocking, expected_rc,
    ):
        """A malformed baseline rate cannot produce a GO verdict.

        The fixture selects the legacy 0.9.1 baseline explicitly; production
        runs now select the 0.9.2 baseline by default.
        """
        monkeypatch.setenv("MODULE_BASELINE_VERSION", "091")
        baseline = _load_canonical_module_baseline()
        _scenario(baseline, "chunked-medium")["metrics"][
            "fallback_rate"
        ] = float("nan")
        baseline_dir = tmp_path / "perf" / "baselines"
        baseline_dir.mkdir(parents=True)
        baseline_path = baseline_dir / "module-baseline-091.json"
        baseline_path.write_text(
            json.dumps(baseline, allow_nan=True), encoding="utf-8",
        )
        _copy_canonical_raw_artifact(tmp_path)
        output_path = tmp_path / "evidence-baseline.json"

        monkeypatch.setattr(evidence_gate, "REPO_ROOT", tmp_path)
        monkeypatch.setattr(evidence_gate, "_nginx_bin_available", lambda: True)
        monkeypatch.setattr(
            evidence_gate,
            "_obtain_benchmark_report",
            lambda *_args: (_load_canonical_module_baseline(), None),
        )

        exit_code = main([
            "--mode", "blocking" if blocking else "non-blocking",
            "--output", str(output_path),
        ])

        assert exit_code == expected_rc
        evidence = json.loads(output_path.read_text(encoding="utf-8"))
        assert evidence["verdict"] == "MISSING_EVIDENCE"
        assert any(
            breach["metric"] == "baseline.fallback_rate_consistency"
            and "chunked-medium" in breach["reason"]
            for breach in evidence["breaches"]
        )
        stderr = capsys.readouterr().err
        assert "MISSING_EVIDENCE" in stderr
        assert "Evidence gate: GO" not in stderr

    def test_matching_environments_no_violations(self):
        """Same platform, load_generator, nginx_version → no violations."""
        current = {"module_benchmark": {
            "platform": "linux-x86_64",
            "load_generator": "ab",
            "nginx_version": "nginx/1.28.2",
        }}
        baseline = {"module_benchmark": {
            "platform": "linux-x86_64",
            "load_generator": "ab",
            "nginx_version": "nginx/1.28.2",
        }}
        assert _check_environment_compatibility(current, baseline) == []

    def test_changed_critical_fixture_size_is_rejected(self):
        """A same-name scenario cannot compare a different fixture payload."""
        current = {"module_benchmark": {
            "platform": "linux-x86_64",
            "load_generator": "ab",
            "nginx_version": "nginx/1.24.0",
            "scenarios": [{
                "name": "streaming-first",
                "metrics": {"input_bytes": 1_048_516},
            }],
        }}
        baseline = {"module_benchmark": {
            "platform": "linux-x86_64",
            "load_generator": "ab",
            "nginx_version": "nginx/1.24.0",
            "scenarios": [{
                "name": "streaming-first",
                "metrics": {"input_bytes": 5_390},
            }],
        }}

        violations = _check_environment_compatibility(current, baseline)

        assert violations == [(
            "scenario.streaming-first.input_bytes",
            "current=1048516 vs baseline=5390",
        )]

    def test_eight_scenario_contract_compares_chunked_medium_input_bytes(self):
        """Current and baseline chunked-medium fixtures must be byte-identical."""
        current = _load_canonical_module_baseline()
        baseline = _load_canonical_module_baseline()
        _scenario(current, "chunked-medium")["metrics"]["input_bytes"] += 1

        violations = _check_environment_compatibility(current, baseline)

        assert violations == [(
            "scenario.chunked-medium.input_bytes",
            "current=2165 vs baseline=2164",
        )]

    def test_mismatched_platform_detected(self):
        """Different platform → violation."""
        current = {"module_benchmark": {
            "platform": "darwin-arm64",
            "load_generator": "ab",
            "nginx_version": "nginx/1.28.2",
        }}
        baseline = {"module_benchmark": {
            "platform": "linux-x86_64",
            "load_generator": "ab",
            "nginx_version": "nginx/1.28.2",
        }}
        violations = _check_environment_compatibility(current, baseline)
        assert any("platform" in v[0] for v in violations)

    def test_mismatched_load_generator_detected(self):
        """Different load_generator → violation."""
        current = {"module_benchmark": {
            "platform": "linux-x86_64",
            "load_generator": "hey",
            "nginx_version": "nginx/1.28.2",
        }}
        baseline = {"module_benchmark": {
            "platform": "linux-x86_64",
            "load_generator": "ab",
            "nginx_version": "nginx/1.28.2",
        }}
        violations = _check_environment_compatibility(current, baseline)
        assert any("load_generator" in v[0] for v in violations)

    def test_mismatched_nginx_version_detected(self):
        """Different nginx_version → violation."""
        current = {"module_benchmark": {
            "platform": "linux-x86_64",
            "load_generator": "ab",
            "nginx_version": "nginx/1.28.3",
        }}
        baseline = {"module_benchmark": {
            "platform": "linux-x86_64",
            "load_generator": "ab",
            "nginx_version": "nginx/1.28.2",
        }}
        violations = _check_environment_compatibility(current, baseline)
        assert any("nginx_version" in v[0] for v in violations)

    def test_both_missing_platform_detected(self):
        """Both sides missing platform → violation (not silently passing)."""
        current = {"module_benchmark": {
            "platform": "",
            "load_generator": "ab",
            "nginx_version": "nginx/1.28.2",
        }}
        baseline = {"module_benchmark": {
            "platform": "",
            "load_generator": "ab",
            "nginx_version": "nginx/1.28.2",
        }}
        violations = _check_environment_compatibility(current, baseline)
        assert any("platform" in v[0] for v in violations)

    def test_both_missing_load_generator_detected(self):
        """Both sides missing load_generator → violation."""
        current = {"module_benchmark": {
            "platform": "linux-x86_64",
            "load_generator": "",
            "nginx_version": "nginx/1.28.2",
        }}
        baseline = {"module_benchmark": {
            "platform": "linux-x86_64",
            "load_generator": "",
            "nginx_version": "nginx/1.28.2",
        }}
        violations = _check_environment_compatibility(current, baseline)
        assert any("load_generator" in v[0] for v in violations)

    def test_validate_requires_platform_non_empty(self):
        """_validate_benchmark_evidence flags missing platform."""
        report = {
            "module_benchmark": {
                "nginx_version": "nginx/1.28.2",
                "platform": "",
                "load_generator": "ab",
                "scenarios": [
                    {
                        "name": "plain-small",
                        "status": "completed",
                        "metrics": {
                            "input_bytes": 100,
                            "baseline_rss_bytes": 1000,
                            "peak_rss_bytes": 1100,
                            "streaming_ratio": 0.0,
                            "fullbuffer_ratio": 1.0,
                        },
                    },
                    {
                        "name": "large-body",
                        "status": "completed",
                        "metrics": {
                            "input_bytes": 200,
                            "baseline_rss_bytes": 2000,
                            "peak_rss_bytes": 2200,
                        },
                    },
                    {
                        "name": "streaming-first",
                        "status": "completed",
                        "metrics": {
                            "streaming_ratio": 0.8,
                            "fullbuffer_ratio": 0.2,
                            "streaming_path_hits": 820,
                            "zero_copy_output_total": 500,
                            "input_bytes": 300,
                            "baseline_rss_bytes": 3000,
                            "peak_rss_bytes": 3300,
                        },
                    },
                ],
            }
        }
        violations = _validate_benchmark_evidence(report, role="current")
        platform_violations = [
            v for v in violations if "platform" in v[0]
        ]
        assert platform_violations

    def test_validate_requires_load_generator_non_empty(self):
        """_validate_benchmark_evidence flags missing load_generator."""
        report = {
            "module_benchmark": {
                "nginx_version": "nginx/1.28.2",
                "platform": "linux-x86_64",
                "load_generator": "",
                "scenarios": [
                    {
                        "name": "plain-small",
                        "status": "completed",
                        "metrics": {
                            "input_bytes": 100,
                            "baseline_rss_bytes": 1000,
                            "peak_rss_bytes": 1100,
                            "streaming_ratio": 0.0,
                            "fullbuffer_ratio": 1.0,
                        },
                    },
                    {
                        "name": "large-body",
                        "status": "completed",
                        "metrics": {
                            "input_bytes": 200,
                            "baseline_rss_bytes": 2000,
                            "peak_rss_bytes": 2200,
                        },
                    },
                    {
                        "name": "streaming-first",
                        "status": "completed",
                        "metrics": {
                            "streaming_ratio": 0.8,
                            "fullbuffer_ratio": 0.2,
                            "streaming_path_hits": 820,
                            "zero_copy_output_total": 500,
                            "input_bytes": 300,
                            "baseline_rss_bytes": 3000,
                            "peak_rss_bytes": 3300,
                        },
                    },
                ],
            }
        }
        violations = _validate_benchmark_evidence(report, role="current")
        load_generator_violations = [
            v for v in violations if "load_generator" in v[0]
        ]
        assert load_generator_violations


# ---------------------------------------------------------------------------
# Compressed streaming decompression evidence completeness (Finding 2)
# ---------------------------------------------------------------------------

class TestCompressedStreamingEvidenceCompleteness:
    """Critical compressed streaming scenarios must exist and be completed."""

    def test_missing_gzip_streaming_first_is_violation(self):
        """gzip-streaming-first absent from report → missing critical scenario."""
        report = {
            "scenarios": [
                {"name": "plain-small", "status": "completed"},
                {"name": "large-body", "status": "completed"},
                {"name": "streaming-first", "status": "completed"},
                {"name": "gzip-large", "status": "completed"},
                {"name": "deflate-streaming-first", "status": "completed"},
            ]
        }
        missing = _check_missing_scenarios(report)
        assert "gzip-streaming-first" in missing

    def test_missing_deflate_streaming_first_is_violation(self):
        """deflate-streaming-first absent from report → missing critical scenario."""
        report = {
            "scenarios": [
                {"name": "plain-small", "status": "completed"},
                {"name": "large-body", "status": "completed"},
                {"name": "streaming-first", "status": "completed"},
                {"name": "gzip-large", "status": "completed"},
                {"name": "gzip-streaming-first", "status": "completed"},
            ]
        }
        missing = _check_missing_scenarios(report)
        assert "deflate-streaming-first" in missing

    def test_missing_gzip_large_is_violation(self):
        """gzip-large absent from report → missing critical scenario."""
        report = {
            "scenarios": [
                {"name": "plain-small", "status": "completed"},
                {"name": "large-body", "status": "completed"},
                {"name": "streaming-first", "status": "completed"},
                {"name": "gzip-streaming-first", "status": "completed"},
                {"name": "deflate-streaming-first", "status": "completed"},
            ]
        }
        missing = _check_missing_scenarios(report)
        assert "gzip-large" in missing

    def test_skipped_gzip_streaming_first_is_violation(self):
        """gzip-streaming-first skipped → blocking mode must reject."""
        report = {
            "scenarios": [
                {"name": "plain-small", "status": "completed"},
                {"name": "large-body", "status": "completed"},
                {"name": "streaming-first", "status": "completed"},
                {"name": "gzip-large", "status": "completed"},
                {
                    "name": "gzip-streaming-first",
                    "status": "skipped",
                    "reason": "fixture_not_found",
                },
                {"name": "deflate-streaming-first", "status": "completed"},
            ]
        }
        skipped = _check_skipped_scenarios(report)
        assert any(name == "gzip-streaming-first" for name, _ in skipped)

    def test_skipped_deflate_streaming_first_is_violation(self):
        """deflate-streaming-first skipped → blocking mode must reject."""
        report = {
            "scenarios": [
                {"name": "plain-small", "status": "completed"},
                {"name": "large-body", "status": "completed"},
                {"name": "streaming-first", "status": "completed"},
                {"name": "gzip-large", "status": "completed"},
                {"name": "gzip-streaming-first", "status": "completed"},
                {"name": "deflate-streaming-first", "status": "skipped", "reason": "timeout"},
            ]
        }
        skipped = _check_skipped_scenarios(report)
        assert any(name == "deflate-streaming-first" for name, _ in skipped)

    def test_skipped_gzip_large_is_violation(self):
        """gzip-large skipped → blocking mode must reject."""
        report = {
            "scenarios": [
                {"name": "plain-small", "status": "completed"},
                {"name": "large-body", "status": "completed"},
                {"name": "streaming-first", "status": "completed"},
                {"name": "gzip-large", "status": "skipped", "reason": "fixture_not_found"},
                {"name": "gzip-streaming-first", "status": "completed"},
                {"name": "deflate-streaming-first", "status": "completed"},
            ]
        }
        skipped = _check_skipped_scenarios(report)
        assert any(name == "gzip-large" for name, _ in skipped)

    def test_incomplete_gzip_streaming_first_is_violation(self):
        """gzip-streaming-first with non-completed status → incomplete."""
        report = {
            "scenarios": [
                {"name": "plain-small", "status": "completed"},
                {"name": "large-body", "status": "completed"},
                {"name": "streaming-first", "status": "completed"},
                {"name": "gzip-large", "status": "completed"},
                {"name": "gzip-streaming-first", "status": "error"},
                {"name": "deflate-streaming-first", "status": "completed"},
            ]
        }
        incomplete = _check_scenario_completion(report)
        assert any(name == "gzip-streaming-first" for name, _ in incomplete)

    def test_incomplete_deflate_streaming_first_is_violation(self):
        """deflate-streaming-first with non-completed status → incomplete."""
        report = {
            "scenarios": [
                {"name": "plain-small", "status": "completed"},
                {"name": "large-body", "status": "completed"},
                {"name": "streaming-first", "status": "completed"},
                {"name": "gzip-large", "status": "completed"},
                {"name": "gzip-streaming-first", "status": "completed"},
                {"name": "deflate-streaming-first", "status": "error"},
            ]
        }
        incomplete = _check_scenario_completion(report)
        assert any(name == "deflate-streaming-first" for name, _ in incomplete)

    def test_all_critical_scenarios_completed_passes(self):
        """All eight critical scenarios completed → no missing/incomplete."""
        report = {
            "scenarios": [
                {"name": "plain-small", "status": "completed"},
                {"name": "chunked-medium", "status": "completed"},
                {"name": "large-body", "status": "completed"},
                {"name": "streaming-first", "status": "completed"},
                {"name": "gzip-large", "status": "completed"},
                {"name": "gzip-streaming-first", "status": "completed"},
                {"name": "deflate-streaming-first", "status": "completed"},
                {"name": "brotli-streaming-first", "status": "completed"},
            ]
        }
        assert _check_missing_scenarios(report) == []
        assert _check_scenario_completion(report) == []
        assert _check_skipped_scenarios(report) == []


# ---------------------------------------------------------------------------
# Compressed streaming path truthfulness (Finding 2)
# ---------------------------------------------------------------------------

class TestCompressedStreamingPathTruthfulness:
    """Compressed streaming scenarios must genuinely hit their production paths."""

    def test_gzip_streaming_first_zero_decompression_is_violation(self):
        """gzip-streaming-first with decompression_streaming_total == 0 → rejected."""
        report = {
            "module_benchmark": {
                "scenarios": [{
                    "name": "gzip-streaming-first",
                    "status": "completed",
                    "metrics": {
                        "decompression_streaming_total": 0,
                        "streaming_path_hits": 500,
                        "streaming_ratio": 1.0,
                    },
                }]
            }
        }
        violations = _check_path_coverage(report)
        assert any(
            v[0] == "gzip-streaming-first" and "decompression_streaming_total" in v[1]
            for v in violations
        )

    def test_gzip_streaming_first_zero_streaming_hits_is_violation(self):
        """gzip-streaming-first with streaming_path_hits == 0 → rejected."""
        report = {
            "module_benchmark": {
                "scenarios": [{
                    "name": "gzip-streaming-first",
                    "status": "completed",
                    "metrics": {
                        "decompression_streaming_total": 500,
                        "streaming_path_hits": 0,
                        "streaming_ratio": 0.0,
                    },
                }]
            }
        }
        violations = _check_path_coverage(report)
        assert any(
            v[0] == "gzip-streaming-first" and "streaming_path_hits" in v[1]
            for v in violations
        )

    def test_gzip_streaming_first_zero_streaming_ratio_is_violation(self):
        """gzip-streaming-first with streaming_ratio == 0 → rejected."""
        report = {
            "module_benchmark": {
                "scenarios": [{
                    "name": "gzip-streaming-first",
                    "status": "completed",
                    "metrics": {
                        "decompression_streaming_total": 500,
                        "streaming_path_hits": 500,
                        "streaming_ratio": 0.0,
                    },
                }]
            }
        }
        violations = _check_path_coverage(report)
        assert any(
            v[0] == "gzip-streaming-first" and "streaming_ratio" in v[1]
            for v in violations
        )

    def test_gzip_streaming_first_fullbuffer_ratio_1_is_violation(self):
        """gzip-streaming-first: fullbuffer_ratio == 1 is a violation (all fell back)."""
        report = {
            "module_benchmark": {
                "scenarios": [{
                    "name": "gzip-streaming-first",
                    "status": "completed",
                    "scenario_config": "explicit-streaming",
                    "compression": "gzip",
                    "transfer_encoding": "chunked",
                    "metrics": {
                        "decompression_streaming_total": 500,
                        "streaming_path_hits": 500,
                        "streaming_ratio": 0.8,
                        "fullbuffer_ratio": 1.0,
                    },
                }]
            }
        }
        violations = _check_path_coverage(report)
        assert any(
            v[0] == "gzip-streaming-first" and "fullbuffer_ratio" in v[1]
            for v in violations
        )

    def test_deflate_streaming_first_zero_decompression_is_violation(self):
        """deflate-streaming-first with decompression_streaming_total == 0 → rejected."""
        report = {
            "module_benchmark": {
                "scenarios": [{
                    "name": "deflate-streaming-first",
                    "status": "completed",
                    "metrics": {
                        "decompression_streaming_total": 0,
                        "streaming_path_hits": 500,
                        "streaming_ratio": 1.0,
                    },
                }]
            }
        }
        violations = _check_path_coverage(report)
        assert any(
            v[0] == "deflate-streaming-first" and "decompression_streaming_total" in v[1]
            for v in violations
        )

    def test_deflate_streaming_first_zero_streaming_hits_is_violation(self):
        """deflate-streaming-first with streaming_path_hits == 0 → rejected."""
        report = {
            "module_benchmark": {
                "scenarios": [{
                    "name": "deflate-streaming-first",
                    "status": "completed",
                    "metrics": {
                        "decompression_streaming_total": 500,
                        "streaming_path_hits": 0,
                        "streaming_ratio": 0.0,
                    },
                }]
            }
        }
        violations = _check_path_coverage(report)
        assert any(
            v[0] == "deflate-streaming-first" and "streaming_path_hits" in v[1]
            for v in violations
        )

    def test_deflate_streaming_first_zero_streaming_ratio_is_violation(self):
        """deflate-streaming-first with streaming_ratio == 0 → rejected."""
        report = {
            "module_benchmark": {
                "scenarios": [{
                    "name": "deflate-streaming-first",
                    "status": "completed",
                    "metrics": {
                        "decompression_streaming_total": 500,
                        "streaming_path_hits": 500,
                        "streaming_ratio": 0.0,
                    },
                }]
            }
        }
        violations = _check_path_coverage(report)
        assert any(
            v[0] == "deflate-streaming-first" and "streaming_ratio" in v[1]
            for v in violations
        )

    @pytest.mark.parametrize(
        "scenario_name",
        [
            "gzip-streaming-first",
            "deflate-streaming-first",
            "brotli-streaming-first",
        ],
    )
    def test_compressed_streaming_zero_output_is_violation(self, scenario_name):
        """Codec path hits without delivered output are not credible evidence."""
        report = {
            "module_benchmark": {
                "scenarios": [{
                    "name": scenario_name,
                    "status": "completed",
                    "metrics": {
                        "decompression_streaming_total": 100,
                        "streaming_path_hits": 100,
                        "streaming_requests_total": 100,
                        "precommit_failopen_total": 0,
                        "streaming_ratio": 1.0,
                        "fullbuffer_ratio": 0.0,
                        "zero_copy_output_total": 0,
                        "copied_output_total": 0,
                    },
                }]
            }
        }

        violations = _check_path_coverage(report)

        assert any(
            v[0] == scenario_name and v[1] == "output_total"
            for v in violations
        )

    @pytest.mark.parametrize(
        "scenario_name",
        [
            "gzip-streaming-first",
            "deflate-streaming-first",
            "brotli-streaming-first",
        ],
    )
    def test_compressed_streaming_all_failopen_is_violation(self, scenario_name):
        """A codec scenario with 100 percent precommit fail-open is invalid."""
        report = {
            "module_benchmark": {
                "scenarios": [{
                    "name": scenario_name,
                    "status": "completed",
                    "metrics": {
                        "decompression_streaming_total": 100,
                        "streaming_path_hits": 100,
                        "streaming_requests_total": 100,
                        "precommit_failopen_total": 100,
                        "streaming_ratio": 1.0,
                        "fullbuffer_ratio": 0.0,
                        "zero_copy_output_total": 1,
                        "copied_output_total": 0,
                    },
                }]
            }
        }

        violations = _check_path_coverage(report)

        assert any(
            v[0] == scenario_name and v[1] == "fallback_rate"
            for v in violations
        )

    def test_all_compressed_streaming_paths_genuinely_hit_passes(self):
        """Valid report with genuine path hits for all compressed scenarios passes."""
        report = {
            "module_benchmark": {
                "scenarios": [
                    {
                        "name": "streaming-first",
                        "status": "completed",
                        "scenario_config": "explicit-streaming",
                        "compression": "none",
                        "transfer_encoding": "chunked",
                        "metrics": {
                            "streaming_ratio": 1.0,
                            "fullbuffer_ratio": 0.0,
                            "streaming_path_hits": 1000,
                            "streaming_requests_total": 1000,
                            "precommit_failopen_total": 0,
                            "zero_copy_output_total": 5000,
                            "copied_output_total": 0,
                        },
                    },
                    {
                        "name": "gzip-large",
                        "status": "completed",
                        "scenario_config": "explicit-defaults",
                        "compression": "gzip",
                        "transfer_encoding": "identity",
                        "metrics": {
                            "decompression_fullbuffer_total": 1030,
                            "fullbuffer_path_hits": 1030,
                        },
                    },
                    {
                        "name": "gzip-streaming-first",
                        "status": "completed",
                        "scenario_config": "explicit-streaming",
                        "compression": "gzip",
                        "transfer_encoding": "chunked",
                        "metrics": {
                            "decompression_streaming_total": 800,
                            "streaming_path_hits": 1000,
                            "streaming_ratio": 1.0,
                            "fullbuffer_ratio": 0.0,
                            "streaming_requests_total": 1000,
                            "precommit_failopen_total": 0,
                            "zero_copy_output_total": 5000,
                            "copied_output_total": 0,
                        },
                    },
                    {
                        "name": "deflate-streaming-first",
                        "status": "completed",
                        "scenario_config": "explicit-streaming",
                        "compression": "deflate",
                        "transfer_encoding": "chunked",
                        "metrics": {
                            "decompression_streaming_total": 800,
                            "streaming_path_hits": 1000,
                            "streaming_ratio": 1.0,
                            "fullbuffer_ratio": 0.0,
                            "streaming_requests_total": 1000,
                            "precommit_failopen_total": 0,
                            "zero_copy_output_total": 5000,
                            "copied_output_total": 0,
                        },
                    },
                ]
            }
        }
        violations = _check_path_coverage(report)
        assert violations == []

    def test_gzip_streaming_first_wrong_profile_is_violation(self):
        """gzip-streaming-first with wrong profile metadata → rejected."""
        report = {
            "module_benchmark": {
                "scenarios": [{
                    "name": "gzip-streaming-first",
                    "status": "completed",
                    "scenario_config": "explicit-defaults",
                    "compression": "gzip",
                    "transfer_encoding": "chunked",
                    "metrics": {
                        "decompression_streaming_total": 800,
                        "streaming_path_hits": 1000,
                        "streaming_ratio": 1.0,
                        "fullbuffer_ratio": 0.0,
                    },
                }]
            }
        }
        violations = _check_path_coverage(report)
        assert any(
            v[0] == "gzip-streaming-first" and v[1] == "scenario_config"
            for v in violations
        )

    def test_gzip_streaming_first_wrong_compression_is_violation(self):
        """gzip-streaming-first with wrong compression metadata → rejected."""
        report = {
            "module_benchmark": {
                "scenarios": [{
                    "name": "gzip-streaming-first",
                    "status": "completed",
                    "scenario_config": "explicit-streaming",
                    "compression": "deflate",
                    "transfer_encoding": "chunked",
                    "metrics": {
                        "decompression_streaming_total": 800,
                        "streaming_path_hits": 1000,
                        "streaming_ratio": 1.0,
                        "fullbuffer_ratio": 0.0,
                    },
                }]
            }
        }
        violations = _check_path_coverage(report)
        assert any(
            v[0] == "gzip-streaming-first" and v[1] == "compression"
            for v in violations
        )

    def test_deflate_streaming_first_wrong_transfer_encoding_is_violation(self):
        """deflate-streaming-first with wrong transfer_encoding → rejected."""
        report = {
            "module_benchmark": {
                "scenarios": [{
                    "name": "deflate-streaming-first",
                    "status": "completed",
                    "scenario_config": "explicit-streaming",
                    "compression": "deflate",
                    "transfer_encoding": "identity",
                    "metrics": {
                        "decompression_streaming_total": 800,
                        "streaming_path_hits": 1000,
                        "streaming_ratio": 1.0,
                        "fullbuffer_ratio": 0.0,
                    },
                }]
            }
        }
        violations = _check_path_coverage(report)
        assert any(
            v[0] == "deflate-streaming-first" and v[1] == "transfer_encoding"
            for v in violations
        )

    def test_brotli_streaming_first_zero_decompression_is_violation(self):
        """Brotli evidence must prove the streaming decoder ran."""
        report = {
            "module_benchmark": {
                "scenarios": [{
                    "name": "brotli-streaming-first",
                    "status": "completed",
                    "scenario_config": "explicit-streaming",
                    "compression": "brotli",
                    "transfer_encoding": "chunked",
                    "metrics": {
                        "decompression_streaming_total": 0,
                        "streaming_path_hits": 100,
                        "streaming_ratio": 1.0,
                    },
                }]
            }
        }
        violations = _check_path_coverage(report)
        assert any(
            v[0] == "brotli-streaming-first"
            and v[1] == "decompression_streaming_total"
            for v in violations
        )

    def test_brotli_streaming_first_invalid_metadata_is_violation(self):
        """Brotli evidence cannot claim a different codec configuration."""
        report = {
            "module_benchmark": {
                "scenarios": [{
                    "name": "brotli-streaming-first",
                    "status": "completed",
                    "scenario_config": "explicit-streaming",
                    "compression": "gzip",
                    "transfer_encoding": "chunked",
                    "metrics": {
                        "decompression_streaming_total": 100,
                        "streaming_path_hits": 100,
                        "streaming_ratio": 1.0,
                    },
                }]
            }
        }
        violations = _check_path_coverage(report)
        assert any(
            v[0] == "brotli-streaming-first" and v[1] == "compression"
            for v in violations
        )

    def test_validate_benchmark_evidence_with_full_report_passes(self):
        """A complete report with all critical scenarios and genuine paths passes."""
        report = {
            "module_benchmark": {
                "nginx_version": "nginx version: nginx/1.24.0",
                "platform": "linux-x86_64",
                "load_generator": "hey",
                "scenarios": [
                    {
                        "name": "plain-small",
                        "status": "completed",
                        "scenario_config": "explicit-defaults",
                        "compression": "none",
                        "transfer_encoding": "identity",
                        "metrics": {
                            "input_bytes": 5390,
                            "baseline_rss_bytes": 10_000_000,
                            "peak_rss_bytes": 11_000_000,
                            "fallback_rate": 0.0,
                            "precommit_failopen_total": 0,
                            "streaming_requests_total": 0,
                            "fullbuffer_path_hits": 1000,
                            "fullbuffer_ratio": 1.0,
                        },
                    },
                    {
                        "name": "large-body",
                        "status": "completed",
                        "scenario_config": "explicit-defaults",
                        "compression": "none",
                        "transfer_encoding": "identity",
                        "metrics": {
                            "input_bytes": 1_048_516,
                            "baseline_rss_bytes": 20_000_000,
                            "peak_rss_bytes": 25_000_000,
                            "fallback_rate": 0.0,
                            "precommit_failopen_total": 0,
                            "streaming_requests_total": 0,
                            "fullbuffer_path_hits": 1000,
                        },
                    },
                    {
                        "name": "chunked-medium",
                        "status": "completed",
                        "scenario_config": "explicit-defaults",
                        "compression": "none",
                        "transfer_encoding": "chunked",
                        "metrics": {
                            "input_bytes": 10_000,
                            "baseline_rss_bytes": 10_000_000,
                            "peak_rss_bytes": 11_500_000,
                            "fallback_rate": 0.0,
                            "precommit_failopen_total": 0,
                            "streaming_requests_total": 0,
                            "fullbuffer_path_hits": 1000,
                        },
                    },
                    {
                        "name": "streaming-first",
                        "status": "completed",
                        "scenario_config": "explicit-streaming",
                        "compression": "none",
                        "transfer_encoding": "chunked",
                        "metrics": {
                            "streaming_ratio": 1.0,
                            "fullbuffer_ratio": 0.0,
                            "streaming_path_hits": 1000,
                            "streaming_requests_total": 1000,
                            "precommit_failopen_total": 0,
                            "fallback_rate": 0.0,
                            "zero_copy_output_total": 5000,
                            "copied_output_total": 0,
                            "input_bytes": 1_048_516,
                            "baseline_rss_bytes": 22_000_000,
                            "peak_rss_bytes": 28_000_000,
                        },
                    },
                    {
                        "name": "gzip-large",
                        "status": "completed",
                        "scenario_config": "explicit-defaults",
                        "compression": "gzip",
                        "transfer_encoding": "identity",
                        "metrics": {
                            "decompression_fullbuffer_total": 1030,
                            "fullbuffer_path_hits": 1030,
                            "fallback_rate": 0.0,
                            "precommit_failopen_total": 0,
                            "streaming_requests_total": 0,
                            "input_bytes": 30_000,
                            "baseline_rss_bytes": 10_000_000,
                            "peak_rss_bytes": 12_000_000,
                        },
                    },
                    {
                        "name": "gzip-streaming-first",
                        "status": "completed",
                        "scenario_config": "explicit-streaming",
                        "compression": "gzip",
                        "transfer_encoding": "chunked",
                        "metrics": {
                            "decompression_streaming_total": 800,
                            "streaming_path_hits": 1000,
                            "streaming_ratio": 1.0,
                            "fullbuffer_ratio": 0.0,
                            "streaming_requests_total": 1000,
                            "precommit_failopen_total": 0,
                            "fallback_rate": 0.0,
                            "zero_copy_output_total": 5000,
                            "copied_output_total": 0,
                            "input_bytes": 1_048_516,
                            "baseline_rss_bytes": 22_000_000,
                            "peak_rss_bytes": 29_000_000,
                        },
                    },
                    {
                        "name": "deflate-streaming-first",
                        "status": "completed",
                        "scenario_config": "explicit-streaming",
                        "compression": "deflate",
                        "transfer_encoding": "chunked",
                        "metrics": {
                            "decompression_streaming_total": 800,
                            "streaming_path_hits": 1000,
                            "streaming_ratio": 1.0,
                            "fullbuffer_ratio": 0.0,
                            "streaming_requests_total": 1000,
                            "precommit_failopen_total": 0,
                            "fallback_rate": 0.0,
                            "zero_copy_output_total": 5000,
                            "copied_output_total": 0,
                            "input_bytes": 1_048_516,
                            "baseline_rss_bytes": 22_000_000,
                            "peak_rss_bytes": 29_000_000,
                        },
                    },
                    {
                        "name": "brotli-streaming-first",
                        "status": "completed",
                        "scenario_config": "explicit-streaming",
                        "compression": "brotli",
                        "transfer_encoding": "chunked",
                        "metrics": {
                            "decompression_streaming_total": 800,
                            "streaming_path_hits": 1000,
                            "streaming_ratio": 1.0,
                            "fullbuffer_ratio": 0.0,
                            "streaming_requests_total": 1000,
                            "precommit_failopen_total": 0,
                            "fallback_rate": 0.0,
                            "zero_copy_output_total": 5000,
                            "copied_output_total": 0,
                            "input_bytes": 1_048_516,
                            "baseline_rss_bytes": 22_000_000,
                            "peak_rss_bytes": 29_000_000,
                        },
                    },
                ],
            }
        }
        violations = _validate_benchmark_evidence(report, role="current")
        assert violations == []


# ---------------------------------------------------------------------------
# Raw artifact binding tests (canonical baseline hardening)
# ---------------------------------------------------------------------------

_FULL_SHA = "0123456789abcdef0123456789abcdef01234567"
_RUN_URL = (
    "https://github.com/cnkang/nginx-markdown-for-agents/"
    "actions/runs/123/attempts/1"
)


def _full_valid_raw_report() -> dict:
    """A complete 8-scenario raw report that passes integrity validation."""
    return {
        "module_benchmark": {
            "timestamp": "2026-07-28T00:00:00Z",
            "git_commit": _FULL_SHA,
            "platform": "linux-x86_64",
            "load_generator": "ab",
            "nginx_version": "nginx version: nginx/1.24.0",
            "scenarios": [
                {
                    "name": "plain-small",
                    "status": "completed",
                    "scenario_config": "explicit-defaults",
                    "compression": "none",
                    "transfer_encoding": "identity",
                    "metrics": {
                        "input_bytes": 100,
                        "baseline_rss_bytes": 1000,
                        "peak_rss_bytes": 1100,
                        "fullbuffer_path_hits": 1,
                        "fullbuffer_ratio": 1.0,
                    },
                },
                {
                    "name": "chunked-medium",
                    "status": "completed",
                    "scenario_config": "explicit-defaults",
                    "compression": "none",
                    "transfer_encoding": "chunked",
                    "metrics": {
                        "input_bytes": 200,
                        "baseline_rss_bytes": 1200,
                        "peak_rss_bytes": 1400,
                        "fullbuffer_path_hits": 1,
                    },
                },
                {
                    "name": "large-body",
                    "status": "completed",
                    "scenario_config": "explicit-defaults",
                    "compression": "none",
                    "transfer_encoding": "identity",
                    "metrics": {
                        "input_bytes": 300,
                        "baseline_rss_bytes": 2000,
                        "peak_rss_bytes": 2200,
                        "fullbuffer_path_hits": 1,
                    },
                },
                {
                    "name": "gzip-large",
                    "status": "completed",
                    "scenario_config": "explicit-defaults",
                    "compression": "gzip",
                    "transfer_encoding": "identity",
                    "metrics": {
                        "input_bytes": 400,
                        "baseline_rss_bytes": 2500,
                        "peak_rss_bytes": 2800,
                        "fullbuffer_path_hits": 1,
                        "decompression_fullbuffer_total": 1,
                    },
                },
                {
                    "name": "streaming-first",
                    "status": "completed",
                    "scenario_config": "explicit-streaming",
                    "compression": "none",
                    "transfer_encoding": "chunked",
                    "metrics": {
                        "input_bytes": 300,
                        "baseline_rss_bytes": 3000,
                        "peak_rss_bytes": 3300,
                        "streaming_ratio": 0.8,
                        "fullbuffer_ratio": 0.2,
                        "streaming_path_hits": 820,
                        "streaming_requests_total": 1000,
                        "precommit_failopen_total": 0,
                        "zero_copy_output_total": 500,
                        "copied_output_total": 0,
                    },
                },
                {
                    "name": "gzip-streaming-first",
                    "status": "completed",
                    "scenario_config": "explicit-streaming",
                    "compression": "gzip",
                    "transfer_encoding": "chunked",
                    "metrics": {
                        "input_bytes": 300,
                        "baseline_rss_bytes": 3100,
                        "peak_rss_bytes": 3400,
                        "decompression_streaming_total": 800,
                        "streaming_ratio": 0.9,
                        "fullbuffer_ratio": 0.1,
                        "streaming_path_hits": 900,
                        "streaming_requests_total": 1000,
                        "precommit_failopen_total": 0,
                        "zero_copy_output_total": 500,
                        "copied_output_total": 0,
                    },
                },
                {
                    "name": "deflate-streaming-first",
                    "status": "completed",
                    "scenario_config": "explicit-streaming",
                    "compression": "deflate",
                    "transfer_encoding": "chunked",
                    "metrics": {
                        "input_bytes": 300,
                        "baseline_rss_bytes": 3200,
                        "peak_rss_bytes": 3500,
                        "decompression_streaming_total": 800,
                        "streaming_ratio": 0.9,
                        "fullbuffer_ratio": 0.1,
                        "streaming_path_hits": 900,
                        "streaming_requests_total": 1000,
                        "precommit_failopen_total": 0,
                        "zero_copy_output_total": 500,
                        "copied_output_total": 0,
                    },
                },
                {
                    "name": "brotli-streaming-first",
                    "status": "completed",
                    "scenario_config": "explicit-streaming",
                    "compression": "brotli",
                    "transfer_encoding": "chunked",
                    "metrics": {
                        "input_bytes": 300,
                        "baseline_rss_bytes": 3300,
                        "peak_rss_bytes": 3600,
                        "decompression_streaming_total": 800,
                        "streaming_ratio": 1.0,
                        "fullbuffer_ratio": 0.0,
                        "streaming_path_hits": 1000,
                        "streaming_requests_total": 1000,
                        "precommit_failopen_total": 0,
                        "zero_copy_output_total": 500,
                        "copied_output_total": 0,
                    },
                },
            ],
        },
        "decompression_coverage": {},
    }


def _write_raw_in_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, report: dict,
) -> tuple[Path, str]:
    """Write a raw report in a fake repo root and return (repo_root, digest)."""
    repo = tmp_path / "repo"
    (repo / "perf" / "baselines").mkdir(parents=True)
    raw_path = repo / "perf" / "baselines" / "raw.json"
    raw_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    monkeypatch.setattr(evidence_gate, "REPO_ROOT", repo.resolve())
    digest = hashlib.sha256(raw_path.read_bytes()).hexdigest()
    return repo, digest


def test_raw_binding_passes_for_verbatim_with_matching_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """verbatim_run with correct source_artifact_sha256 and identical data passes."""
    raw = _full_valid_raw_report()
    _repo, digest = _write_raw_in_repo(tmp_path, monkeypatch, raw)
    finalized = dict(raw)
    finalized["baseline_policy"] = {
        "type": "verbatim_run",
        "source_git_commit": _FULL_SHA,
        "source_run": _RUN_URL,
        "source_artifact": "perf/baselines/raw.json",
        "source_artifact_sha256": digest,
        "measurement_timestamp": raw["module_benchmark"]["timestamp"],
        "normalization": "none",
    }
    assert _raw_artifact_binding_violations(finalized, role="baseline") == []


def test_raw_binding_rejects_missing_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A canonical baseline without source_artifact_sha256 is rejected."""
    raw = _full_valid_raw_report()
    _repo, _ = _write_raw_in_repo(tmp_path, monkeypatch, raw)
    finalized = dict(raw)
    finalized["baseline_policy"] = {
        "type": "verbatim_run",
        "source_git_commit": _FULL_SHA,
        "source_run": _RUN_URL,
        "source_artifact": "perf/baselines/raw.json",
        "measurement_timestamp": raw["module_benchmark"]["timestamp"],
        "normalization": "none",
    }
    violations = _raw_artifact_binding_violations(finalized, role="baseline")
    assert any("source_artifact_sha256" in r for _c, r in violations)


def test_raw_binding_rejects_wrong_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A digest that doesn't match the actual raw file is rejected."""
    raw = _full_valid_raw_report()
    _repo, _ = _write_raw_in_repo(tmp_path, monkeypatch, raw)
    finalized = dict(raw)
    finalized["baseline_policy"] = {
        "type": "verbatim_run",
        "source_git_commit": _FULL_SHA,
        "source_run": _RUN_URL,
        "source_artifact": "perf/baselines/raw.json",
        "source_artifact_sha256": "f" * 64,
        "measurement_timestamp": raw["module_benchmark"]["timestamp"],
        "normalization": "none",
    }
    violations = _raw_artifact_binding_violations(finalized, role="baseline")
    assert any("mismatch" in r for _c, r in violations)


def test_raw_binding_rejects_missing_raw_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A source_artifact that doesn't exist on disk is rejected."""
    raw = _full_valid_raw_report()
    _repo, _ = _write_raw_in_repo(tmp_path, monkeypatch, raw)
    finalized = dict(raw)
    finalized["baseline_policy"] = {
        "type": "verbatim_run",
        "source_git_commit": _FULL_SHA,
        "source_run": _RUN_URL,
        "source_artifact": "perf/baselines/nonexistent.json",
        "source_artifact_sha256": "a" * 64,
        "measurement_timestamp": raw["module_benchmark"]["timestamp"],
        "normalization": "none",
    }
    violations = _raw_artifact_binding_violations(finalized, role="baseline")
    assert any("does not exist" in r for _c, r in violations)


def test_raw_binding_rejects_verbatim_data_modification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """verbatim_run must not modify any measured data."""
    raw = _full_valid_raw_report()
    _repo, digest = _write_raw_in_repo(tmp_path, monkeypatch, raw)
    finalized = dict(raw)
    # Modify a measured metric.
    finalized["module_benchmark"]["scenarios"][0]["metrics"]["input_bytes"] = 999
    finalized["baseline_policy"] = {
        "type": "verbatim_run",
        "source_git_commit": _FULL_SHA,
        "source_run": _RUN_URL,
        "source_artifact": "perf/baselines/raw.json",
        "source_artifact_sha256": digest,
        "measurement_timestamp": raw["module_benchmark"]["timestamp"],
        "normalization": "none",
    }
    violations = _raw_artifact_binding_violations(finalized, role="baseline")
    assert any("module_benchmark" in r for _c, r in violations)


def test_raw_binding_verbatim_rejects_new_top_level_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """verbatim_run permits only the policy block to be added."""
    raw = _full_valid_raw_report()
    _repo, digest = _write_raw_in_repo(tmp_path, monkeypatch, raw)
    finalized = copy.deepcopy(raw)
    finalized["new_evidence"] = {"unexpected": True}
    finalized["baseline_policy"] = {
        "type": "verbatim_run",
        "source_git_commit": _FULL_SHA,
        "source_run": _RUN_URL,
        "source_artifact": "perf/baselines/raw.json",
        "source_artifact_sha256": digest,
        "measurement_timestamp": raw["module_benchmark"]["timestamp"],
        "normalization": "none",
    }
    violations = _raw_artifact_binding_violations(finalized, role="baseline")
    assert any("new_evidence" in reason for _check, reason in violations)


def test_conservative_binding_distinguishes_missing_from_null() -> None:
    """Missing raw fields must not compare equal to explicit JSON null."""
    raw = _full_valid_raw_report()
    raw["module_benchmark"]["optional_metadata"] = None
    raw["module_benchmark"]["scenarios"][0]["optional_note"] = None
    finalized = copy.deepcopy(raw)
    del finalized["module_benchmark"]["optional_metadata"]
    del finalized["module_benchmark"]["scenarios"][0]["optional_note"]

    violations = _conservative_normalized_truth_violations(
        finalized, raw, "baseline"
    )

    assert any("module_benchmark.optional_metadata" in reason for _check, reason in violations)
    assert any("optional_note" in reason for _check, reason in violations)


@pytest.mark.parametrize(
    ("field", "raw_value", "finalized_value"),
    [
        ("rps", 100.0, 101.0),
        ("latency_p50_ms", 10.0, 9.0),
        ("latency_p95_ms", 10.0, 9.0),
        ("latency_p99_ms", 10.0, 9.0),
        ("ttfb_p50_ms", 10.0, 9.0),
        ("ttfb_p95_ms", 10.0, 9.0),
        ("ttfb_ms", 10.0, 9.0),
        ("ttlb_ms", 10.0, 9.0),
        ("ttlb_p50_ms", 10.0, 9.0),
    ],
)
def test_conservative_normalized_rejects_reverse_adjustment(
    field: str, raw_value: float, finalized_value: float,
) -> None:
    """Every adjustable metric must move only in its conservative direction."""
    raw = _full_valid_raw_report()
    finalized = copy.deepcopy(raw)
    raw_metrics = raw["module_benchmark"]["scenarios"][0]["metrics"]
    finalized_metrics = finalized["module_benchmark"]["scenarios"][0]["metrics"]
    raw_metrics[field] = raw_value
    finalized_metrics[field] = finalized_value

    violations = _conservative_normalized_truth_violations(finalized, raw, "baseline")

    assert any(field in reason for _check, reason in violations)


@pytest.mark.parametrize("invalid", [True, "1", float("nan"), float("inf")])
def test_conservative_normalized_rejects_non_numeric_metric(invalid: object) -> None:
    """Boolean, string, and non-finite metric values are not evidence."""
    raw = _full_valid_raw_report()
    finalized = copy.deepcopy(raw)
    raw["module_benchmark"]["scenarios"][0]["metrics"]["rps"] = 100.0
    finalized["module_benchmark"]["scenarios"][0]["metrics"]["rps"] = invalid

    violations = _conservative_normalized_truth_violations(finalized, raw, "baseline")

    assert any("finite number" in reason for _check, reason in violations)


def test_conservative_normalized_rejects_metric_key_changes() -> None:
    """Removing or adding any raw metric is a binding violation."""
    raw = _full_valid_raw_report()
    finalized = copy.deepcopy(raw)
    finalized_metrics = finalized["module_benchmark"]["scenarios"][0]["metrics"]
    finalized_metrics.pop("input_bytes")
    finalized_metrics["unapproved_metric"] = 1

    violations = _conservative_normalized_truth_violations(finalized, raw, "baseline")

    assert any("metric keys" in reason for _check, reason in violations)


def test_raw_binding_conservative_adjustments_match_exact_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The adjustment policy must describe every actual metric delta."""
    raw = _full_valid_raw_report()
    raw_metrics = raw["module_benchmark"]["scenarios"][0]["metrics"]
    raw_metrics.update({"rps": 100.0, "latency_p50_ms": 10.0})
    _repo, digest = _write_raw_in_repo(tmp_path, monkeypatch, raw)
    finalized = copy.deepcopy(raw)
    finalized_metrics = finalized["module_benchmark"]["scenarios"][0]["metrics"]
    finalized_metrics.update({"rps": 90.0, "latency_p50_ms": 11.0})
    finalized["baseline_policy"] = {
        "type": "conservative_normalized",
        "source_git_commit": _FULL_SHA,
        "source_run": _RUN_URL,
        "source_artifact": "perf/baselines/raw.json",
        "source_artifact_sha256": digest,
        "measurement_timestamp": raw["module_benchmark"]["timestamp"],
        "normalization": "conservative",
        "adjustment_reason": "approved rounding",
        "adjustment_date": "2026-07-28",
        "adjustments": {
            "rps": {"plain-small": -10.0},
            "latency_ttfb": {
                "plain-small": {"latency_p50_ms": 1.0},
            },
        },
    }
    assert _raw_artifact_binding_violations(finalized, role="baseline") == []

    finalized["baseline_policy"]["adjustments"]["rps"]["plain-small"] = -9.0
    violations = _raw_artifact_binding_violations(finalized, role="baseline")
    assert any("exactly match" in reason for _check, reason in violations)


@pytest.mark.parametrize(
    ("declared", "actual"),
    [
        (-0.2, -0.19999999999999998),
        (1, 1.0),
    ],
)
def test_strict_json_equal_accepts_numeric_ledger_rounding(
    declared: object, actual: object
) -> None:
    """Adjustment ledgers compare numeric values, not type noise."""
    assert _strict_json_equal(
        {"rps": {"plain-small": declared}},
        {"rps": {"plain-small": actual}},
    )


def test_strict_json_equal_still_rejects_meaningful_numeric_delta() -> None:
    """Numeric tolerance must not hide a real adjustment difference."""
    assert not _strict_json_equal({"plain-small": 1.0}, {"plain-small": 1.0000001})


def test_strict_json_equal_still_distinguishes_bool_from_integer() -> None:
    """JSON booleans remain distinct from integer ledger values."""
    assert not _strict_json_equal({"plain-small": True}, {"plain-small": 1})


def test_raw_binding_rejects_symlink_escape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A raw artifact symlink may not escape the repository root."""
    raw = _full_valid_raw_report()
    repo, _ = _write_raw_in_repo(tmp_path, monkeypatch, raw)
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(raw), encoding="utf-8")
    link = repo / "perf" / "baselines" / "escape.json"
    link.symlink_to(outside)
    finalized = copy.deepcopy(raw)
    finalized["baseline_policy"] = {
        "type": "verbatim_run",
        "source_git_commit": _FULL_SHA,
        "source_run": _RUN_URL,
        "source_artifact": "perf/baselines/escape.json",
        "source_artifact_sha256": hashlib.sha256(outside.read_bytes()).hexdigest(),
        "measurement_timestamp": raw["module_benchmark"]["timestamp"],
        "normalization": "none",
    }

    violations = _raw_artifact_binding_violations(finalized, role="baseline")

    assert any("within the repository root" in reason for _check, reason in violations)


def test_raw_binding_rejects_directory_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A retained raw artifact must be a readable file, not a directory."""
    raw = _full_valid_raw_report()
    repo, _ = _write_raw_in_repo(tmp_path, monkeypatch, raw)
    (repo / "perf" / "baselines" / "directory.json").mkdir()
    finalized = copy.deepcopy(raw)
    finalized["baseline_policy"] = {
        "type": "verbatim_run",
        "source_git_commit": _FULL_SHA,
        "source_run": _RUN_URL,
        "source_artifact": "perf/baselines/directory.json",
        "source_artifact_sha256": "a" * 64,
        "measurement_timestamp": raw["module_benchmark"]["timestamp"],
        "normalization": "none",
    }

    violations = _raw_artifact_binding_violations(finalized, role="baseline")

    assert any("failed to read retained raw artifact" in reason for _check, reason in violations)


def test_baseline_policy_requires_structured_provenance() -> None:
    """Malformed provenance is reported instead of being accepted or crashing."""
    report = _full_valid_raw_report()
    report["baseline_policy"] = {
        "type": "verbatim_run",
        "source_git_commit": _FULL_SHA,
        "source_run": "https://github.com/cnkang/nginx-markdown-for-agents/"
        "actions/runs/not-a-number/attempts/1",
        "source_artifact": "perf/baselines/raw.json",
        "measurement_timestamp": "2026-07-28T00:00:00+08:00",
        "normalization": "none",
    }

    violations = _baseline_policy_violations(report, role="baseline")

    assert any("source_run" in reason for _check, reason in violations)
    assert any("UTC offset" in reason for _check, reason in violations)


def test_baseline_policy_non_object_is_structured_violation() -> None:
    """A non-object baseline_policy must fail closed without AttributeError."""
    report = _full_valid_raw_report()
    report["baseline_policy"] = "invalid"

    violations = _baseline_policy_violations(report, role="baseline")

    assert violations == [
        ("baseline.baseline_policy", "baseline_policy must be an object")
    ]


def test_raw_binding_verbatim_requires_exact_baseline() -> None:
    """A verbatim baseline cannot diverge from its retained raw report."""
    finalized = _load_canonical_module_baseline()
    assert _raw_artifact_binding_violations(finalized, role="baseline") == []

    finalized["module_benchmark"]["scenarios"][0]["metrics"]["rps"] = 1
    violations = _raw_artifact_binding_violations(finalized, role="baseline")
    assert any(
        "verbatim_run module_benchmark differs" in reason
        for _check, reason in violations
    )


def test_conservative_normalized_rejects_truth_metric_modification() -> None:
    """conservative_normalized must not modify truth metrics."""
    raw = _full_valid_raw_report()
    finalized = copy.deepcopy(raw)
    finalized["module_benchmark"]["scenarios"][0]["metrics"]["fullbuffer_path_hits"] = 999
    violations = _conservative_normalized_truth_violations(finalized, raw, "baseline")
    assert any("fullbuffer_path_hits" in r for _c, r in violations)


def test_conservative_normalized_rejects_environment_modification() -> None:
    """conservative_normalized must not modify environment fields."""
    raw = _full_valid_raw_report()
    finalized = copy.deepcopy(raw)
    finalized["module_benchmark"]["nginx_version"] = "nginx/1.30.4"
    violations = _conservative_normalized_truth_violations(finalized, raw, "baseline")
    assert any("nginx_version" in r for _c, r in violations)


def test_conservative_normalized_rejects_status_modification() -> None:
    """conservative_normalized must not modify scenario status."""
    raw = _full_valid_raw_report()
    finalized = copy.deepcopy(raw)
    finalized["module_benchmark"]["scenarios"][0]["status"] = "skipped"
    violations = _conservative_normalized_truth_violations(finalized, raw, "baseline")
    assert any("status" in r for _c, r in violations)


def test_conservative_normalized_allows_rps_adjustment() -> None:
    """conservative_normalized may adjust RPS without truth violations."""
    raw = _full_valid_raw_report()
    finalized = copy.deepcopy(raw)
    # Add an rps field to one scenario and lower it.
    raw["module_benchmark"]["scenarios"][0]["metrics"]["rps"] = 1000
    finalized["module_benchmark"]["scenarios"][0]["metrics"]["rps"] = 950
    violations = _conservative_normalized_truth_violations(finalized, raw, "baseline")
    assert violations == []


def test_conservative_normalized_rejects_added_scenario() -> None:
    """conservative_normalized must not add scenarios absent from raw."""
    raw = _full_valid_raw_report()
    finalized = copy.deepcopy(raw)
    finalized["module_benchmark"]["scenarios"].append(
        {"name": "extra", "status": "completed", "metrics": {}}
    )
    violations = _conservative_normalized_truth_violations(finalized, raw, "baseline")
    assert any("extra" in r for _c, r in violations)


def test_sha256_file_matches_hashlib(tmp_path: Path) -> None:
    """_sha256_file computes the same digest as hashlib."""
    path = tmp_path / "data.bin"
    payload = b'{"key": "value"}\n'
    path.write_bytes(payload)
    assert _sha256_file(path) == hashlib.sha256(payload).hexdigest()


def test_candidate_gate_rejects_reference_reuse(tmp_path, monkeypatch, capsys):
    """Neither an old report nor a reference at HEAD can qualify the candidate."""
    args = parse_args(["--output", str(tmp_path / "result.json")])
    args.benchmark_report = "perf/reports/module-candidate.json"
    monkeypatch.setenv("EVIDENCE_GATE_REQUIRE_CANDIDATE_HEAD", "1")
    monkeypatch.setattr(evidence_gate, "_get_git_commit_full", lambda: "c" * 40)
    reference = json.loads((evidence_gate.REPO_ROOT / "perf/baselines/module-baseline-092.json")
                           .read_text(encoding="utf-8"))
    monkeypatch.setattr(evidence_gate, "REPO_ROOT", tmp_path)
    assert evidence_gate._validate_current_evidence(reference, args, True) == 1
    assert "does not match current git HEAD" in capsys.readouterr().err
    reference["module_benchmark"]["git_commit"] = "c" * 40
    assert evidence_gate._resolve_baseline_head_binding(
        reference, args, True, reference
    ) == ({}, False, 1)
    assert "performance self-comparison" in capsys.readouterr().err


def test_fresh_candidate_requires_exact_commit(monkeypatch):
    """An in-process sample has no policy but still needs its full SHA."""
    monkeypatch.setattr(evidence_gate, "_get_git_commit_full", lambda: "d" * 40)
    report = {"module_benchmark": {"git_commit": "d" * 40}}
    assert not evidence_gate._candidate_identity_violations(report, finalized=False)
    report["module_benchmark"]["git_commit"] = "d" * 8
    assert evidence_gate._candidate_identity_violations(report, finalized=False)


def test_hey_reference_is_independent_and_complete(tmp_path, monkeypatch):
    """A different report or a lost probe must invalidate the frozen run."""
    monkeypatch.setenv("MODULE_BASELINE_VERSION", "hey")
    root = evidence_gate.REPO_ROOT
    path = Path("perf/baselines/module-baseline-hey.json")
    reference = json.loads((root / path).read_bytes())
    historical = json.loads((root / "perf/baselines/module-baseline-092.json").read_bytes())
    assert reference["module_benchmark"]["load_generator"] == "hey"
    assert reference["module_benchmark"]["git_commit"] == "5c2ebf8ccf10787aff2a75ee398e38569940c022"
    assert historical["module_benchmark"]["load_generator"] == "ab"
    mismatches = dict(evidence_gate._check_environment_compatibility(reference, historical))
    assert "load_generator" in mismatches
    assert "scenario.chunked-medium.input_bytes" in mismatches
    assert not evidence_gate._validate_benchmark_evidence(reference, role="baseline")
    assert not evidence_gate._hey_reference_errors()

    target = tmp_path / path
    target.parent.mkdir(parents=True)
    target.write_bytes((root / path).read_bytes())
    monkeypatch.setattr(evidence_gate, "REPO_ROOT", tmp_path)
    assert evidence_gate._hey_reference_errors()[0][0] == "baseline.probes"
    target.write_text(json.dumps(historical), encoding="utf-8")
    assert evidence_gate._hey_reference_errors()[0][0] == "baseline.digest"


def test_paired_workload_rejects_self_comparison_and_input_drift():
    import compare_module_pair as pair

    reference = json.loads(
        (evidence_gate.REPO_ROOT / "perf/baselines/module-baseline-hey.json").read_bytes()
    )
    sample = copy.deepcopy(reference)
    with pytest.raises(ValueError, match="self-comparison"):
        pair.compare(sample, reference)
    sample["module_benchmark"]["git_commit"] = "c" * 40
    assert pair.compare(sample, reference)["verdict"] == "GO"
    sample["module_benchmark"]["scenarios"][-1]["load_integrity"]["configured_requests"] += 1
    with pytest.raises(ValueError, match="incompatible"):
        pair.compare(sample, reference)
    sample["module_benchmark"]["load_generator"] = "ab"
    with pytest.raises(ValueError, match="hey"):
        pair.workload(sample)


def _make_round_sample(base: dict, commit: str, run: str, ts: str, large_p50: float, ttfb_p50: float) -> dict:
    sample = copy.deepcopy(base)
    sample["module_benchmark"]["git_commit"] = commit
    sample["module_benchmark"]["timestamp"] = ts
    sample["baseline_policy"]["source_git_commit"] = commit
    sample["baseline_policy"]["source_run"] = run
    sample["baseline_policy"]["measurement_timestamp"] = ts
    sample["baseline_policy"]["source_artifact_sha256"] = "a" * 64
    for s in sample["module_benchmark"]["scenarios"]:
        if s["name"] == "large-body":
            s["metrics"]["latency_p50_ms"] = large_p50
        if s["name"] == "streaming-first":
            s["metrics"]["ttfb_p50_ms"] = ttfb_p50
    return sample


def test_paired_compare_rounds_uses_alternating_order_and_median():
    import compare_module_pair as pair

    reference = json.loads(
        (evidence_gate.REPO_ROOT / "perf/baselines/module-baseline-hey.json").read_bytes()
    )
    ref_sha = reference["module_benchmark"]["git_commit"]
    cand_sha = "c" * 40
    run = "https://github.com/cnkang/nginx-markdown-for-agents/actions/runs/999/attempts/1"

    # Alternating timestamps: R1, C1, C2, R2, R3, C3
    refs = [
        _make_round_sample(reference, ref_sha, run, "2027-01-02T01:00:00Z", 140.0, 2.8),
        _make_round_sample(reference, ref_sha, run, "2027-01-02T01:15:00Z", 139.0, 2.9),
        _make_round_sample(reference, ref_sha, run, "2027-01-02T01:20:00Z", 141.0, 3.0),
    ]
    cands = [
        _make_round_sample(reference, cand_sha, run, "2027-01-02T01:05:00Z", 138.0, 3.3),  # single noisy spike
        _make_round_sample(reference, cand_sha, run, "2027-01-02T01:10:00Z", 139.0, 2.85),
        _make_round_sample(reference, cand_sha, run, "2027-01-02T01:25:00Z", 139.5, 2.88),
    ]
    res = pair.compare_rounds(cands, refs)
    assert res["verdict"] == "GO"
    assert res["rounds_completed"] == 3
    assert res["execution_order"] == [
        "reference", "candidate", "candidate", "reference", "reference", "candidate"
    ]
    assert res["median_metrics"]["reference"]["p50_latency_large_pct"] == 140.0
    assert res["median_metrics"]["candidate"]["p50_latency_large_pct"] == 139.0
    assert "measurement_variability" in res
    assert len(res["scenario_summary"]) == 8

    # Regression > 5% on large p50 MUST return NO_GO even with 3 rounds.
    regressed = [
        _make_round_sample(reference, cand_sha, run, "2027-01-02T01:05:00Z", 160.0, 2.8),
        _make_round_sample(reference, cand_sha, run, "2027-01-02T01:10:00Z", 161.0, 2.8),
        _make_round_sample(reference, cand_sha, run, "2027-01-02T01:25:00Z", 162.0, 2.8),
    ]
    bad = pair.compare_rounds(regressed, refs)
    assert bad["verdict"] == "NO_GO"
    assert any(b["metric"] == "p50_latency_large_pct" for b in bad["breaches"])

    # Fewer than 3 rounds must fail closed.
    with pytest.raises(ValueError, match="at least 3"):
        pair.compare_rounds(cands[:2], refs[:2])

    # Non-alternating timestamp order must fail closed.
    bad_order = copy.deepcopy(refs)
    bad_order[0]["baseline_policy"]["measurement_timestamp"] = "2027-01-02T01:30:00Z"
    with pytest.raises(ValueError, match="non-alternating"):
        pair.compare_rounds(cands, bad_order)


def _write_paired_raw_files(root: Path, paired: dict, cands: list[dict], refs: list[dict]) -> None:
    """Materialize raw round files matching paired-comparison.json digests."""
    import hashlib

    reports = root / "perf" / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    for idx, entry in enumerate(paired["rounds"]):
        for role, sample in (("reference", refs[idx]), ("candidate", cands[idx])):
            rel = f"perf/reports/module-{role}-r{idx + 1}-raw.json"
            raw_obj = {k: v for k, v in sample.items() if k != "baseline_policy"}
            payload = json.dumps(raw_obj).encode("utf-8")
            (root / rel).write_bytes(payload)
            entry[role]["policy"]["source_artifact"] = rel
            entry[role]["policy"]["source_artifact_sha256"] = hashlib.sha256(payload).hexdigest()
    cands[-1]["baseline_policy"]["source_artifact_sha256"] = (
        paired["rounds"][-1]["candidate"]["policy"]["source_artifact_sha256"]
    )


def _write_paired_env_file(root: Path, paired: dict, content: bytes = b"env=test\n") -> None:
    env_path = root / "paired-environment.txt"
    env_path.write_bytes(content)
    paired["environment_sha256"] = hashlib.sha256(content).hexdigest()


def test_dual_layer_gate_accepts_drift_with_passing_pair_and_rejects_tampering(tmp_path, monkeypatch):
    """Dual-layer mode tolerates cross-runner drift only with a verified GO pair."""
    import compare_module_pair as pair

    monkeypatch.setenv("MODULE_BASELINE_VERSION", "hey")
    monkeypatch.setenv("EVIDENCE_GATE_REQUIRE_CANDIDATE_HEAD", "1")
    monkeypatch.setattr(evidence_gate, "_get_git_commit_full", lambda: "c" * 40)

    frozen_bytes = (evidence_gate.REPO_ROOT / "perf/baselines/module-baseline-hey.json").read_bytes()
    frozen = json.loads(frozen_bytes)
    frozen_target = tmp_path / "perf/baselines/module-baseline-hey.json"
    frozen_target.parent.mkdir(parents=True, exist_ok=True)
    frozen_target.write_bytes(frozen_bytes)
    monkeypatch.setattr(evidence_gate, "REPO_ROOT", tmp_path)

    ref_sha = frozen["module_benchmark"]["git_commit"]
    cand_sha = "c" * 40
    run = "https://github.com/cnkang/nginx-markdown-for-agents/actions/runs/999/attempts/1"

    refs = [
        _make_round_sample(frozen, ref_sha, run, "2027-01-02T01:00:00Z", 140.0, 2.8),
        _make_round_sample(frozen, ref_sha, run, "2027-01-02T01:15:00Z", 140.0, 2.8),
        _make_round_sample(frozen, ref_sha, run, "2027-01-02T01:20:00Z", 140.0, 2.8),
    ]
    cands = [
        _make_round_sample(frozen, cand_sha, run, "2027-01-02T01:05:00Z", 139.0, 2.8),
        _make_round_sample(frozen, cand_sha, run, "2027-01-02T01:10:00Z", 139.0, 2.8),
        _make_round_sample(frozen, cand_sha, run, "2027-01-02T01:25:00Z", 139.0, 2.8),
    ]
    paired = pair.compare_rounds(cands, refs)
    _write_paired_env_file(tmp_path, paired)
    _write_paired_raw_files(tmp_path, paired, cands, refs)
    paired_path = tmp_path / "paired-comparison.json"
    paired_path.write_text(json.dumps(paired), encoding="utf-8")
    out_path = tmp_path / "evidence-hey.json"

    monkeypatch.setattr(
        evidence_gate, "validate_read_path", lambda p, purpose="": Path(p)
    )
    monkeypatch.setattr(
        evidence_gate, "validate_write_path_within_root", lambda p, root, purpose="": Path(p)
    )
    args = evidence_gate.parse_args([
        "--mode", "blocking",
        "--benchmark-report", str(tmp_path / "cand.json"),
        "--paired-comparison", str(paired_path),
        "--output", str(out_path),
    ])
    cur_metrics = evidence_gate._extract_evidence_metrics(cands[-1])
    base_metrics = evidence_gate._extract_evidence_metrics(frozen)
    rc = evidence_gate._evaluate_dual_layer(
        cands[-1], args, True, cur_metrics, base_metrics, evidence_gate._load_thresholds(), True
    )
    assert rc == 0
    written = json.loads(out_path.read_text(encoding="utf-8"))
    assert written["gate_model"] == "dual_layer_paired_and_frozen"
    assert written["verdict"] == "GO"
    assert written["breaches"] == []
    assert written["frozen_comparison"]["verdict"] == "NO_GO"
    assert written["paired_comparison"]["verdict"] == "GO"

    # Tampering: forge verdict="GO" over regressed raw round data MUST fail closed.
    bad_cands = [
        _make_round_sample(frozen, cand_sha, run, "2027-01-02T01:05:00Z", 170.0, 2.8),
        _make_round_sample(frozen, cand_sha, run, "2027-01-02T01:10:00Z", 170.0, 2.8),
        _make_round_sample(frozen, cand_sha, run, "2027-01-02T01:25:00Z", 170.0, 2.8),
    ]
    tampered = pair.compare_rounds(bad_cands, refs)
    tampered["verdict"] = "GO"
    tampered["breaches"] = []
    _write_paired_env_file(tmp_path, tampered)
    _write_paired_raw_files(tmp_path, tampered, bad_cands, refs)
    # Even if paired rounds[*].metrics is edited to look fast, raw files rule.
    tampered["rounds"][0]["candidate"]["metrics"]["p50_latency_large_pct"] = 100.0
    paired_path.write_text(json.dumps(tampered), encoding="utf-8")
    rc = evidence_gate._evaluate_dual_layer(
        bad_cands[-1], args, True, cur_metrics, base_metrics, evidence_gate._load_thresholds(), True
    )
    assert rc == 1
    assert json.loads(out_path.read_text(encoding="utf-8"))["verdict"] == "NO_GO"

    # Failed critical scenario in a raw round MUST fail closed even with matching digest.
    failed_cands = copy.deepcopy(cands)
    failed_cands[0]["module_benchmark"]["scenarios"][0]["status"] = "failed"
    failed_paired = copy.deepcopy(paired)
    _write_paired_env_file(tmp_path, failed_paired)
    _write_paired_raw_files(tmp_path, failed_paired, failed_cands, refs)
    paired_path.write_text(json.dumps(failed_paired), encoding="utf-8")
    rc = evidence_gate._evaluate_dual_layer(
        failed_cands[-1], args, True, cur_metrics, base_metrics, evidence_gate._load_thresholds(), True
    )
    assert rc == 1
    failed_out = json.loads(out_path.read_text(encoding="utf-8"))
    assert failed_out["verdict"] == "MISSING_EVIDENCE"
    assert "raw evidence invalid" in failed_out["breaches"][0]["reason"]

    # Corrupted raw file digest MUST fail closed with MISSING_EVIDENCE.
    _write_paired_raw_files(tmp_path, paired, cands, refs)
    bad_digest = copy.deepcopy(paired)
    bad_digest["rounds"][0]["candidate"]["policy"]["source_artifact_sha256"] = "0" * 64
    paired_path.write_text(json.dumps(bad_digest), encoding="utf-8")
    rc = evidence_gate._evaluate_dual_layer(
        cands[-1], args, True, cur_metrics, base_metrics, evidence_gate._load_thresholds(), True
    )
    assert rc == 1
    assert json.loads(out_path.read_text(encoding="utf-8"))["verdict"] == "MISSING_EVIDENCE"

    # Tampered paired-environment.txt MUST fail closed.
    paired_path.write_text(json.dumps(paired), encoding="utf-8")
    (tmp_path / "paired-environment.txt").write_bytes(b"env=tampered\n")
    rc = evidence_gate._evaluate_dual_layer(
        cands[-1], args, True, cur_metrics, base_metrics, evidence_gate._load_thresholds(), True
    )
    assert rc == 1
    assert json.loads(out_path.read_text(encoding="utf-8"))["verdict"] == "MISSING_EVIDENCE"
    _write_paired_env_file(tmp_path, paired)

    # Non-alternating round timestamps MUST fail closed.
    bad_ts = copy.deepcopy(paired)
    bad_ts["rounds"][0]["reference"]["policy"]["measurement_timestamp"] = "2027-01-02T01:30:00Z"
    paired_path.write_text(json.dumps(bad_ts), encoding="utf-8")
    rc = evidence_gate._evaluate_dual_layer(
        cands[-1], args, True, cur_metrics, base_metrics, evidence_gate._load_thresholds(), True
    )
    assert rc == 1
    assert json.loads(out_path.read_text(encoding="utf-8"))["verdict"] == "MISSING_EVIDENCE"

    # Mismatched finalized current report digest vs final candidate round MUST fail closed.
    paired_path.write_text(json.dumps(paired), encoding="utf-8")
    mismatched_cur = copy.deepcopy(cands[-1])
    mismatched_cur["baseline_policy"]["source_artifact_sha256"] = "f" * 64
    rc = evidence_gate._evaluate_dual_layer(
        mismatched_cur, args, True, cur_metrics, base_metrics, evidence_gate._load_thresholds(), True
    )
    assert rc == 1
    assert json.loads(out_path.read_text(encoding="utf-8"))["verdict"] == "MISSING_EVIDENCE"

    # Self-comparison in paired file MUST fail closed.
    self_paired = copy.deepcopy(paired)
    self_paired["reference"]["source_git_commit"] = cand_sha
    paired_path.write_text(json.dumps(self_paired), encoding="utf-8")
    rc = evidence_gate._evaluate_dual_layer(
        cands[-1], args, True, cur_metrics, base_metrics, evidence_gate._load_thresholds(), True
    )
    assert rc == 1
    assert json.loads(out_path.read_text(encoding="utf-8"))["verdict"] == "MISSING_EVIDENCE"

    # Absolute fallback_rate > 0.05 MUST fail closed even when paired passes.
    paired_path.write_text(json.dumps(paired), encoding="utf-8")
    bad_fb_metrics = dict(cur_metrics)
    bad_fb_metrics["fallback_rate_abs"] = 0.08
    rc = evidence_gate._evaluate_dual_layer(
        cands[-1], args, True, bad_fb_metrics, base_metrics, evidence_gate._load_thresholds(), True
    )
    assert rc == 1
    assert json.loads(out_path.read_text(encoding="utf-8"))["verdict"] == "NO_GO"


def _assert_paired_metric_verdict(cand_vals, base, refs, thresholds, verdict, status):
    cands = [{**base, "p50_latency_small_pct": v} for v in cand_vals]
    res = evidence_gate.evaluate_paired_rounds(cands, refs, thresholds)
    row = next(r for r in res["results"] if r["metric"] == "p50_latency_small_pct")
    assert res["verdict"] == verdict, cand_vals
    assert row["status"] == status, cand_vals
    assert row["actual"] == 10.0
    assert "actual_unrounded" not in row


def test_paired_median_precision_matches_round_majority_for_all_orders():
    """Unrounded deviations keep paired median aligned with majority round status."""
    import itertools

    thresholds = {"module_level": {"p50_latency_small_pct": 10}}
    base = {
        "p50_latency_small_pct": 100.0,
        "p95_latency_small_pct": 100.0,
        "p50_latency_large_pct": 100.0,
        "ttfb_streaming_large_pct": 100.0,
        "memory_slope_pct": 100.0,
        "fallback_rate_abs": 0.0,
    }
    refs = [dict(base) for _ in range(3)]
    for cand_vals in itertools.permutations((110.00001, 109.99999, 110.00002)):
        _assert_paired_metric_verdict(cand_vals, base, refs, thresholds, "NO_GO", "breach")
    for cand_vals in itertools.permutations((109.99999, 110.00001, 109.99998)):
        _assert_paired_metric_verdict(cand_vals, base, refs, thresholds, "GO", "pass")
    # Even-length 4-round median uses unrounded values across the middle pair.
    refs_4 = [dict(base) for _ in range(4)]
    _assert_paired_metric_verdict(
        (109.99998, 110.00001, 110.00002, 110.00004),
        base, refs_4, thresholds, "NO_GO", "breach",
    )


def test_within_pair_median_ignores_step_shift_and_enforces_worst_fallback():
    """Exact reproduction of run 53270977898's mid-run VM frequency shift."""
    thresholds = evidence_gate._load_thresholds()
    base = {
        "p50_latency_small_pct": 5.2,
        "p95_latency_small_pct": 8.4,
        "p50_latency_large_pct": 147.0,
        "ttfb_streaming_large_pct": 2.95,
        "memory_slope_pct": 8.75,
        "fallback_rate_abs": 0.0,
    }
    # Chronological R1=6.6, C1=6.3, C2=6.3 -> shift -> R2=5.3, R3=5.2, C3=5.2.
    refs = [
        {**base, "p50_latency_small_pct": 6.6},
        {**base, "p50_latency_small_pct": 5.3},
        {**base, "p50_latency_small_pct": 5.2},
    ]
    cands = [
        {**base, "p50_latency_small_pct": 6.3},
        {**base, "p50_latency_small_pct": 6.3},
        {**base, "p50_latency_small_pct": 5.2},
    ]
    res = evidence_gate.evaluate_paired_rounds(cands, refs, thresholds)
    assert res["verdict"] == "GO"
    small = next(r for r in res["results"] if r["metric"] == "p50_latency_small_pct")
    assert small["actual"] == 0.0

    # Real regression in 2 of 3 pairs MUST return NO_GO.
    regressed = [
        {**base, "p50_latency_small_pct": 8.0},
        {**base, "p50_latency_small_pct": 6.5},
        {**base, "p50_latency_small_pct": 5.2},
    ]
    bad = evidence_gate.evaluate_paired_rounds(regressed, refs, thresholds)
    assert bad["verdict"] == "NO_GO"
    assert any(b["metric"] == "p50_latency_small_pct" for b in bad["breaches"])

    # Single round fallback_rate > 0.05 MUST fail closed (worst round wins).
    fb_spike = [
        {**base, "fallback_rate_abs": 0.0},
        {**base, "fallback_rate_abs": 0.08},
        {**base, "fallback_rate_abs": 0.0},
    ]
    fb_bad = evidence_gate.evaluate_paired_rounds(fb_spike, refs, thresholds)
    assert fb_bad["verdict"] == "NO_GO"
    assert any(b["metric"] == "fallback_rate_abs" for b in fb_bad["breaches"])
