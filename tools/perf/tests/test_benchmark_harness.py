"""Integration tests for the module-level benchmark harness.

Tests:
  1. Validates the ``module_benchmark`` schema in ``perf/metrics-schema.json``
     is well-formed (required fields, types, enums, constraints).
  2. Tests that ``run_module_benchmark.sh`` exits with code 75 when NGINX_BIN
     is unset (Requirement 1.7).
  3. Tests the JSON report structure matches the schema using a mock report
     (Requirements 1.1, 1.5).
  4. Tests port cleanup on EXIT/INT/TERM signals — verifies trap-based cleanup
     kills spawned processes and removes temp files (Requirement 1.5).

Run:
    python3 -m pytest tools/perf/tests/test_benchmark_harness.py -q

**Validates: Requirements 1.1, 1.5, 1.7**
"""


import contextlib
import io
import importlib.util
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import tempfile
import time
import zlib
from pathlib import Path

import pytest

from tools.perf.report_schema import validate_module_benchmark
from tools.perf.upstream_mock import MockUpstreamHandler
from tools.perf.evidence_gate import _TRUSTED_TOOL_ROOTS
from tools.perf.benchmark_validation import (
    _ab_performance,
    _hey_performance,
    ScenarioResultInput,
    attach_response_probe,
    build_scenario_result,
    compare_streaming_probe_bodies,
    parse_ab_result,
    parse_curl_header_artifact,
    parse_hey_result,
    merge_diagnostics_metrics,
    _parse_prometheus_labels,
    parse_prometheus_metrics,
    _decompression_path_metrics,
    validate_response_probe,
)

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
SCHEMA_PATH = REPO_ROOT / "perf" / "metrics-schema.json"
BENCHMARK_SCRIPT = REPO_ROOT / "tools" / "perf" / "run_module_benchmark.sh"
MAKEFILE_PATH = REPO_ROOT / "Makefile"


VALID_AB_OUTPUT = """
Complete requests:      10
Failed requests:        0
Requests per second:    100.00 [#/sec] (mean)
  50%      2
  95%      4
  99%      5
"""

VALID_HEY_OUTPUT = """response-time,DNS+dialup,DNS,Request-write,Response-delay,Response-read,status-code,offset,error
0.010,0,0,0,0,0,200,0,
0.020,0,0,0,0,0,200,0,
"""


def test_parse_prometheus_v1_metrics_for_benchmark_adapter():
    metrics = parse_prometheus_metrics(
        """# TYPE nginx_markdown_conversion_attempts_total counter
nginx_markdown_conversion_attempts_total{engine="streaming"} 3
nginx_markdown_conversion_attempts_total{engine="full_buffer"} 2
nginx_markdown_conversion_deliveries_total{engine="streaming"} 3
nginx_markdown_streaming_events_total{transition="fallback",reason="precommit_html_error"} 1
nginx_markdown_decompression_events_total{encoding="brotli",outcome="success",reason="ok"} 4
nginx_markdown_decompression_events_total{encoding="brotli",outcome="failure",reason="budget_exceeded"} 1
"""
    )

    assert metrics["streaming_path_hits"] == 3
    assert metrics["fullbuffer_path_hits"] == 2
    assert metrics["streaming"]["fallback_total"] == 1
    assert metrics["perf"]["decompression_events_total"] == 5
    assert metrics["perf"]["decompression_budget_exceeded_total"] == 1
    assert "zero_copy_output_total" not in metrics["perf"]


def test_prometheus_labels_honor_escaping_and_embedded_delimiters():
    labels = _parse_prometheus_labels(
        r'path="a,b}",quote="a\"b",slash="a\\b",line="a\nb"'
    )
    assert labels == {
        "path": "a,b}",
        "quote": 'a"b',
        "slash": r"a\b",
        "line": "a\nb",
    }


@pytest.mark.parametrize(
    "label_text",
    [
        'engine="streaming",engine="full_buffer"',
        'engine="streaming",',
        'engine="bad\\q"',
        'engine="unterminated',
    ],
)
def test_prometheus_labels_reject_duplicate_or_malformed_sets(label_text):
    assert _parse_prometheus_labels(label_text) is None


def test_nonfinite_prometheus_samples_are_ignored():
    metrics = parse_prometheus_metrics(
        "nginx_markdown_conversion_attempts_total{engine=\"streaming\"} NaN\n"
        "nginx_markdown_conversion_attempts_total{engine=\"full_buffer\"} +Inf\n"
    )

    assert metrics["streaming_path_hits"] == 0
    assert metrics["fullbuffer_path_hits"] == 0


def test_aggregate_decompression_events_are_not_misattributed():
    assert _decompression_path_metrics(
        "gzip", {"decompression_events_total": 7}, 1, 1
    ) == (None, None)


def test_merge_diagnostics_metrics_preserves_exact_counter_sources():
    metrics = parse_prometheus_metrics(
        'nginx_markdown_conversion_attempts_total{engine="streaming"} 3\n'
    )
    merged = merge_diagnostics_metrics(
        metrics,
        {
            "runtime": {
                "module_metrics": {
                    "streaming_requests_total": 3,
                    "precommit_failopen_total": 0,
                    "copied_output_total": 1,
                }
            }
        },
    )
    assert merged["streaming"]["requests_total"] == 3
    assert merged["streaming"]["precommit_failopen_total"] == 0
    assert "zero_copy_output_total" not in merged["perf"]
    assert merged["perf"]["copied_output_total"] == 1


def test_parse_prometheus_metrics_does_not_infer_output_ownership():
    metrics = parse_prometheus_metrics(
        'nginx_markdown_conversion_deliveries_total{engine="streaming"} 4\n'
        'nginx_markdown_conversion_deliveries_total{engine="full_buffer"} 2\n'
    )
    assert "zero_copy_output_total" not in metrics["perf"]
    assert "copied_output_total" not in metrics["perf"]


def test_missing_diagnostics_counters_fail_closed_in_scenario_metrics():
    result = build_scenario_result(
        ScenarioResultInput(
            raw_content=VALID_AB_OUTPUT,
            name="streaming-first",
            profile="streaming_first",
            compression="none",
            transfer_encoding="chunked",
            concurrency=1,
            worker_rss_kb=1,
            load_generator="ab",
            ttfb={"ttfb_p50_ms": 1.0, "ttfb_p95_ms": 2.0},
            nginx_metrics=parse_prometheus_metrics(
                'nginx_markdown_conversion_attempts_total{engine="streaming"} 3\n'
            ),
            input_bytes=1,
            baseline_rss_kb=1,
            peak_rss_kb=1,
            iterations=10,
            load_exit_code=0,
        )
    )
    assert result["scenario_config"] == "explicit-streaming"
    assert result["metrics"]["fallback_rate"] is None
    assert "precommit_failopen_total" not in result["metrics"]
    assert result["metrics"]["throughput_mbytes_per_sec"] == pytest.approx(0.0001)


def test_zero_streaming_requests_report_zero_fallback_rate():
    """A full-buffer-only scenario has zero fallback rate, not missing data."""
    result = build_scenario_result(
        ScenarioResultInput(
            raw_content=VALID_AB_OUTPUT,
            name="large-body",
            profile="balanced",
            compression="none",
            transfer_encoding="identity",
            concurrency=1,
            worker_rss_kb=1,
            load_generator="ab",
            ttfb={"ttfb_p50_ms": 1.0, "ttfb_p95_ms": 2.0},
            nginx_metrics={
                "streaming": {
                    "requests_total": 0,
                    "precommit_failopen_total": 0,
                },
                "streaming_path_hits": 0,
                "fullbuffer_path_hits": 10,
            },
            input_bytes=1,
            baseline_rss_kb=1,
            peak_rss_kb=1,
            iterations=10,
            load_exit_code=0,
        )
    )
    assert result["metrics"]["fallback_rate"] == 0.0


def test_endpoint_fetch_failure_fails_scenario_closed():
    result = build_scenario_result(
        ScenarioResultInput(
            raw_content=VALID_AB_OUTPUT,
            name="streaming-first",
            profile="streaming_first",
            compression="none",
            transfer_encoding="chunked",
            concurrency=1,
            worker_rss_kb=1,
            load_generator="ab",
            ttfb={"ttfb_p50_ms": 1.0, "ttfb_p95_ms": 2.0},
            nginx_metrics={},
            input_bytes=1,
            baseline_rss_kb=1,
            peak_rss_kb=1,
            iterations=10,
            load_exit_code=0,
            metrics_exit_code=7,
        )
    )
    assert result["status"] == "failed"
    assert result["endpoint_integrity"]["verdict"] == "fail"
    assert "metrics_curl_exit: 7" in result["reason"]


def test_ab_requires_all_requests_and_zero_failures():
    assert parse_ab_result(VALID_AB_OUTPUT, 10)["verdict"] == "pass"

    failed = parse_ab_result(
        VALID_AB_OUTPUT.replace("Failed requests:        0", "Failed requests:        1"),
        10,
    )
    assert failed["verdict"] == "fail"
    assert failed["failed_requests"] == 1


def test_ab_rejects_non_2xx_and_incomplete_results():
    non_2xx = parse_ab_result(
        f"{VALID_AB_OUTPUT}\nNon-2xx responses:      1\n", 10
    )
    incomplete = parse_ab_result(
        VALID_AB_OUTPUT.replace("Complete requests:      10", "Complete requests:      9"),
        10,
    )

    assert non_2xx["verdict"] == "fail"
    assert non_2xx["non_2xx_responses"] == 1
    assert incomplete["verdict"] == "fail"


def test_ab_missing_performance_profile_fails_scenario_closed():
    """Missing percentile lines must fail the scenario, not yield zero rps."""
    partial = (
        "Complete requests:      10\n"
        "Failed requests:        0\n"
        "Requests per second:    100.00 [#/sec] (mean)\n"
    )
    assert _ab_performance(partial) is None
    assert _ab_performance(VALID_AB_OUTPUT) == (100.0, 2.0, 4.0, 5.0)

    result = build_scenario_result(
        ScenarioResultInput(
            raw_content=partial,
            name="streaming-first",
            profile="streaming_first",
            compression="none",
            transfer_encoding="chunked",
            concurrency=1,
            worker_rss_kb=1,
            load_generator="ab",
            ttfb={"ttfb_p50_ms": 1.0, "ttfb_p95_ms": 2.0},
            nginx_metrics={},
            input_bytes=1,
            baseline_rss_kb=1,
            peak_rss_kb=1,
            iterations=10,
            load_exit_code=0,
        )
    )
    assert result["status"] == "failed"
    assert "load_result_unparseable: performance fields" in result["reason"]


def test_hey_missing_performance_profile_fails_scenario_closed():
    """Empty or malformed hey CSV must fail the scenario, not yield zero rps."""
    assert _hey_performance("not,valid,csv\n") is None
    assert _hey_performance("") is None

    result = build_scenario_result(
        ScenarioResultInput(
            raw_content="",
            name="streaming-first",
            profile="streaming_first",
            compression="none",
            transfer_encoding="chunked",
            concurrency=1,
            worker_rss_kb=1,
            load_generator="hey",
            ttfb={"ttfb_p50_ms": 1.0, "ttfb_p95_ms": 2.0},
            nginx_metrics={},
            input_bytes=1,
            baseline_rss_kb=1,
            peak_rss_kb=1,
            iterations=2,
            load_exit_code=0,
        )
    )
    assert result["status"] == "failed"
    assert "load_result_unparseable" in result["reason"]


def test_hey_rejects_non_2xx_transport_errors_and_short_results():
    assert parse_hey_result(VALID_HEY_OUTPUT, 2)["verdict"] == "pass"

    non_2xx = parse_hey_result(VALID_HEY_OUTPUT.replace(",200,", ",500,", 1), 2)
    transport = parse_hey_result(
        VALID_HEY_OUTPUT.replace("200,0,\n", "200,0,connection reset\n", 1),
        2,
    )
    incomplete = parse_hey_result(VALID_HEY_OUTPUT, 3)

    assert non_2xx["verdict"] == "fail"
    assert non_2xx["non_2xx_responses"] == 1
    assert transport["verdict"] == "fail"
    assert transport["transport_errors"] == 1
    assert incomplete["verdict"] == "fail"


@pytest.mark.parametrize(
    ("status", "headers", "body", "reason_fragment"),
    [
        (500, {"content-type": "text/markdown"}, b"# Heading\nTail", "http_status"),
        (200, {"content-type": "text/html"}, b"# Heading\nTail", "content_type"),
        (200, {"content-type": "text/markdown"}, b"", "body_empty"),
        (200, {"content-type": "text/markdown"}, b"# Heading", "tail_token"),
    ],
)
def test_response_probe_rejects_incorrect_markdown(
    status, headers, body, reason_fragment
):
    result = validate_response_probe(
        status=status,
        headers=headers,
        body=body,
        expected_heading="Heading",
        expected_tail_token="Tail",
        expected_tail_count=1,
        compressed=False,
    )

    assert result["verdict"] == "fail"
    assert reason_fragment in result["failure_reason"]


@pytest.mark.parametrize("encoding", ["gzip", "deflate", "brotli"])
def test_compressed_probe_rejects_content_encoding(encoding):
    result = validate_response_probe(
        status=200,
        headers={
            "content-type": "text/markdown",
            "content-encoding": encoding,
        },
        body=b"# Heading\nTail",
        expected_heading="Heading",
        expected_tail_token="Tail",
        expected_tail_count=1,
        compressed=True,
    )

    assert result["verdict"] == "fail"
    assert "content_encoding" in result["failure_reason"]


@pytest.mark.parametrize(
    "body",
    [b"\x1f\x8bcompressed", zlib.compress(b"compressed")],
)
def test_compressed_probe_rejects_wire_compressed_body(body):
    result = validate_response_probe(
        status=200,
        headers={"content-type": "text/markdown"},
        body=body,
        expected_heading="Heading",
        expected_tail_token="Tail",
        expected_tail_count=1,
        compressed=True,
    )

    assert result["verdict"] == "fail"
    assert "compressed_payload" in result["failure_reason"]


def test_response_probe_accepts_complete_markdown():
    result = validate_response_probe(
        status=200,
        headers={"content-type": "text/markdown; charset=utf-8"},
        body=b"# Heading\n\nTail",
        expected_heading="Heading",
        expected_tail_token="Tail",
        expected_tail_count=1,
        compressed=True,
    )

    assert result["verdict"] == "pass"
    assert result["body_bytes"] > 0
    assert result["body_sha256"]


def test_curl_headers_use_final_response_block_and_normalize_names():
    status, headers = parse_curl_header_artifact(
        "HTTP/1.1 100 Continue\r\nX-Interim: ignored\r\n\r\n"
        "HTTP/2 200\r\nContent-Type: text/markdown\r\nVary: Accept\r\n"
    )

    assert status == 200
    assert headers == {
        "content-type": "text/markdown",
        "vary": "Accept",
    }


@pytest.mark.parametrize(
    "content",
    [
        "plain text",
        "HTTP/1.1 200 OK\nMalformed-Header\n",
        "HTTP/1.1 200OK\n",
        # One malformed artifact: a duplicate response status line.
        (
            "HTTP/1.1 200 OK\nContent-Type: text/markdown\n"
            + "HTTP/1.1 200 OK\n"
        ),
    ],
)
def test_curl_headers_reject_malformed_artifacts(content):
    with pytest.raises(ValueError):
        parse_curl_header_artifact(content)


def test_http_500_probe_prevents_completed_scenario():
    scenario = {"name": "plain-small", "status": "completed"}
    probe = {"verdict": "fail", "failure_reason": "http_status: 500"}

    result = attach_response_probe(scenario, probe)

    assert result["status"] == "failed"
    assert result["reason"] == "response_correctness_failed: http_status: 500"


@pytest.mark.parametrize(
    "scenario_name",
    [
        "gzip-streaming-first",
        "deflate-streaming-first",
        "brotli-streaming-first",
    ],
)
def test_compressed_streaming_probe_must_match_uncompressed(scenario_name):
    probes = {
        "streaming-first": b"# Heading\nTail",
        scenario_name: b"# Heading\nDifferent Tail",
    }

    failures = compare_streaming_probe_bodies(probes)

    assert failures[scenario_name] == "response_body_mismatch: streaming-first"


def test_corpus_benchmark_generates_large_fixtures_before_validation():
    """The canonical benchmark target must materialize baseline fixtures."""
    makefile = MAKEFILE_PATH.read_text(encoding="utf-8")
    target = makefile.split("test-benchmark:", 1)[1].split(
        "test-benchmark-compare:", 1
    )[0]
    generator = "tests/corpus/large/generate-large-fixtures.sh"
    validator = "tools/corpus/validate_corpus.sh"

    assert generator in target
    assert target.index(generator) < target.index(validator)


def test_production_example_gate_loads_dynamic_module_when_provided():
    """Dynamic release builds must load MODULE_SO for nginx -t."""
    makefile = MAKEFILE_PATH.read_text(encoding="utf-8")
    target = makefile.split("test-production-examples-nginx-t:", 1)[1].split(
        "test-production-examples-e2e-smoke:", 1
    )[0]

    assert "test-production-examples-nginx-t: SHELL := /bin/bash" in makefile
    assert 'module_so="$${MODULE_SO:-}"' in target
    assert 'MODULE_SO="$$module_so"' in target
    assert "bash tools/e2e/verify_examples_nginx_t.sh" in target
    verifier = (
        REPO_ROOT / "tools" / "e2e" / "verify_examples_nginx_t.sh"
    ).read_text(encoding="utf-8")
    assert '-g "load_module ${MODULE_SO};"' in verifier


def test_production_example_gate_rewrites_privileged_listeners(tmp_path):
    """nginx -t must not bind production port 80 on an unprivileged runner."""
    fake_nginx = tmp_path / "nginx"
    fake_nginx.write_text(
        """#!/usr/bin/env bash
set -euo pipefail
config=''
while (($#)); do
    if [[ "$1" == '-c' ]]; then
        config="$2"
        shift 2
    else
        shift
    fi
done
[[ -n "$config" && -f "$config" ]]
if grep -Eq '^[[:space:]]*listen[[:space:]]+80[[:space:]]*;' "$config"; then
    echo "privileged listener remained in $config" >&2
    exit 42
fi
if grep -Eq '^[[:space:]]*markdown_(profile|metrics_format|metrics_per_path|metrics_per_path_cardinality|diagnostics_allow|buffer_chunked|streaming_shadow|streaming_zero_copy|llm_provider|chars_per_token|stream_types|stream_threshold|stream_precommit_buffer|stream_flush_min|parse_timeout|parser_budget|decompress_max_size|otel|otel_endpoint)[[:space:]]' "$config"; then
    echo 'unknown directive' >&2
    exit 1
fi
""",
        encoding="utf-8",
    )
    fake_nginx.chmod(0o755)

    result = subprocess.run(
        ["make", "test-production-examples-nginx-t"],
        cwd=REPO_ROOT,
        env={**os.environ, "NGINX_BIN": str(fake_nginx)},
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_module_benchmark_records_actual_fixture_bytes():
    """Every scenario must report the actual fixture size for memory slope."""
    source = BENCHMARK_SCRIPT.read_text(encoding="utf-8")
    assert 'fixture_bytes="$("$RESOLVED_WC" -c < "$CORPUS_DIR/$SC_FIXTURE")"' in source
    assert "input_bytes=int(sys.argv[12])" in source


def test_module_benchmark_uses_stable_critical_fixtures():
    """Critical inputs stay aligned with the checked-in 0.9.1 baseline."""
    source = BENCHMARK_SCRIPT.read_text(encoding="utf-8")
    assert '"chunked-medium|benchmark/tables.html|' in source
    assert '"gzip-large|benchmark/blog-post.html|' in source

    expected_sizes = {
        "benchmark/tables.html": 2248,
        "benchmark/blog-post.html": 6613,
    }
    for fixture, expected_size in expected_sizes.items():
        actual_size = (REPO_ROOT / "tests" / "corpus" / fixture).stat().st_size
        assert actual_size == expected_size


def test_module_benchmark_requires_load_and_response_correctness():
    """Production benchmark must gate completed status on both checks."""
    source = BENCHMARK_SCRIPT.read_text(encoding="utf-8")

    validation_source = (
        REPO_ROOT / "tools" / "perf" / "benchmark_validation.py"
    ).read_text(encoding="utf-8")
    assert "parse_ab_result" in validation_source
    assert "parse_hey_result" in validation_source
    assert "ScenarioResultInput" in source
    assert "build_scenario_result" in source
    assert '"$ITERATIONS" "$load_gen_exit"' in source
    assert "validate_response_probe" in source
    assert "response_correctness_failed" in source
    assert "compare_streaming_probe_bodies" in source
    assert "probe_bodies" in source


def test_canonical_workflow_retains_probe_artifacts():
    workflow = (
        REPO_ROOT / ".github" / "workflows" / "nightly-perf.yml"
    ).read_text(encoding="utf-8")
    paired_runner = (
        REPO_ROOT / "tools" / "perf" / "run_paired_module_benchmark.sh"
    ).read_text(encoding="utf-8")

    module_job = workflow[workflow.index("\n  module-performance:"):]
    assert "tools/perf/run_paired_module_benchmark.sh" in module_job
    assert "module-${role}-raw.json" in paired_runner
    assert "module-${role}-raw-probes" in paired_runner
    assert "perf/reports/module-candidate-raw-probes/" in module_job
    assert "perf/reports/module-candidate-probes/" not in module_job


def test_module_benchmark_materializes_output_derived_probe_directory():
    """The real harness copies probes beside each requested report output."""
    source = BENCHMARK_SCRIPT.read_text(encoding="utf-8")

    assert 'PROBE_OUTPUT_DIR="${OUTPUT_PATH%.json}-probes"' in source
    assert '"$RESOLVED_MKDIR" -p "$PROBE_OUTPUT_DIR"' in source
    assert '"$RESOLVED_CP" -R "$PROBE_DIR/." "$PROBE_OUTPUT_DIR/"' in source


def test_module_benchmark_materializes_all_eight_scenario_probe_triplets():
    """All canonical scenarios run through the response-probe materializer."""
    source = BENCHMARK_SCRIPT.read_text(encoding="utf-8")
    expected = {
        "plain-small",
        "chunked-medium",
        "gzip-large",
        "large-body",
        "streaming-first",
        "gzip-streaming-first",
        "deflate-streaming-first",
        "brotli-streaming-first",
    }

    scenario_lines = {
        line.strip().split("|", 1)[0].strip('"')
        for line in source.splitlines()
        if line.lstrip().startswith('"') and line.count("|") == 5
    }
    assert scenario_lines == expected
    assert 'local headers_file="$PROBE_DIR/${name}.headers"' in source
    assert 'local body_file="$PROBE_DIR/${name}.body"' in source
    assert 'local result_file="$PROBE_DIR/${name}.json"' in source


def test_module_benchmark_cleanup_removes_temp_only_after_probe_materialization():
    """Cleanup removes the temporary workdir, not output-derived probes."""
    source = BENCHMARK_SCRIPT.read_text(encoding="utf-8")
    cleanup_start = source.index("cleanup()")
    cleanup_end = source.index("\n}\n", cleanup_start) + 3
    cleanup = source[cleanup_start:cleanup_end]

    assert '"$RESOLVED_CP" -R "$PROBE_DIR/." "$PROBE_OUTPUT_DIR/"' in source
    assert '"$RESOLVED_RM" -rf "$NGINX_WORKDIR"' in cleanup
    assert "PROBE_OUTPUT_DIR" not in cleanup


def test_module_benchmark_probe_directories_do_not_collide_by_output_basename():
    """Probe directory derivation retains the complete report basename."""
    source = BENCHMARK_SCRIPT.read_text(encoding="utf-8")
    derivation = 'PROBE_OUTPUT_DIR="${OUTPUT_PATH%.json}-probes"'

    assert source.count(derivation) == 1
    assert "${OUTPUT_PATH%/*}" not in source


def test_upstream_mock_splits_chunked_bodies():
    """Chunked benchmark responses must expose multiple bounded chunks."""
    handler = object.__new__(MockUpstreamHandler)
    handler.wfile = io.BytesIO()
    handler._send_common_headers = lambda _encoding: None
    handler.send_header = lambda *_args: None
    handler.end_headers = lambda: None
    body = b"x" * (32 * 1024 + 7)

    handler._send_chunked_response(body, None)

    wire = handler.wfile.getvalue()
    chunks = []
    offset = 0
    while True:
        line_end = wire.index(b"\r\n", offset)
        size = int(wire[offset:line_end], 16)
        offset = line_end + 2
        if size == 0:
            break
        chunks.append(wire[offset:offset + size])
        offset += size + 2

    assert len(chunks) > 1
    assert max(map(len, chunks)) <= 16 * 1024
    assert b"".join(chunks) == body


@pytest.mark.parametrize("component", ["", ".", "..", "a/b", r"a\\b", "nul\x00name"])
def test_upstream_mock_rejects_unsafe_path_components(component):
    """Path validation rejects traversal, separators, and NUL bytes."""
    with pytest.raises(ValueError):
        MockUpstreamHandler._validate_path_component(component)


def test_upstream_mock_preserves_nested_and_double_dot_filenames(tmp_path, monkeypatch):
    """Valid nested paths and filenames containing ``..`` resolve unchanged."""
    corpus_dir = tmp_path / "corpus"
    nested_dir = corpus_dir / "subdir"
    nested_dir.mkdir(parents=True)
    double_dot_file = corpus_dir / "a..b.html"
    nested_file = nested_dir / "file.json"
    double_dot_file.write_bytes(b"double-dot")
    nested_file.write_bytes(b"nested")
    monkeypatch.setenv("CORPUS_DIR", str(corpus_dir))
    handler = object.__new__(MockUpstreamHandler)

    assert handler._resolve_and_verify_path("a..b.html") == double_dot_file.resolve()
    assert handler._resolve_and_verify_path("subdir/file.json") == nested_file.resolve()


def test_upstream_mock_rejects_symlink_escape(tmp_path, monkeypatch):
    """A corpus symlink cannot expose a file outside the corpus root."""
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir()
    outside_file = tmp_path / "outside.txt"
    outside_file.write_bytes(b"outside")
    escape_link = corpus_dir / "escape.txt"
    try:
        escape_link.symlink_to(outside_file)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")

    monkeypatch.setenv("CORPUS_DIR", str(corpus_dir))
    handler = object.__new__(MockUpstreamHandler)

    assert handler._resolve_and_verify_path("escape.txt") is None


def _mock_identity_handler(path: str, writer: object) -> MockUpstreamHandler:
    """Build a response handler with the HTTP transport methods stubbed."""
    handler = object.__new__(MockUpstreamHandler)
    handler.path = f"/{path}"
    handler.wfile = writer
    handler.send_response = lambda _status: None
    handler.send_header = lambda *_args: None
    handler.end_headers = lambda: None
    handler.send_error = lambda *_args: None
    return handler


def test_upstream_mock_returns_corpus_bytes_without_sanitizing_nul(
    tmp_path, monkeypatch
):
    """Corpus response bodies retain embedded NUL bytes byte-for-byte."""
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir()
    body = b"before\x00after\x00"
    (corpus_dir / "raw.bin").write_bytes(body)
    monkeypatch.setenv("CORPUS_DIR", str(corpus_dir))

    handler = _mock_identity_handler("raw.bin", io.BytesIO())
    handler.do_GET()

    assert handler.wfile.getvalue() == body


class _CountingWriter:
    """Record response size and edge bytes without retaining a large body."""

    def __init__(self):
        self.total = 0
        self.first = b""
        self.last = b""

    def write(self, data: bytes) -> int:
        if not self.total:
            self.first = data[:8]
        self.total += len(data)
        self.last = data[-8:]
        return len(data)


def test_upstream_mock_does_not_truncate_large_corpus_response(
    tmp_path, monkeypatch
):
    """Responses larger than the former 128 MiB cap are sent in full."""
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir()
    body_size = 128 * 1024 * 1024 + 1
    large_file = corpus_dir / "large.bin"
    with large_file.open("wb") as handle:
        handle.truncate(body_size)
    monkeypatch.setenv("CORPUS_DIR", str(corpus_dir))
    writer = _CountingWriter()

    handler = _mock_identity_handler("large.bin", writer)
    handler.do_GET()

    assert writer.total == body_size
    assert writer.first == b"\x00" * 8
    assert writer.last == b"\x00" * 8


@pytest.mark.parametrize(
    ("content_encoding", "wbits"),
    [("gzip", zlib.MAX_WBITS | 16), ("deflate", zlib.MAX_WBITS)],
)
def test_upstream_mock_streams_compression_in_bounded_chunks(
    content_encoding, wbits
):
    """Compressed streaming fixtures must not inflate in one giant burst."""
    handler = object.__new__(MockUpstreamHandler)
    handler.wfile = io.BytesIO()
    handler._send_common_headers = lambda _encoding: None
    handler.send_header = lambda *_args: None
    handler.end_headers = lambda: None
    body = b"<p>highly compressible benchmark content</p>\n" * 32_768

    handler._send_chunked_response(body, content_encoding)

    wire = handler.wfile.getvalue()
    chunks = []
    offset = 0
    while True:
        line_end = wire.index(b"\r\n", offset)
        size = int(wire[offset:line_end], 16)
        offset = line_end + 2
        if size == 0:
            break
        chunks.append(wire[offset:offset + size])
        offset += size + 2

    decompressor = zlib.decompressobj(wbits)
    decompressed_chunks = [decompressor.decompress(chunk) for chunk in chunks]
    decompressed_chunks.append(decompressor.flush())

    assert len(chunks) > 1
    assert max(map(len, decompressed_chunks)) <= 16 * 1024
    assert b"".join(decompressed_chunks) == body


def test_upstream_mock_streams_brotli_in_bounded_chunks():
    """Brotli benchmark streams must bound each decompression burst."""
    brotli = pytest.importorskip("brotli")
    body = b"<p>highly compressible benchmark content</p>\n" * 32_768
    chunks = MockUpstreamHandler._iter_chunked_body(body, "br")
    decompressor = brotli.Decompressor()
    decompressed_chunks = [decompressor.process(chunk) for chunk in chunks]

    assert len(chunks) > 1
    assert max(map(len, decompressed_chunks)) <= 16 * 1024
    assert b"".join(decompressed_chunks) == body
    assert decompressor.is_finished()

# Canonical allowlist for bash binary paths (Rule 33: CLI-derived executables
# must match a fixed canonical allowlist before subprocess use).
_BASH_ALLOWLIST = {
    "/bin/bash",
    "/usr/bin/bash",
    "/usr/local/bin/bash",
    "/opt/homebrew/bin/bash",
}

_resolved_bash = shutil.which("bash")
if _resolved_bash and Path(_resolved_bash).resolve().as_posix() in _BASH_ALLOWLIST:
    BASH_BIN = _resolved_bash
elif Path("/bin/bash").exists():
    BASH_BIN = "/bin/bash"
else:
    BASH_BIN = None  # Tests requiring bash will be skipped

WORKDIR_RE = re.compile(r"Workdir: (?P<path>\S+)")

requires_bash = pytest.mark.skipif(
    BASH_BIN is None,
    reason="bash not found in canonical allowlist",
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_schema():
    """Load and return the parsed metrics-schema.json."""
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        return json.load(f)


def _build_valid_mock_report():
    """Build a valid mock module_benchmark report conforming to the schema."""
    return {
        "module_benchmark": {
            "version": "1.0.0",
            "timestamp": "2026-07-01T12:00:00Z",
            "git_commit": "0123456789abcdef0123456789abcdef01234567",
            "platform": "darwin-arm64",
            "load_generator": "hey",
            "scenarios": [
                {
                    "name": "plain-small",
                    "scenario_config": "explicit-defaults",
                    "compression": "none",
                    "transfer_encoding": "identity",
                    "concurrency": 10,
                    "status": "completed",
                    "metrics": {
                        "rps": 1500.0,
                        "throughput_mbytes_per_sec": 12.5,
                        "latency_p50_ms": 2.1,
                        "latency_p95_ms": 5.3,
                        "latency_p99_ms": 8.7,
                        "ttfb_p50_ms": 1.5,
                        "ttfb_p95_ms": 3.2,
                        "ttlb_p50_ms": 2.1,
                        "worker_rss_mb": 24.5,
                        "streaming_ratio": 0.0,
                        "fullbuffer_ratio": 1.0,
                        "fallback_rate": 0.0,
                    },
                },
                {
                    "name": "chunked-medium",
                    "scenario_config": "explicit-defaults",
                    "compression": "none",
                    "transfer_encoding": "chunked",
                    "concurrency": 10,
                    "status": "completed",
                    "metrics": {
                        "rps": 1200.0,
                        "throughput_mbytes_per_sec": 10.0,
                        "latency_p50_ms": 3.0,
                        "latency_p95_ms": 7.1,
                        "latency_p99_ms": 12.0,
                        "ttfb_p50_ms": 2.0,
                        "ttfb_p95_ms": 4.5,
                        "ttlb_p50_ms": 3.0,
                        "worker_rss_mb": 28.0,
                        "streaming_ratio": 0.0,
                        "fullbuffer_ratio": 1.0,
                        "fallback_rate": 0.0,
                    },
                },
                {
                    "name": "gzip-large",
                    "scenario_config": "explicit-defaults",
                    "compression": "gzip",
                    "transfer_encoding": "identity",
                    "concurrency": 10,
                    "status": "completed",
                    "metrics": {
                        "rps": 800.0,
                        "throughput_mbytes_per_sec": 6.0,
                        "latency_p50_ms": 5.5,
                        "latency_p95_ms": 12.0,
                        "latency_p99_ms": 20.0,
                        "ttfb_p50_ms": None,
                        "ttfb_p95_ms": None,
                        "ttlb_p50_ms": 5.5,
                        "worker_rss_mb": 45.0,
                        "streaming_ratio": 0.0,
                        "fullbuffer_ratio": 1.0,
                        "fallback_rate": 0.0,
                    },
                },
                {
                    "name": "large-body",
                    "scenario_config": "explicit-defaults",
                    "compression": "none",
                    "transfer_encoding": "identity",
                    "concurrency": 5,
                    "status": "completed",
                    "metrics": {
                        "rps": 200.0,
                        "throughput_mbytes_per_sec": 50.0,
                        "latency_p50_ms": 25.0,
                        "latency_p95_ms": 40.0,
                        "latency_p99_ms": 55.0,
                        "ttfb_p50_ms": 20.0,
                        "ttfb_p95_ms": 35.0,
                        "ttlb_p50_ms": 25.0,
                        "worker_rss_mb": 120.0,
                        "streaming_ratio": 0.0,
                        "fullbuffer_ratio": 1.0,
                        "fallback_rate": 0.0,
                    },
                },
                {
                    "name": "streaming-first",
                    "scenario_config": "explicit-streaming",
                    "compression": "none",
                    "transfer_encoding": "chunked",
                    "concurrency": 20,
                    "status": "completed",
                    "metrics": {
                        "rps": 900.0,
                        "throughput_mbytes_per_sec": 8.0,
                        "latency_p50_ms": 4.0,
                        "latency_p95_ms": 9.0,
                        "latency_p99_ms": 15.0,
                        "ttfb_p50_ms": 1.2,
                        "ttfb_p95_ms": 2.8,
                        "ttlb_p50_ms": 4.0,
                        "worker_rss_mb": 32.0,
                        "streaming_ratio": 0.95,
                        "fullbuffer_ratio": 0.05,
                        "fallback_rate": 0.02,
                    },
                },
            ],
            "memory_slope": {
                "rss_per_input_mb": 1.5,
                "r_squared": 0.92,
            },
        }
    }


def _extract_workdir(stderr: bytes) -> Path:
    """Return the benchmark workdir reported by the harness."""
    match = WORKDIR_RE.search(stderr.decode(errors="replace"))
    assert match is not None, "benchmark stderr did not include Workdir"
    return Path(match.group("path"))


# ---------------------------------------------------------------------------
# 1. Schema well-formedness tests
# ---------------------------------------------------------------------------


class TestSchemaWellFormedness:
    """Validate that perf/metrics-schema.json module_benchmark section is well-formed."""

    def test_schema_file_exists_and_parses(self):
        """Schema file exists and contains valid JSON."""
        assert SCHEMA_PATH.exists(), f"Missing schema file: {SCHEMA_PATH}"
        schema = _load_schema()
        assert isinstance(schema, dict)

    def test_module_benchmark_section_present(self):
        """Schema contains the module_benchmark top-level section."""
        schema = _load_schema()
        assert "module_benchmark" in schema, "Missing 'module_benchmark' key in schema"

    def test_module_benchmark_has_required_fields(self):
        """module_benchmark section has description, version, and report_schema."""
        mb = _load_schema()["module_benchmark"]
        assert "description" in mb
        assert "version" in mb
        assert "report_schema" in mb

    def test_report_schema_is_valid_object_type(self):
        """report_schema declares type=object with required and properties."""
        rs = _load_schema()["module_benchmark"]["report_schema"]
        assert rs.get("type") == "object"
        assert "required" in rs
        assert "properties" in rs
        assert "module_benchmark" in rs["required"]

    def _assert_object_has_required_fields(self, schema_object, *fields):
        """Assert that a schema object is a valid object with the specified required fields."""
        assert schema_object.get("type") == "object"
        required_in_schema = schema_object.get("required", [])
        for field in fields:
            assert field in required_in_schema, f"Missing required field '{field}'"

    def test_report_schema_module_benchmark_properties(self):
        """module_benchmark properties include identity and evidence fields."""
        props = _load_schema()["module_benchmark"]["report_schema"]["properties"]["module_benchmark"]
        self._assert_object_has_required_fields(
            props, "version", "timestamp", "git_commit", "scenarios"
        )
        # memory_slope remains a declared property but is NOT required: no
        # benchmark generator emits the regression object today, so requiring
        # it would reject every checked-in baseline.  The property itself is
        # still validated when present.
        assert "memory_slope" in props.get("properties", {})

    def test_scenarios_schema_structure(self):
        """scenarios require the emitted configuration identity."""
        mb_props = _load_schema()["module_benchmark"]["report_schema"]["properties"]["module_benchmark"]
        scenarios = mb_props["properties"]["scenarios"]
        assert scenarios.get("type") == "array"
        items = scenarios.get("items", {})
        self._assert_object_has_required_fields(items, "name", "scenario_config", "status")

    def test_scenario_name_enum_values(self):
        """Scenario schema freezes all eight required scenario names."""
        mb_props = _load_schema()["module_benchmark"]["report_schema"]["properties"]["module_benchmark"]
        items = mb_props["properties"]["scenarios"]["items"]
        name_prop = items["properties"]["name"]
        expected_names = {
            "plain-small",
            "chunked-medium",
            "gzip-large",
            "large-body",
            "streaming-first",
            "gzip-streaming-first",
            "deflate-streaming-first",
            "brotli-streaming-first",
        }
        assert set(name_prop.get("enum", [])) == expected_names
        status_prop = items["properties"]["status"]
        assert set(status_prop["enum"]) == {"completed", "failed", "skipped"}
        assert "load_integrity" in items["properties"]
        assert "response_correctness" in items["properties"]

    def test_memory_slope_required_fields(self):
        """memory_slope requires rss_per_input_mb and r_squared."""
        mb_props = _load_schema()["module_benchmark"]["report_schema"]["properties"]["module_benchmark"]
        ms = mb_props["properties"]["memory_slope"]
        self._assert_object_has_required_fields(ms, "rss_per_input_mb", "r_squared")

    def test_metrics_properties_present(self):
        """scenario metrics object has expected numeric properties."""
        mb_props = _load_schema()["module_benchmark"]["report_schema"]["properties"]["module_benchmark"]
        items = mb_props["properties"]["scenarios"]["items"]
        metrics = items["properties"].get("metrics", {})
        assert metrics.get("type") == "object"
        props = metrics.get("properties", {})
        expected_metrics = [
            "rps", "throughput_mbytes_per_sec", "latency_p50_ms", "latency_p95_ms",
            "latency_p99_ms", "ttfb_p50_ms", "ttlb_p50_ms", "worker_rss_mb",
            "streaming_ratio", "fullbuffer_ratio", "fallback_rate",
        ]
        for m in expected_metrics:
            assert m in props, f"Missing metric property: {m}"


# ---------------------------------------------------------------------------
# 2. Graceful exit when NGINX_BIN is unset (Requirement 1.7)
# ---------------------------------------------------------------------------


@requires_bash
class TestGracefulExit:
    """Test that run_module_benchmark.sh exits with code 75 when NGINX_BIN is unset."""

    def test_exit_code_75_when_nginx_bin_unset(self):
        """Script exits with EX_TEMPFAIL (75) when NGINX_BIN is not set."""
        env = os.environ.copy()
        # Ensure NGINX_BIN is not set
        env.pop("NGINX_BIN", None)

        result = subprocess.run(
            [BASH_BIN, str(BENCHMARK_SCRIPT)],
            env=env,
            capture_output=True,
            timeout=10,
            check=False,
        )
        assert result.returncode == 75, (
            f"Expected exit code 75, got {result.returncode}. "
            f"stderr: {result.stderr.decode()}"
        )

    def test_skip_message_in_stderr(self):
        """Script emits SKIP_NOT_PRESENT message to stderr when NGINX_BIN unset."""
        env = os.environ.copy()
        env.pop("NGINX_BIN", None)

        result = subprocess.run(
            [BASH_BIN, str(BENCHMARK_SCRIPT)],
            env=env,
            capture_output=True,
            timeout=10,
            check=False,
        )
        stderr = result.stderr.decode()
        assert "SKIP_NOT_PRESENT" in stderr, (
            f"Expected 'SKIP_NOT_PRESENT' in stderr, got: {stderr}"
        )


# ---------------------------------------------------------------------------
# 3. JSON report structure matches schema (mock report validation)
# ---------------------------------------------------------------------------


class TestReportSchemaConformance:
    """Validate mock reports against the module_benchmark schema structure."""

    def test_module_validation_requires_emitted_scenario_config(self):
        """The runtime validator must reject the removed profile-only shape."""
        report = _build_valid_mock_report()
        del report["module_benchmark"]["scenarios"][0]["scenario_config"]

        errors = validate_module_benchmark(report)

        assert any("scenario_config" in error for error in errors)

    def test_module_validation_accepts_legacy_091_profile(self):
        """The retained 0.9.1 profile contract passes only with legacy provenance."""
        from tools.perf.report_schema import _validate_module_scenarios

        legacy_scenario = {
            "name": "plain-small",
            "profile": "streaming_first",
            "compression": "none",
            "transfer_encoding": "identity",
            "concurrency": 10,
            "status": "completed",
            "metrics": {},
        }

        legacy_errors: list = []
        _validate_module_scenarios([dict(legacy_scenario)], legacy_errors, legacy=True)
        assert not any("scenario_config" in e for e in legacy_errors)

        modern_errors: list = []
        _validate_module_scenarios([dict(legacy_scenario)], modern_errors, legacy=False)
        assert any("scenario_config" in e for e in modern_errors)

    def _get_schema_props(self):
        """Return the module_benchmark properties from the schema."""
        return _load_schema()["module_benchmark"]["report_schema"]["properties"]["module_benchmark"]

    def test_valid_report_has_required_top_keys(self):
        """A valid mock report contains all required top-level keys."""
        report = _build_valid_mock_report()
        mb = report["module_benchmark"]
        schema_props = self._get_schema_props()
        required = schema_props["required"]
        for key in required:
            assert key in mb, f"Missing required key: {key}"

    def test_valid_report_scenarios_count(self):
        """Report contains exactly 5 scenarios matching the spec."""
        report = _build_valid_mock_report()
        scenarios = report["module_benchmark"]["scenarios"]
        assert len(scenarios) == 5

    def test_valid_report_scenario_names(self):
        """All scenario names match the schema enum."""
        report = _build_valid_mock_report()
        schema_props = self._get_schema_props()
        valid_names = set(
            schema_props["properties"]["scenarios"]["items"]["properties"]["name"]["enum"]
        )
        for scenario in report["module_benchmark"]["scenarios"]:
            assert scenario["name"] in valid_names, (
                f"Invalid scenario name: {scenario['name']}"
            )

    def test_valid_report_scenario_status_values(self):
        """All scenario status values are in the schema enum."""
        report = _build_valid_mock_report()
        schema_props = self._get_schema_props()
        valid_statuses = set(
            schema_props["properties"]["scenarios"]["items"]["properties"]["status"]["enum"]
        )
        for scenario in report["module_benchmark"]["scenarios"]:
            assert scenario["status"] in valid_statuses

    def test_valid_report_metrics_non_negative(self):
        """All numeric metrics are non-negative (where minimum=0 in schema)."""
        report = _build_valid_mock_report()
        for scenario in report["module_benchmark"]["scenarios"]:
            metrics = scenario.get("metrics", {})
            for key, value in metrics.items():
                if value is None:
                    continue  # null is valid for ttfb fields
                if isinstance(value, (int, float)):
                    assert value >= 0, (
                        f"Metric {key} in {scenario['name']} is negative: {value}"
                    )

    def test_valid_report_ratios_bounded(self):
        """streaming_ratio, fullbuffer_ratio, fallback_rate are in [0, 1]."""
        report = _build_valid_mock_report()
        ratio_fields = ["streaming_ratio", "fullbuffer_ratio", "fallback_rate"]
        for scenario in report["module_benchmark"]["scenarios"]:
            metrics = scenario.get("metrics", {})
            for field in ratio_fields:
                if field in metrics:
                    val = metrics[field]
                    assert 0.0 <= val <= 1.0, (
                        f"{field} in {scenario['name']} out of range: {val}"
                    )

    def test_valid_report_memory_slope_structure(self):
        """memory_slope has required fields with valid types."""
        report = _build_valid_mock_report()
        ms = report["module_benchmark"]["memory_slope"]
        assert "rss_per_input_mb" in ms
        assert "r_squared" in ms
        assert isinstance(ms["rss_per_input_mb"], (int, float))
        assert isinstance(ms["r_squared"], (int, float))
        assert 0.0 <= ms["r_squared"] <= 1.0

    def test_memory_slope_rejects_non_dict_value(self):
        """memory_slope must be a dict when present."""
        report = _build_valid_mock_report()
        report["module_benchmark"]["memory_slope"] = "invalid"

        errors = validate_module_benchmark(report)

        assert "memory_slope must be a dict" in errors

    def test_memory_slope_optional_in_runtime_validator(self):
        """A baseline without memory_slope passes the runtime validator.

        No benchmark generator emits the regression object today, so
        requiring it would reject every checked-in baseline.  The schema
        JSON already lists it as optional; the runtime validator must
        agree.
        """
        report = _build_valid_mock_report()
        del report["module_benchmark"]["memory_slope"]

        errors = validate_module_benchmark(report)

        assert errors == []

    def test_valid_report_ttfb_nullable(self):
        """ttfb_p50_ms and ttfb_p95_ms accept null values per schema."""
        report = _build_valid_mock_report()
        # gzip-large scenario has null ttfb values
        gzip_scenario = next(
            s for s in report["module_benchmark"]["scenarios"]
            if s["name"] == "gzip-large"
        )
        metrics = gzip_scenario["metrics"]
        assert metrics["ttfb_p50_ms"] is None
        assert metrics["ttfb_p95_ms"] is None

    def test_valid_report_concurrency_positive(self):
        """concurrency values are positive integers."""
        report = _build_valid_mock_report()
        for scenario in report["module_benchmark"]["scenarios"]:
            conc = scenario.get("concurrency")
            if conc is not None:
                assert isinstance(conc, int)
                assert conc >= 1

    def test_skipped_scenario_report_structure(self):
        """A skipped scenario has status=skipped and optional reason field."""
        report = _build_valid_mock_report()
        # Modify one scenario to be skipped
        report["module_benchmark"]["scenarios"][0] = {
            "name": "plain-small",
            "status": "skipped",
            "reason": "fixture not available",
        }
        scenario = report["module_benchmark"]["scenarios"][0]
        assert scenario["status"] == "skipped"
        assert "reason" in scenario

    def test_report_json_serializable(self):
        """The mock report can be serialized to JSON and parsed back identically."""
        report = _build_valid_mock_report()
        serialized = json.dumps(report, indent=2)
        parsed = json.loads(serialized)
        assert parsed == report

    def test_load_generator_enum(self):
        """load_generator field accepts only enum values from schema."""
        schema_props = self._get_schema_props()
        lg_prop = schema_props["properties"].get("load_generator", {})
        valid_generators = set(lg_prop.get("enum", []))
        assert "hey" in valid_generators
        assert "ab" in valid_generators

        report = _build_valid_mock_report()
        assert report["module_benchmark"]["load_generator"] in valid_generators

    def test_scenario_config_enum_values(self):
        """scenario_config carries benchmark-only configuration identity."""
        self._assert_schema_enum_values(
            "scenario_config",
            "explicit-defaults",
            "explicit-streaming",
            "explicit-strict-cache",
        )

    def test_compression_enum_values(self):
        """compression field enum covers all valid types."""
        self._assert_schema_enum_values(
            "compression", "none", "gzip", "deflate", "brotli"
        )

    def _assert_schema_enum_values(self, prop_name, *expected_values):
        schema_props = self._get_schema_props()
        items = schema_props["properties"]["scenarios"]["items"]
        prop = items["properties"].get(prop_name, {})
        valid_values = set(prop.get("enum", []))
        assert valid_values == set(expected_values)

# ---------------------------------------------------------------------------
# 4. Port cleanup on EXIT/INT/TERM signals (Requirement 1.5)
# ---------------------------------------------------------------------------


def _port_in_use(port: int) -> bool:
    """Check whether a port is currently bound on 127.0.0.1."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.settimeout(0.5)
        s.connect(("127.0.0.1", port))
        s.close()
        return True
    except OSError:
        return False
    finally:
        s.close()


def _wait_for_port(port: int, timeout: float = 5.0) -> bool:
    """Wait until a port becomes available (in use) on 127.0.0.1."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _port_in_use(port):
            return True
        time.sleep(0.1)
    return False


def _wait_for_port_free(port: int, timeout: float = 5.0) -> bool:
    """Wait until a port is no longer in use on 127.0.0.1."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not _port_in_use(port):
            return True
        time.sleep(0.1)
    return False


@requires_bash
@pytest.mark.skipif(
    importlib.util.find_spec("brotli") is None,
    reason="requirements-perf.txt is required for the live benchmark process",
)
class TestPortCleanupOnSignals:
    """Test trap-based cleanup kills spawned processes and removes temp files.

    The benchmark harness registers traps on EXIT/INT/TERM to:
    - Kill the upstream mock (python3 http.server on port 19100)
    - Kill NGINX (on port 19101)
    - Remove the PID file
    - Remove the temp working directory

    These tests start the harness with a stub NGINX binary, wait for the
    upstream mock to start, then send signals and verify cleanup.
    """

    def _create_stub_nginx(self, tmpdir: Path) -> Path:
        """Create a stub NGINX binary that listens on a port but does nothing.

        The stub starts a Python HTTP server on the expected NGINX port (19101)
        and waits. This simulates NGINX being up so we can test signal cleanup.
        """
        stub = tmpdir / "nginx_stub.sh"
        stub.write_text(
            '#!/usr/bin/env bash\n'
            '# Stub NGINX binary for signal cleanup tests\n'
            '# Ignores all arguments except -t (config test)\n'
            'for arg in "$@"; do\n'
            '  if [[ "$arg" == "-t" ]]; then\n'
            '    exit 0\n'
            '  fi\n'
            'done\n'
            '# Start a simple listener on port 19101 to simulate NGINX\n'
            'python3 -m http.server 19101 --bind 127.0.0.1 &\n'
            'CHILD=$!\n'
            'trap "kill $CHILD 2>/dev/null; exit 0" EXIT INT TERM\n'
            'wait $CHILD\n'
        )
        stub.chmod(0o755)
        return stub

    def test_cleanup_on_sigterm(self):
        """SIGTERM triggers cleanup: upstream mock killed, ports freed."""
        with tempfile.TemporaryDirectory() as tmpdir:
            proc = self._spawn_benchmark_process(tmpdir)
            try:
                self._verify_sigterm_cleanup(proc)
            finally:
                # Safety: ensure process group is killed
                with contextlib.suppress(OSError):
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                proc.wait(timeout=5)

    def _verify_sigterm_cleanup(self, proc):
        # Wait for upstream mock to start (port 19100)
        upstream_ready = _wait_for_port(19100, timeout=10.0)
        if not upstream_ready:
            # Script may have failed early; check returncode
            proc.poll()
            if proc.returncode is not None:
                    stderr = proc.stderr.read() if proc.stderr else b""
                    raise AssertionError(
                        "benchmark harness exited before upstream "
                        f"readiness; stderr: {stderr.decode(errors='replace')}"
                    )
            # Give it a bit more time
            time.sleep(1.0)

        # Send SIGTERM to the process group
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)

        # Wait for process to terminate
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            # Force kill if stuck
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            proc.wait(timeout=5)

        # Verify cleanup: port 19100 (upstream) should be freed
        port_freed = _wait_for_port_free(19100, timeout=5.0)
        assert port_freed, (
            "Port 19100 still in use after SIGTERM — upstream mock not cleaned up"
        )

    def test_cleanup_on_sigint(self):
        """SIGINT triggers cleanup: upstream mock killed, ports freed."""
        with tempfile.TemporaryDirectory() as tmpdir:
            proc = self._spawn_benchmark_process(tmpdir)
            try:
                self._verify_sigint_cleanup(proc)
            finally:
                with contextlib.suppress(OSError):
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                proc.wait(timeout=5)

    def _verify_sigint_cleanup(self, proc):
        # Wait for upstream mock to start
        upstream_ready = _wait_for_port(19100, timeout=10.0)
        if not upstream_ready:
            proc.poll()
            if proc.returncode is not None:
                    stderr = proc.stderr.read() if proc.stderr else b""
                    raise AssertionError(
                        "benchmark harness exited before upstream "
                        f"readiness; stderr: {stderr.decode(errors='replace')}"
                    )
            time.sleep(1.0)

        # Send SIGINT to the process group
        os.killpg(os.getpgid(proc.pid), signal.SIGINT)

        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            proc.wait(timeout=5)

        # Verify port 19100 is freed
        port_freed = _wait_for_port_free(19100, timeout=5.0)
        assert port_freed, (
            "Port 19100 still in use after SIGINT — upstream mock not cleaned up"
        )

    def test_pid_file_removed_on_exit(self):
        """PID file is removed after script exits (normal or signal)."""
        env = os.environ.copy()
        # With NGINX_BIN unset, script exits with 75 immediately — verify
        # that for the early-exit path no PID file is left behind.
        env.pop("NGINX_BIN", None)

        result = subprocess.run(
            [BASH_BIN, str(BENCHMARK_SCRIPT)],
            env=env,
            capture_output=True,
            timeout=10,
            check=False,
        )
        assert result.returncode == 75

        assert "Workdir:" not in result.stderr.decode(errors="replace")

    def test_trap_declaration_in_script(self):
        """Verify the script registers cleanup for exactly EXIT, INT, and TERM."""
        script_content = BENCHMARK_SCRIPT.read_text(encoding="utf-8")
        match = re.search(
            r"^trap[ \t]+cleanup[ \t]+(EXIT|INT|TERM)([ \t]+(EXIT|INT|TERM)){2}[ \t]*$",
            script_content,
            re.M,
        )
        assert match is not None, (
            "Script must declare a single trap line registering cleanup for EXIT, INT, and TERM"
        )
        signals = set(match.group(0).split()[2:])
        assert signals == {"EXIT", "INT", "TERM"}, (
            f"trap must register exactly EXIT/INT/TERM, got {sorted(signals)}"
        )

    def test_cleanup_removes_temp_directory(self):
        """Temp working directory is removed during cleanup."""
        with tempfile.TemporaryDirectory() as tmpdir:
            proc = self._spawn_benchmark_process(tmpdir)
            try:
                self._verify_temp_dir_cleanup(proc)
            finally:
                with contextlib.suppress(OSError):
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                proc.wait(timeout=5)

    def _verify_temp_dir_cleanup(self, proc):
        # Wait for upstream mock to start
        upstream_ready = _wait_for_port(19100, timeout=10.0)
        if not upstream_ready:
            proc.poll()
            if proc.returncode is not None:
                stderr = proc.stderr.read() if proc.stderr else b""
                raise AssertionError(
                    "benchmark harness exited before upstream "
                    f"readiness; stderr: {stderr.decode(errors='replace')}"
                )
            time.sleep(1.0)

        # Send SIGTERM
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)

        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            proc.wait(timeout=5)

        stderr = proc.stderr.read() if proc.stderr else b""
        workdir = _extract_workdir(stderr)
        # Give filesystem a moment to catch up
        time.sleep(0.2)
        assert not workdir.exists(), (
            f"Temp directory still exists after cleanup: {workdir}"
        )

    def _spawn_benchmark_process(self, tmpdir):
        """
        Start a benchmark subprocess configured to run the plain-small scenario with a temporary stub server.

        Parameters:
            tmpdir (str or os.PathLike): Directory used for temporary benchmark files.

        Returns:
            subprocess.Popen: The running benchmark process with captured standard output and error streams.
        """
        tmpdir_path = Path(tmpdir)
        stub = self._create_stub_nginx(tmpdir_path)
        env = os.environ.copy()
        env["NGINX_BIN"] = str(stub)
        env.pop("MODULE_SO", None)
        # The harness resolves every helper against its trusted-root allowlist
        # and fails closed when PATH resolves python3 (or another helper) to a
        # user-writable location such as a conda Caskroom bin directory.  A
        # developer shell can order such directories ahead of the system roots,
        # which would make these lifecycle tests depend on ambient PATH luck.
        # The behaviour under test here is trap-driven cleanup, not host PATH
        # auditing, so pin the standard system directories ahead of the
        # inherited PATH — the same resolution CI gets on its clean runners.
        trusted_paths = [
            "/usr/local/bin",
            "/usr/bin",
            "/bin",
            "/usr/sbin",
            "/sbin",
        ]
        inherited_path = env.get("PATH", "")
        if inherited_path:
            trusted_paths.extend(
                entry for entry in inherited_path.split(os.pathsep) if entry
            )
        env["PATH"] = os.pathsep.join(trusted_paths)
        return subprocess.Popen(
            [
                BASH_BIN,
                str(BENCHMARK_SCRIPT),
                "--iterations",
                "1",
                "--scenario",
                "plain-small",
            ],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            preexec_fn=os.setsid,
        )


class TestNginxConfigGeneration:
    """Validate NGINX configurations generated by run_module_benchmark.sh."""

    def test_preflight_allows_missing_rss_for_lifecycle_tests(self):
        """Missing RSS support must not block benchmark lifecycle cleanup."""
        script_content = BENCHMARK_SCRIPT.read_text(encoding="utf-8")

        assert "required_commands=(" in script_content
        assert 'command -v "$name"' in script_content
        assert "resolve_tool" in script_content
        assert "/opt/hostedtoolcache" in script_content
        assert "RESOLVED_PS" in script_content
        assert "RSS_SUPPORTED=1" in script_content
        assert "RSS_SUPPORTED=0" in script_content
        assert "memory evidence will fail closed" in script_content
        assert '"$RESOLVED_PS" -o rss= -p "$$"' in script_content

    def test_trusted_roots_cover_ubuntu_rust_coreutils(self):
        """Ubuntu 25.10+ rust-coreutils targets must resolve inside a trusted root."""
        script_content = BENCHMARK_SCRIPT.read_text(encoding="utf-8")

        # ubuntu-26.04 runners ship coreutils as rust-coreutils, so every
        # coreutils-derived helper (mktemp, rm, ...) resolves to the
        # dpkg-owned binary directory below instead of /usr/bin.  Both
        # allowlists must include it or tool resolution fails closed on
        # those runners with "not from a trusted location".
        assert "/usr/lib/cargo/bin/coreutils" in script_content
        assert "/usr/lib/cargo/bin/coreutils" in _TRUSTED_TOOL_ROOTS

    def test_preflight_requires_pinned_python_brotli(self):
        """The blocking chunked Brotli scenario must fail before serving requests."""
        script_content = BENCHMARK_SCRIPT.read_text(encoding="utf-8")
        requirements = (REPO_ROOT / "requirements-perf.txt").read_text(
            encoding="utf-8"
        )
        brotli_version = next(
            line.strip().split("==", 1)[1]
            for line in requirements.splitlines()
            if line.strip().lower().startswith("brotli==")
        )

        assert (
            'if [[ -z "$SCENARIO" || "$SCENARIO" == "brotli-streaming-first" ]]; then'
            in script_content
        )
        assert "import brotli; print(brotli.__version__)" in script_content
        assert "requirements-perf.txt" in script_content
        assert f'"$BROTLI_VERSION" != "{brotli_version}"' in script_content
        assert f"Python Brotli version must be {brotli_version}" in script_content

    def test_generated_config_directives(self):
        """Verify generated config has correct directives, no legacy ones, and no local mime.types."""
        assert BENCHMARK_SCRIPT.exists(), "Benchmark script not found"
        script_content = BENCHMARK_SCRIPT.read_text(encoding="utf-8")

        # 1. Verification of V2 markdown_limits config vs deprecated markdown_max_size
        assert "markdown_limits" in script_content, "Config V2 'markdown_limits' directive is missing from benchmark script"
        assert "markdown_max_size" not in script_content, "Found legacy 'markdown_max_size' directive inside benchmark script"

        # 2. Verification of local mime.types removal and static types block addition
        assert "include       mime.types;" not in script_content, "Relative 'include mime.types;' should not be used in benchmark config"
        assert "types {" in script_content, "Explicit 'types' definition block is missing from benchmark config"
        assert "markdown_streaming force;" in script_content, (
            "streaming_first benchmark config should explicitly enable streaming"
        )
        assert (
            '    balanced)\n'
            '      # Leave engine selection unset so this profile exercises the product\n'
            '      # default: bounded full-buffer conversion.  Explicit `auto` is reserved\n'
            '      # for scenarios that intentionally measure the streaming preference.\n'
            '      profile_directives=""'
        ) in script_content, (
            "balanced benchmark config must exercise the full-buffer product default"
        )
        assert "markdown_streaming_zero_copy" not in script_content, (
            "zero-copy must remain an internal implementation choice"
        )
        assert '"$NGINX_BIN" -t -c "$conf_path" -p "$NGINX_WORKDIR"' in script_content, (
            "generated benchmark nginx.conf should be validated with nginx -t"
        )

    def test_streaming_first_uses_nonfallback_streaming_fixture(self):
        """The streaming-path evidence scenario must not force capability fallback."""
        script_content = BENCHMARK_SCRIPT.read_text(encoding="utf-8")

        assert (
            '"streaming-first|large/large-1mb.html|'
            'streaming_first|none|chunked|20"'
        ) in script_content
        assert (
            '"streaming-first|complex/documentation.html|' not in script_content
        )

        fixture = REPO_ROOT / "tests" / "corpus" / "large" / "large-1mb.html"
        metadata = json.loads(fixture.with_suffix(".meta.json").read_text())
        assert fixture.stat().st_size >= 1_000_000
        assert metadata["streaming_notes"]["expected_fallback"] is False

    def test_streaming_first_uses_real_upstream_streaming_transport(self):
        """Benchmark transport must preserve incremental upstream chunks."""
        script_content = BENCHMARK_SCRIPT.read_text(encoding="utf-8")

        assert "proxy_http_version 1.1;" in script_content
        assert "proxy_buffering off;" in script_content
        assert 'proxy_set_header Connection \\"\\";' in script_content

    def test_scenario_results_are_collected_as_json_lines(self):
        """Scenario JSON must not be split by delimiters that appear inside nested objects."""
        assert BENCHMARK_SCRIPT.exists(), "Benchmark script not found"
        script_content = BENCHMARK_SCRIPT.read_text(encoding="utf-8")

        assert "scenario-results.jsonl" in script_content
        assert 'split("},{")' not in script_content

    def test_gate_fallback_rate_uses_precommit_failopen(self):
        """The hard fallback gate tracks fail-open events, not capability fallbacks."""
        assert BENCHMARK_SCRIPT.exists(), "Benchmark script not found"

        validation = (
            REPO_ROOT / "tools" / "perf" / "benchmark_validation.py"
        ).read_text(encoding="utf-8")
        assert 'streaming.get("precommit_failopen_total")' in validation
        assert "failopen_total / requests_total" in validation
        assert '"streaming_fallback_total": streaming.get' in validation

    def test_probe_copy_replaces_retained_links_before_copying(self):
        """A retained probe set shares payloads through links; never write through one."""
        assert BENCHMARK_SCRIPT.exists(), "Benchmark script not found"
        script_content = BENCHMARK_SCRIPT.read_text(encoding="utf-8")

        copy_call = script_content.index(
            '"$RESOLVED_CP" -R "$PROBE_DIR/." "$PROBE_OUTPUT_DIR/"'
        )
        block_start = script_content.index(
            'PROBE_OUTPUT_DIR="${OUTPUT_PATH%.json}-probes"'
        )
        guard_block = script_content[block_start:copy_call]
        assert '[[ -L "${PROBE_OUTPUT_DIR}" ]]' in guard_block, (
            "a symlinked probe directory must be rejected"
        )
        assert '"$RESOLVED_RM" -rf' not in guard_block, (
            "the retained directory must not be wiped recursively"
        )
        assert "*.body|*.headers|*.json)" in guard_block, (
            "only this tool's probe artifacts may be replaced"
        )
        assert "refusing to replace" in guard_block, (
            "an unexpected entry must stop the run instead of being deleted"
        )


@requires_bash
class TestProbeStagingBehaviour:
    """Run the staging block itself; source assertions cannot catch behaviour."""

    @staticmethod
    def _block() -> str:
        text = BENCHMARK_SCRIPT.read_text(encoding="utf-8")
        start = text.index("# Output report")
        end = text.index("\nfi\n", start) + len("\nfi\n")
        return text[start:end]

    @staticmethod
    def _run(tmp_path, hidden_name):
        probes = tmp_path / "probes"
        probes.mkdir()
        (probes / "plain-small.body").write_bytes(b"fresh")
        (probes / "plain-small.json").write_text("{}", encoding="utf-8")
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        dest = out_dir / "module-baseline-probes"
        dest.mkdir()
        (dest / hidden_name).write_bytes(b"stale")
        env = dict(os.environ)
        env.update(
            OUTPUT_PATH=str(out_dir / "module-baseline.json"),
            PROBE_DIR=str(probes),
            RESOLVED_MKDIR="mkdir",
            RESOLVED_RM="rm",
            RESOLVED_CP="cp",
            SYSTEM_DIRNAME="dirname",
        )
        script = f'log() {{ :; }}\n{TestProbeStagingBehaviour._block()}'
        result = subprocess.run(
            [BASH_BIN, "-c", script], env=env, check=False, capture_output=True, text=True
        )
        return result, dest, out_dir

    def test_hidden_unexpected_entry_is_refused(self, tmp_path):
        result, dest, out_dir = self._run(tmp_path, ".DS_Store")
        assert result.returncode == 1, result.stdout
        assert "refusing to replace" in result.stderr
        assert (dest / ".DS_Store").exists(), "the refused entry must survive"
        assert not (out_dir / "module-baseline.json").exists(), (
            "the report must not be written when staging refuses"
        )

    def test_hidden_artifact_entry_is_replaced(self, tmp_path):
        result, dest, out_dir = self._run(tmp_path, ".stale.body")
        assert result.returncode == 0, result.stderr
        assert not (dest / ".stale.body").exists(), "a stale artifact must go"
        assert (dest / "plain-small.body").read_bytes() == b"fresh"
        assert (out_dir / "module-baseline.json").exists()


@requires_bash
def test_module_benchmark_rejects_untrusted_hey_without_ab_fallback(tmp_path):
    """A shadowed hey must stop the benchmark even if ab is installed."""
    shadow = tmp_path / "hey"
    shadow.write_text("#!/bin/sh\nexit 99\n", encoding="utf-8")
    shadow.chmod(0o755)
    result = subprocess.run(
        [BASH_BIN, str(BENCHMARK_SCRIPT), "--scenario", "plain-small"],
        env={**os.environ, "PATH": f"{tmp_path}:/usr/bin:/bin:/usr/sbin:/sbin",
             "NGINX_BIN": BASH_BIN},
        capture_output=True, text=True, timeout=10, check=False,
    )
    assert result.returncode == 1
    assert "A trusted hey executable is required" in result.stderr
    assert "resolve_tool ab " not in BENCHMARK_SCRIPT.read_text(encoding="utf-8")
