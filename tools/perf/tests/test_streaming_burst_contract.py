"""Contract tests for native streaming smoke budget routing."""

from pathlib import Path
import subprocess

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
NATIVE_STREAMING_E2E = (
    REPO_ROOT / "tools" / "e2e" / "verify_chunked_streaming_native_e2e.sh"
)
MODULE_BENCHMARK = REPO_ROOT / "tools" / "perf" / "run_module_benchmark.sh"


def _location_block(source: str, location: str) -> str:
    marker = f"location {location} {{"
    assert marker in source, (
        f"location block {location!r} not found in NATIVE_STREAMING_E2E"
    )
    start = source.index(marker)
    terminator = "\n        }"
    assert terminator in source[start:], (
        f"location block {location!r} has no closing terminator "
        f"{terminator.strip()!r} in NATIVE_STREAMING_E2E"
    )
    end = source.index(terminator, start)
    return source[start:end]


def test_native_e2e_reserves_full_budget_for_conversion_routes():
    source = NATIVE_STREAMING_E2E.read_text(encoding="utf-8")

    for location in ("/streaming/", "/streaming-zero-copy/"):
        block = _location_block(source, location)
        assert "streaming_buffer=${MARKDOWN_MAX_SIZE}" in block
        assert "decompression_ratio=1000;" in block
        assert "streaming_buffer=256k" not in block

    bounded_block = _location_block(source, "/streaming-256k/")
    assert "streaming_buffer=256k" in bounded_block
    assert "decompression_ratio=1000;" in bounded_block


def test_native_e2e_covers_256k_continuous_compression_bursts():
    source = NATIVE_STREAMING_E2E.read_text(encoding="utf-8")

    assert "streaming_buffer=256k" in source
    assert "CONTINUOUS_BURST_TARGET" in source
    assert "continuous-burst-gzip" in source
    assert "continuous-burst-deflate" in source
    assert "Z_SYNC_FLUSH" not in source
    assert "precommit_failopen_total" in source
    assert "budget_exceeded_total" in source
    assert "decompression_streaming_total" in source
    assert "cmp -s" in source


def test_module_benchmark_declares_compression_ratio_budget():
    source = MODULE_BENCHMARK.read_text(encoding="utf-8")
    marker = "markdown_limits conversion_memory=64m parser_budget=64m"
    start = source.index(marker)
    end = source.index("$profile_directives", start)
    limits_block = source[start:end]

    assert "streaming_buffer=16m" in limits_block
    assert "decompression_ratio=2000" in limits_block


_COMPLETE_HEY_CSV = "0.5,200,0\n0.5,200,0.5\n"
_COMPLETE_HEY_LOG = "hey.csv 200 OK 25\n"


@pytest.mark.parametrize(
    ("rows", "last_log", "expected"),
    [
        (_COMPLETE_HEY_CSV, _COMPLETE_HEY_LOG, "2.00"),
        ("0.5,200,0\n", _COMPLETE_HEY_LOG, "request_count_mismatch"),
        ("0.5,200,0\n0.5,503,0.5\n", _COMPLETE_HEY_LOG, "non_2xx_responses_nonzero"),
        (_COMPLETE_HEY_CSV, "hey.csv 200 OK 24\n", "incomplete load responses"),
        (_COMPLETE_HEY_CSV, "hey.csv 200 - 25\n", "incomplete load responses"),
        (_COMPLETE_HEY_CSV, _COMPLETE_HEY_LOG * 2, "incomplete load responses"),
        (_COMPLETE_HEY_CSV, "other.csv 200 OK 25\n", "incomplete load responses"),
    ],
)
def test_native_hey_load_verifies_csv_before_reporting_rps(tmp_path, rows, last_log, expected):
    """A passing CSV cannot cover up missing or truncated server responses."""
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs/hey.log").write_text(_COMPLETE_HEY_LOG + last_log, encoding="utf-8")
    result = subprocess.run(
        [
            "bash", "-c", """
            set -eu
            WORKSPACE_ROOT="$1"
            source "$WORKSPACE_ROOT/tools/e2e/e2e_common.sh"
            RUNTIME="${2%/*}"
            curl() { echo 25; }
            e2e_hey_path() { echo fixture_hey; }
            fixture_hey() { printf 'response-time,status-code,offset\\n%s' "$CSV_ROWS"; }
            CSV_ROWS="$3"
            e2e_hey_rps http://127.0.0.1/markdown 2 1 "$2" 25
            """, "test-hey", str(REPO_ROOT), str(tmp_path / "hey.csv"), rows,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if expected == "2.00":
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == expected
    else:
        assert result.returncode != 0
        assert expected in result.stderr
        assert not result.stdout
