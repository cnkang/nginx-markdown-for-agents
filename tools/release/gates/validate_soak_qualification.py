#!/usr/bin/env python3
"""Short-soak qualification gate (generic release gate).

Proves the short-soak qualification contract for a release candidate:
a sustained soak at the manifest's concurrency against the manifest's
small/medium/large HTML corpus with zero errors, no crash/leak, no
monotonic worker-RSS growth after drain, and module-managed per-request
peak memory no greater than the scenario's effective conversion_memory.
The qualification record SHALL record duration, concurrency, RSS drain,
per-request memory, error rate, and latency.

Real mode (`--mode real`) runs the soak against a module-enabled NGINX
binary (NGINX_BIN / MODULE_SO environment) and writes the qualification
record. Verify mode (`--mode verify`) checks an existing record against
the manifest and an explicit candidate -- `--candidate-sha <sha>` or
`--git-head` -- without measuring or writing it, because an
`artifacts/release/<version>/` path holds whatever commit last wrote it.
It rejects skips. Fixture mode (`--mode fixture`) uses the same threshold
checks for tests and allows explicitly skipped fixtures.

Failure semantics are fail-closed: any missing field, stale candidate
SHA, below-threshold metric, blocking pending state, or missing
observation is an ERROR and exits 1. This gate never reads private
planning inputs; every threshold comes from the manifest.

Exit codes:
    0 - soak qualification passed (or justified skip with --allow-skip-soak)
    1 - any check failed
    2 - verify mode was called without --candidate-sha or --git-head
"""

from __future__ import annotations

import argparse
import errno
import grp
import http.client
import json
import math
import os
import pathlib
import pwd
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "tools"))

from lib.path_validation import (  # noqa: E402
    validate_filename_strict,
    validate_read_path,
    validate_write_path_within_root,
)
from lib.executable_validation import (  # noqa: E402
    resolve_approved_executable,
)
from release.gates.generate_soak_scenario_manifest import (  # noqa: E402
    converter_package_version,
)
DEFAULT_RELEASE_VERSION = converter_package_version()
DEFAULT_MANIFEST = (
    REPO_ROOT / "artifacts" / "release" / DEFAULT_RELEASE_VERSION
    / "short-soak-scenario-manifest.json"
)
DEFAULT_RECORD = (
    REPO_ROOT / "artifacts" / "release" / DEFAULT_RELEASE_VERSION
    / "soak-qualification-record.json"
)
RECORD_OUTPUT_ROOT = pathlib.Path("artifacts/release") / DEFAULT_RELEASE_VERSION
RECORD_OUTPUT_LABEL = "soak qualification record"
SOAK_RUNTIME_ROOT = REPO_ROOT / "build" / "soak-runtime"
SOAK_PORT = 19200
# Monotonic counter for raw hey chunk logs so repeated chunks (or
# colliding wall-clock timestamps) never overwrite each other.
_SOAK_LOG_COUNTER = 0
SOAK_SCENARIO_FILES = {
    "small": "small.html",
    "medium": "medium.html",
    "large": "large.html",
}
SOAK_METRICS_PATH = "/markdown-metrics"
METRICS_RESPONSE_MAX_BYTES = 64 * 1024
FLOAT_EPSILON = 1e-9
MIN_RSS_SAMPLES = 3

# `markdown_limits parser_budget` defaults to 32 MiB. One conversion of the 1
# MiB `large` soak fixture allocates about 41 MB, so the default rejects every
# request with ERROR_PARSE_BUDGET_EXCEEDED (error_code 11, category
# resource_limit) -- a limit the soak never set. 64 MiB clears the observed
# peak with room for allocator variation.
#
# This is independent of the manifest's conversion_memory ceilings: those are
# what the per-request peak is measured *against*, so a larger parser budget
# does not relax the evidence check.
# Measured full-buffer allocation for the 1 MiB fixture is ~41 MiB, so the
# default 32 MiB budget is what made the soak fail. 64 MiB leaves headroom for
# allocator variation rather than sitting just above the measurement.
SOAK_PARSER_BUDGET_BYTES = 64 * 1024 * 1024
PEAK_MEMORY_MISSING_ERROR = (
    "insufficient-data: module-managed per-request peak memory was not observed"
)

RECORD_SCHEMA_VERSION = "release.soak-qualification.v1"


class SoakQualificationValidationError(Exception):
    """Report qualification errors without terminating the host process."""


class SoakScenarioValidationError(SoakQualificationValidationError):
    """Report scenario-row errors without terminating real-mode aggregation."""


REQUIRED_RECORD_FIELDS = (
    "schema_version",
    "candidate_sha",
    "run_id",
    "duration_seconds",
    "concurrency",
    "per_scenario",
    "rss_time_series",
    "worker_rss_drain_delta_kb",
    "worker_rss_drain_samples",
    "monotonic_growth_after_drain",
    "module_managed_peak_observed",
    "per_request_peak_bytes",
    "status",
)

REQUIRED_SCENARIO_FIELDS = (
    "id",
    "completed_requests",
    "failed_requests",
    "error_rate",
    "p50_ms",
    "p99_ms",
    "rps",
)

CANDIDATE_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
PEAK_MEMORY_METRIC_RE = re.compile(
    r"^nginx_markdown_conversion_peak_memory_bytes\s+(?P<bytes>\d+)$",
    re.ASCII,
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _format_utc_timestamp(timestamp: float) -> str:
    return (
        datetime.fromtimestamp(timestamp, timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def load_json(path: str | pathlib.Path, label: str) -> dict:
    validated_path = validate_read_path(path, purpose=label)
    try:
        raw = json.loads(validated_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise SystemExit(f"ERROR: {label} unreadable: {exc}") from exc
    if not isinstance(raw, dict):
        raise SystemExit(f"ERROR: {label} top level must be an object")
    return raw


def _is_finite_duration(value: object) -> bool:
    """Reject non-numeric durations and integers too large for float math."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def load_manifest(manifest_path: str) -> dict:
    manifest = load_json(manifest_path, "soak manifest")
    required = {"schema_version", "candidate_sha", "duration_minutes", "concurrency"}
    missing = required - set(manifest)
    if missing:
        raise SystemExit(f"ERROR: soak manifest missing fields: {sorted(missing)}")
    if not isinstance(manifest["candidate_sha"], str) or not CANDIDATE_SHA_RE.match(
        manifest["candidate_sha"]
    ):
        raise SystemExit("ERROR: soak manifest candidate_sha must be 40 hex")
    if (
        not _is_finite_duration(manifest["duration_minutes"])
        or manifest["duration_minutes"] <= 0
        or not _is_finite_duration(manifest["duration_minutes"] * 60)
    ):
        raise SystemExit("ERROR: soak manifest duration_minutes must be positive")
    if manifest["duration_minutes"] * 60 < MIN_RSS_SAMPLES:
        raise SystemExit(
            "ERROR: soak manifest duration_minutes must allow at least "
            f"{MIN_RSS_SAMPLES} RSS samples"
        )
    if not isinstance(manifest["concurrency"], int) or manifest["concurrency"] <= 0:
        raise SystemExit("ERROR: soak manifest concurrency must be a positive integer")
    if not isinstance(manifest.get("corpus"), list) or not manifest["corpus"]:
        raise SystemExit("ERROR: soak manifest corpus must be a non-empty array")
    _validate_corpus_entries(manifest["corpus"])
    return manifest


def _validate_corpus_entries(entries: list[dict]) -> None:
    """Validate the fixed scenario IDs used by corpus files and URLs."""
    seen_ids = set()
    for entry in entries:
        if not isinstance(entry, dict) or "id" not in entry:
            raise SystemExit("ERROR: soak manifest corpus entries need an id")
        scenario_id = entry["id"]
        if (not isinstance(scenario_id, str)
                or scenario_id not in SOAK_SCENARIO_FILES):
            raise SystemExit(
                "ERROR: soak manifest corpus id must be one of "
                f"{sorted(SOAK_SCENARIO_FILES)}"
            )
        if scenario_id in seen_ids:
            raise SystemExit(
                f"ERROR: soak manifest corpus contains duplicate id {scenario_id!r}"
            )
        seen_ids.add(scenario_id)


def _validate_scalar(record: dict, name: str, expected: object) -> None:
    if record.get(name) != expected:
        raise SystemExit(
            f"ERROR: soak record {name}={record.get(name)!r} != expected {expected!r}"
        )


def _validate_record_scenarios(record: dict) -> None:
    scenarios = record["per_scenario"]
    if not isinstance(scenarios, list) or not scenarios:
        raise SystemExit("ERROR: missing-observation: per_scenario must be non-empty")
    for index, scenario in enumerate(scenarios):
        if not isinstance(scenario, dict):
            raise SystemExit(f"ERROR: malformed: per_scenario[{index}] not an object")
        scenario_missing = set(REQUIRED_SCENARIO_FIELDS) - set(scenario)
        if scenario_missing:
            raise SystemExit(
                "ERROR: missing-observation: scenario missing fields: "
                f"{sorted(scenario_missing)}"
            )


def _validate_record_rss_series(record: dict) -> None:
    if not isinstance(record["rss_time_series"], list):
        raise SystemExit("ERROR: missing-observation: rss_time_series must be an array")
    for point in record["rss_time_series"]:
        if not isinstance(point, list) or len(point) != 2:
            raise SystemExit("ERROR: malformed: rss_time_series points need [t, rss_kb]")


def _validate_record_drain_samples(record: dict) -> None:
    if not isinstance(record["worker_rss_drain_samples"], list):
        raise SystemExit(
            "ERROR: missing-observation: worker_rss_drain_samples must be an array"
        )


def validate_record_structure(record: dict) -> None:
    missing = set(REQUIRED_RECORD_FIELDS) - set(record)
    if missing:
        raise SystemExit(
            "ERROR: missing-observation: soak record missing fields: "
            f"{sorted(missing)}"
        )
    if record["schema_version"] != RECORD_SCHEMA_VERSION:
        raise SystemExit(
            "ERROR: malformed: unexpected soak record schema_version "
            f"{record['schema_version']!r}"
        )
    if record.get("status") == "skip":
        if not isinstance(record.get("skip_reason"), str) or not record["skip_reason"]:
            raise SystemExit("ERROR: malformed: skip record needs skip_reason")
        return
    _validate_record_scenarios(record)
    _validate_record_rss_series(record)
    _validate_record_drain_samples(record)


def _valid_rss_value(value: object) -> bool:
    """Return whether a recorded RSS value is finite and non-negative."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and value >= 0
    )


def _rss_evidence_issue(record: dict) -> str | None:
    """Return a fail-closed error when worker RSS evidence is incomplete."""
    series = record.get("rss_time_series")
    if not isinstance(series, list) or len(series) < MIN_RSS_SAMPLES:
        return (
            "insufficient-data: worker RSS time series needs at least "
            f"{MIN_RSS_SAMPLES} samples"
        )
    for point in series:
        if (
            not isinstance(point, list)
            or len(point) != 2
            or not _valid_rss_value(point[0])
            or not _valid_rss_value(point[1])
        ):
            return "insufficient-data: worker RSS time series contains invalid data"

    drain = record.get("worker_rss_drain_samples")
    if not isinstance(drain, list) or len(drain) < MIN_RSS_SAMPLES:
        return (
            "insufficient-data: worker RSS drain needs at least "
            f"{MIN_RSS_SAMPLES} samples"
        )
    if not all(_valid_rss_value(sample) for sample in drain):
        return "insufficient-data: worker RSS drain contains invalid data"

    delta = record.get("worker_rss_drain_delta_kb")
    if not _valid_rss_value(delta):
        return "insufficient-data: worker RSS drain delta is invalid"
    return None


def validate_against_manifest(record: dict, manifest: dict) -> None:
    if record["candidate_sha"] != manifest["candidate_sha"]:
        raise SoakQualificationValidationError(
            "ERROR: stale-digest: candidate sha mismatch: "
            f"{record['candidate_sha']} != {manifest['candidate_sha']}"
        )
    floor = manifest["duration_minutes"] * 60 * 0.95
    if (
        not _is_finite_duration(record["duration_seconds"])
        or record["duration_seconds"] < floor
    ):
        raise SoakQualificationValidationError(
            "ERROR: below-threshold: soak duration "
            f"{record['duration_seconds']!r}s < {floor:.0f}s floor"
        )
    _validate_scalar(record, "concurrency", manifest["concurrency"])


def _check_scenario_rows(record: dict, manifest: dict) -> None:
    """Every manifest corpus scenario must appear with zero errors."""
    scenario_ids = {s.get("id") for s in manifest["corpus"]}
    record_ids = {s.get("id") for s in record["per_scenario"]}
    if not scenario_ids.issubset(record_ids):
        raise SoakScenarioValidationError(
            "ERROR: missing-observation: corpus scenarios missing from record: "
            f"{sorted(scenario_ids - record_ids)}"
        )
    for scenario in record["per_scenario"]:
        if scenario.get("status") not in (None, "pass"):
            raise SoakScenarioValidationError(
                "ERROR: blocking-pending: scenario "
                f"{scenario.get('id')!r} status {scenario.get('status')!r}"
            )
        completed = scenario.get("completed_requests")
        if (not isinstance(completed, int) or isinstance(completed, bool)
                or completed <= 0):
            raise SoakScenarioValidationError(
                "ERROR: below-threshold: scenario "
                f"{scenario.get('id')!r} completed_requests "
                f"{scenario.get('completed_requests')!r} must be a "
                "positive integer"
            )
        error_rate = scenario.get("error_rate", 0.0)
        if (type(error_rate) not in (int, float)
                or not math.isfinite(error_rate)
                or abs(error_rate) > FLOAT_EPSILON):
            raise SoakScenarioValidationError(
                "ERROR: below-threshold: scenario "
                f"{scenario.get('id')!r} error_rate {scenario.get('error_rate')!r}"
            )


def _check_peak_memory(record: dict, manifest: dict) -> None:
    """Per-request peak must stay within the scenario memory ceiling."""
    issue = _peak_memory_issue(record, manifest)
    if issue:
        raise SoakQualificationValidationError(f"ERROR: {issue}")


def _peak_memory_issue(record: dict, manifest: dict) -> str | None:
    """Return a fail-closed peak-memory issue, if the evidence is invalid."""
    if record.get("module_managed_peak_observed") is not True:
        return PEAK_MEMORY_MISSING_ERROR
    peak = record.get("per_request_peak_bytes")
    if not isinstance(peak, int) or isinstance(peak, bool) or peak <= 0:
        return PEAK_MEMORY_MISSING_ERROR
    ceilings = [s.get("conversion_memory_bytes") for s in manifest["corpus"]]
    if not ceilings or any(type(value) is not int or value <= 0 for value in ceilings):
        return "insufficient-data: scenario memory ceiling is missing"
    # A global peak has no scenario attribution. It can establish all
    # scenario limits only when it fits the smallest budget.
    ceiling = min(ceilings)
    if peak > ceiling:
        return f"below-threshold: per-request peak {peak} > ceiling {ceiling}"
    return None


def validate_soak_outcome(record: dict, manifest: dict) -> None:
    _check_scenario_rows(record, manifest)
    rss_issue = _rss_evidence_issue(record)
    if rss_issue:
        raise SoakQualificationValidationError(f"ERROR: {rss_issue}")
    if record.get("monotonic_growth_after_drain") is not False:
        raise SoakQualificationValidationError(
            "ERROR: below-threshold: monotonic worker-RSS growth after drain"
        )
    _check_peak_memory(record, manifest)
    if record.get("status") != "pass":
        raise SoakQualificationValidationError(
            f"ERROR: blocking-pending: soak record status {record.get('status')!r}"
        )


def _expected_candidate_sha(args: argparse.Namespace) -> str | None:
    """Return the candidate the evidence must match, or None.

    Verify mode has no implicit candidate: the caller states it with
    ``--candidate-sha`` or asks for the checked-out ``--git-head``. A record
    found by path alone is not evidence for the candidate under test.
    """
    explicit = getattr(args, "candidate_sha", None)
    if explicit is not None:
        if not isinstance(explicit, str) or not CANDIDATE_SHA_RE.match(explicit):
            raise SystemExit(
                "ERROR: malformed: --candidate-sha must be 40 lowercase hex"
            )
    if explicit is not None and getattr(args, "git_head", False):
        head = _git_head_sha()
        if explicit != head:
            raise SystemExit(
                "ERROR: stale-digest: --candidate-sha does not match git HEAD"
            )
    if explicit is not None:
        return explicit
    if getattr(args, "git_head", False):
        return _git_head_sha()
    return None


def record_main(args: argparse.Namespace) -> int:
    """Validate recorded evidence without starting another measurement."""
    manifest = load_manifest(args.manifest)
    expected_sha = _expected_candidate_sha(args)
    if expected_sha is None and args.mode == "verify":
        # An artifact path is version-bound, not SHA-bound: the same
        # artifacts/release/<version>/ directory can hold another commit's
        # record. Refuse to verify without the candidate it must match.
        print(
            "ERROR: stale-digest: verify mode requires --candidate-sha or "
            "--git-head; refusing to accept evidence by path alone",
            file=sys.stderr,
        )
        return 2
    if expected_sha is not None and manifest["candidate_sha"] != expected_sha:
        print(
            "ERROR: stale-digest: soak manifest candidate_sha "
            f"{manifest['candidate_sha']} != expected candidate {expected_sha}",
            file=sys.stderr,
        )
        return 1
    record = load_json(args.record_input, "soak record")
    validate_record_structure(record)
    if expected_sha is not None and record.get("candidate_sha") != expected_sha:
        print(
            "ERROR: stale-digest: soak record candidate_sha "
            f"{record.get('candidate_sha')} != expected candidate {expected_sha}",
            file=sys.stderr,
        )
        return 1
    if args.mode == "fixture" and record.get("status") == "skip":
        print(
            f"SKIP: soak qualification fixture {args.record_input}: "
            f"{record['skip_reason']}"
        )
        return 0
    # Qualification validators raise a typed error with a formatted ERROR
    # message; convert it into this entry point's ordinary status result.
    failure_detail = ""
    try:
        validate_against_manifest(record, manifest)
        validate_soak_outcome(record, manifest)
    except SoakQualificationValidationError as failure:
        failure_detail = str(failure)
    if failure_detail:
        print(failure_detail, file=sys.stderr)
        return 1
    print(
        f"PASS: soak qualification {args.mode} record {args.record_input} is valid "
        f"({record['duration_seconds']}s, concurrency {record['concurrency']})"
    )
    return 0


def _validated_local_url(url: str) -> str:
    """Allow only the local soak server and its fixed scenario files."""
    parsed = urllib.parse.urlsplit(url)
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or parsed.port != SOAK_PORT
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(f"invalid local soak URL: {url!r}")

    path = urllib.parse.unquote(parsed.path.lstrip("/"))
    validated_path = validate_filename_strict(path, purpose="soak URL path")
    if validated_path not in SOAK_SCENARIO_FILES.values():
        raise ValueError(f"invalid local soak URL path: {path!r}")
    return f"http://127.0.0.1:{SOAK_PORT}/{validated_path}"


def _validated_metrics_url(base_url: str) -> str:
    """Build the fixed local metrics URL used for module observations."""
    parsed = urllib.parse.urlsplit(base_url)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("invalid soak metrics URL port") from exc
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or port != SOAK_PORT
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
    ):
        raise ValueError("invalid soak metrics URL")
    return f"http://127.0.0.1:{SOAK_PORT}{SOAK_METRICS_PATH}"


def _parse_peak_memory_metric(text: str) -> int | None:
    """Parse one positive module-managed peak gauge from Prometheus text."""
    for line in text.splitlines():
        match = PEAK_MEMORY_METRIC_RE.fullmatch(line.strip())
        if match:
            peak = int(match.group("bytes"))
            return peak if peak > 0 else None
    return None


def read_module_peak_memory(base_url: str) -> int | None:
    """Read the bounded v1 Prometheus peak-memory gauge from local NGINX."""
    url = _validated_metrics_url(base_url)
    request = urllib.request.Request(url, headers={"Accept": "text/plain"})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            if response.status != 200:
                return None
            payload = response.read(METRICS_RESPONSE_MAX_BYTES + 1)
    except (OSError, UnicodeError):
        return None
    if len(payload) > METRICS_RESPONSE_MAX_BYTES:
        return None
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return _parse_peak_memory_metric(text)


def _hey_metric(summary: str, prefix: str, suffix: str = "") -> float:
    """Require one finite positive value for a hey summary field."""
    values = re.findall(
        rf"^[ \t]*{re.escape(prefix)}[ \t]+([0-9.]+){re.escape(suffix)}[ \t]*$",
        summary, re.MULTILINE,
    )
    if len(values) != 1:
        raise ValueError(f"missing or duplicate hey metric: {prefix}")
    value = float(values[0])
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"invalid hey metric: {prefix}")
    return value


def parse_hey_report(output: str) -> dict:
    """Check timed runs using the summary, which exposes transport errors.

    Unlike a fixed request count, a duration gives no expected CSV row count.
    A failed request can be absent from the CSV even when hey exits zero.
    """
    if "Error distribution:" in output:
        raise ValueError("hey reported transport errors")
    summary, separator, statuses = output.partition("Status code distribution:")
    match = re.fullmatch(r"\[200\][ \t]+([1-9][0-9]*) responses", statuses.strip())
    if not separator or not match:
        raise ValueError("hey requires a non-empty HTTP 200 distribution")
    completed = int(match.group(1))
    # hey omits a percentile for undersized samples. Below 100 requests
    # the nearest-rank P99 is the maximum. The same holds for P50 at n=1.
    p50 = "50% in" if completed > 1 else "Slowest:"
    p99 = "99% in" if completed >= 100 else "Slowest:"
    return {
        "p50_ms": _hey_metric(summary, p50, " secs") * 1000,
        "p99_ms": _hey_metric(summary, p99, " secs") * 1000,
        "failed_requests": 0,
        "completed_requests": completed,
        "rps": _hey_metric(summary, "Requests/sec:"),
    }


def _read_soak_probe(url: str) -> int:
    """Require a complete, framed HTTP/1.1 Markdown body before timed load."""
    path = urllib.parse.urlsplit(_validated_local_url(url)).path
    connection = http.client.HTTPConnection("127.0.0.1", SOAK_PORT, timeout=10)
    try:
        connection.request("GET", path, headers={"Accept": "text/markdown"})
        with connection.getresponse() as response:
            if (response.status != 200 or response.version != 11
                    or response.headers.get_content_type() != "text/markdown"
                    or response.getheader("Content-Encoding")
                    or (response.length is None and not response.chunked)):
                raise ValueError("invalid soak reference response")
            # Limit the read even if a peer misstates Content-Length. For a
            # bounded read http.client can return EOF with bytes outstanding.
            limit = 2 * 1024 * 1024
            size = len(response.read(limit + 1))
            if not 0 < size <= limit or response.length:
                raise ValueError("incomplete or oversized soak reference body")
            return size
    except (OSError, http.client.HTTPException) as exc:
        raise RuntimeError(f"soak reference request failed: {exc}") from exc
    finally:
        connection.close()


def _read_delivery_row(stream, deadline: float) -> bytes:
    """Wait for one bounded log line within the batch deadline."""
    row = stream.readline(64)
    while not row.endswith(b"\n") and len(row) < 64:
        if time.monotonic() >= deadline:
            raise ValueError("missing soak delivery log entry")
        time.sleep(0.01)
        row += stream.readline(64 - len(row))
    return row


def _verified_log_slice(log: pathlib.Path, offset: int, count: int,
                        expected: bytes | None = None) -> bytes:
    """Check each unbuffered NGINX log row, allowing the last write to land."""
    deadline = time.monotonic() + 2
    validated_log = validate_read_path(log, purpose="soak delivery log")
    if validated_log != log.absolute():
        raise ValueError("soak delivery log must not use a symlink")
    with validated_log.open("rb") as stream:
        stream.seek(offset)
        for _ in range(count):
            row = _read_delivery_row(stream, deadline)
            if expected is None:
                if not re.fullmatch(rb"200 OK [1-9][0-9]{0,19}\n", row):
                    raise ValueError("invalid soak reference log entry")
                expected = row
            elif row != expected:
                raise ValueError(f"incomplete hey delivery: {row!r}, expected {expected!r}")
        if stream.read(1) or expected is None:
            raise ValueError("unexpected soak delivery count")
    return expected


def _soak_reference(url: str, directory: pathlib.Path) -> tuple[pathlib.Path, int, bytes]:
    """Use the probe's wire size, including chunk framing when present."""
    log = directory / "logs/access.log"
    if log.resolve(strict=True) != log.absolute():
        raise ValueError("soak delivery log must not use a symlink")
    start = log.stat().st_size
    body_size = _read_soak_probe(url)
    row = _verified_log_slice(log, start, 1)
    if int(row.split()[2]) < body_size:
        raise ValueError("soak reference wire size is smaller than its body")
    return log, start + len(row), row


def run_hey_chunk(
    url: str,
    concurrency: int,
    seconds: int,
    output_dir: pathlib.Path,
    label: str = "",
) -> dict:
    validated_url = _validated_local_url(url)
    validated_output_dir = validate_write_path_within_root(
        output_dir, REPO_ROOT, purpose="soak raw logs"
    )
    hey_path = resolve_approved_executable("hey")
    if not hey_path:
        raise RuntimeError("approved hey executable not found")
    log, offset, expected = _soak_reference(validated_url, validated_output_dir)
    try:
        result = subprocess.run(
            [
                hey_path,
                "-z",
                f"{seconds}s",
                "-c",
                str(concurrency),
                "-disable-redirects",
                "-disable-compression",
                "-H",
                "Accept: text/markdown",
                validated_url,
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=max(1, seconds * 4),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"hey load failed: {exc}") from exc
    raw_dir = validated_output_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    # A per-scenario label plus a monotonic chunk counter keeps concurrent
    # or repeated chunk logs from overwriting each other when the wall-clock
    # timestamp collides.
    label_token = re.sub(r"[^A-Za-z0-9_-]+", "_", label).strip("_")
    if not label_token:
        label_token = "hey"
    global _SOAK_LOG_COUNTER
    _SOAK_LOG_COUNTER += 1
    raw_log_path = validate_write_path_within_root(
        raw_dir / f"{label_token}-{_SOAK_LOG_COUNTER}-{int(time.time())}.log",
        REPO_ROOT,
        purpose="soak raw log",
    )
    raw_log_path.write_text(
        result.stdout + "\n" + result.stderr, encoding="utf-8"
    )
    if result.returncode != 0:
        raise RuntimeError(f"hey exited with status {result.returncode}")
    report = parse_hey_report(result.stdout)
    # hey can report 200 and exit zero after a short read.
    _verified_log_slice(log, offset, report["completed_requests"], expected)
    return report


def read_worker_rss(worker_pid: int) -> int:
    ps_path = resolve_approved_executable("ps")
    if not ps_path:
        return -1
    try:
        output = subprocess.check_output(
            [ps_path, "-o", "rss=", "-p", str(worker_pid)],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        return int(output.split()[0])
    except (OSError, subprocess.CalledProcessError, ValueError, IndexError):
        return -1


_STARTUP_LOG_MAX_BYTES = 4096


def _startup_failure_reason(runtime_dir: pathlib.Path) -> str:
    """Return why NGINX refused to serve, read from its own logs.

    Both NGINX's captured output and its error log are consulted: the first
    carries CLI failures (`nginx: [emerg] ...`), the second carries runtime
    ones. Returns a short single-line reason, or "" when nothing was logged --
    which is itself the signal that the process died before logging.
    """
    reasons: list[str] = []
    for relative in (pathlib.Path("logs") / "startup.log", pathlib.Path("logs") / "error.log"):
        path = runtime_dir / relative
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            # A log NGINX never wrote is the normal case here, not a fault;
            # whichever file exists carries the diagnosis.
            continue
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("nginx:") or any(
                level in stripped for level in ("[emerg]", "[alert]", "[crit]", "[error]")
            ):
                reasons.append(stripped[:_STARTUP_LOG_MAX_BYTES])
            if len(reasons) >= 3:
                break
        if len(reasons) >= 3:
            break
    return " | ".join(reasons)


def wait_for_ready(url: str, timeout: int = 30) -> tuple[bool, str]:
    """Poll ``url`` until it serves 200 or the deadline passes.

    Returns ``(ready, last_error)``. The error is kept because a refusal is
    reported as a bare "nginx did not become ready" otherwise, which says
    nothing about whether the port was refused, the host unreachable, or the
    response malformed.
    """
    validated_url = _validated_local_url(url)
    deadline = time.time() + timeout
    last_error = ""
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(validated_url, timeout=2) as response:
                if response.status == 200:
                    return True, ""
                last_error = f"HTTP {response.status}"
        except OSError as exc:
            # NGINX may still be starting, so transient connection failures
            # are expected while the readiness loop continues.
            last_error = f"{type(exc).__name__}: {exc}"
        time.sleep(0.25)
    return False, last_error


def _nginx_config_path(path: pathlib.Path, label: str) -> str:
    """Reject path bytes that could change the generated NGINX config."""
    text = str(path)
    if any(char in text for char in "\r\n;{}"):
        raise ValueError(f"invalid {label} for NGINX configuration")
    return text


def write_nginx_conf(
    runtime_dir: pathlib.Path,
    port: int,
    root: str,
    module_so: str | None,
    parser_budget_bytes: int | None = None,
) -> None:
    validated_runtime_dir = validate_write_path_within_root(
        runtime_dir, REPO_ROOT, purpose="soak runtime directory"
    )
    validated_root = validate_write_path_within_root(
        root, REPO_ROOT, purpose="soak document root"
    )
    runtime_text = _nginx_config_path(validated_runtime_dir, "runtime directory")
    root_text = _nginx_config_path(validated_root, "document root")
    load_line = ""
    if module_so:
        validated_module = validate_read_path(module_so, purpose="MODULE_SO")
        if not validated_module.is_file() or not os.access(validated_module, os.R_OK):
            raise ValueError(f"MODULE_SO is not a readable file: {validated_module}")
        load_line = (
            f"load_module {_nginx_config_path(validated_module, 'MODULE_SO')};"
        )
    # `markdown_limits parser_budget` defaults to 32 MiB. The soak corpus needs
    # more than that, and an unstated budget makes every conversion fail with
    # ERROR_PARSE_BUDGET_EXCEEDED (error_code 11, category resource_limit),
    # which fails the gate for a reason that has nothing to do with the module.
    #
    # This is deliberately independent of the manifest's conversion_memory: that
    # ceiling is what the evidence is measured *against*, not the parser budget.
    # Granting more parser budget than needed would not relax the check.
    limits_line = ""
    if parser_budget_bytes:
        # Set conversion_memory explicitly alongside the budget. The module
        # clamps parser_budget down when only one side of the cross-key
        # constraint is explicit, and that clamp is a warning the soak would
        # never notice: the run would proceed on a budget nobody asked for.
        limits_line = (
            f"markdown_limits parser_budget={int(parser_budget_bytes)} "
            f"conversion_memory={int(parser_budget_bytes)};"
        )
    # When the master is root, NGINX drops its workers to `nobody`. Pin that
    # identity explicitly so the soak exercises the same privilege separation a
    # real deployment does, and so the directories it must read are prepared
    # for exactly that user.
    worker_user = nginx_worker_user()
    user_line = ""
    if worker_user:
        # NGINX looks the group up by name; on a host where the worker's primary
        # group is not called the same as the user, `user nobody;` alone fails to
        # start. Emit the group NGINX would otherwise infer.
        try:
            group_name = grp.getgrgid(pwd.getpwnam(worker_user).pw_gid).gr_name
        except KeyError:
            # The gid has no group entry. Naming the user alone lets NGINX use the
            # account's primary gid, which is the correct fallback; repeating the
            # user name as the group would look for a group that may not exist.
            user_line = f"user {worker_user};\n"
        else:
            user_line = f"user {worker_user} {group_name};\n"
    (validated_runtime_dir / "logs").mkdir(parents=True, exist_ok=True)
    _grant_worker_traversal(validated_runtime_dir)
    conf = f"""{user_line}worker_processes 1;
daemon off;
error_log {runtime_text}/logs/error.log notice;
pid {runtime_text}/nginx.pid;
{load_line}
events {{ }}
http {{
    log_format soak '$status $request_completion $body_bytes_sent';
    access_log {runtime_text}/logs/access.log soak if=$http_accept;
    server {{
        listen {port};
        root {root_text};
        markdown_filter on;
        {limits_line}
        location = /markdown-metrics {{
            access_log off;
            markdown_metrics;
            allow 127.0.0.1;
            allow ::1;
            deny all;
        }}
    }}
}}
"""
    (validated_runtime_dir / "nginx.conf").write_text(conf, encoding="utf-8")


def build_corpus(runtime_dir: pathlib.Path, manifest: dict) -> dict:
    corpus_dir = runtime_dir / "html"
    corpus_dir.mkdir(parents=True, exist_ok=True)
    corpus = {}
    for entry in manifest["corpus"]:
        scenario_id = entry["id"]
        name = SOAK_SCENARIO_FILES[scenario_id]
        size = {"small": 4096, "medium": 204800, "large": 1048576}.get(scenario_id, 4096)
        block = (
            "<!DOCTYPE html>\n<html><head><title>Soak fixture</title></head><body>\n"
            + "\n".join(
                f"<h2>Section {i}</h2>\n<p>Paragraph {i} with <b>bold</b> and "
                f"<a href=\"/{name}\">link</a> text for conversion.</p>"
                for i in range(max(1, size // 200))
            )
            + "\n</body></html>\n"
        )
        payload = block.encode("utf-8")
        if len(payload) < size:
            payload += b"<!-- padding -->\n" * ((size - len(payload)) // 18 + 1)
        corpus_path = validate_write_path_within_root(
            corpus_dir / name,
            REPO_ROOT,
            purpose="soak corpus file",
        )
        corpus_path.write_bytes(payload[:size])
        corpus[scenario_id] = name
    # mkdir creates the document root with the process umask, which is 0755
    # under the usual 0022 but 0700 under a restrictive 0077. Pin it so the
    # unprivileged worker can list and read it regardless of the environment.
    corpus_dir.chmod(0o755 | (corpus_dir.stat().st_mode & 0o700))
    for entry in manifest["corpus"]:
        # write_bytes inherits the umask too, so a 0077 umask leaves every
        # fixture at 0600 and NGINX answers 403 for all of them.
        (corpus_dir / SOAK_SCENARIO_FILES[entry["id"]]).chmod(0o644)
    return corpus


def _read_master_pid(pid_file: pathlib.Path) -> int | None:
    """Read a valid NGINX master PID, or return None while it starts."""
    try:
        validated_pid_file = validate_read_path(
            pid_file,
            purpose="NGINX master PID",
        )
        validated_pid_file.relative_to(REPO_ROOT.resolve())
        if not validated_pid_file.is_file():
            return None
        return int(validated_pid_file.read_text().strip())
    except (OSError, ValueError):
        return None


def _find_worker_child(ps_output: str, master_pid: int) -> int:
    """Find the first process whose parent is the NGINX master."""
    for line in ps_output.splitlines():
        fields = line.split(None, 2)
        if len(fields) == 3 and fields[1] == str(master_pid):
            process_name = fields[2].split(":", 1)[0].strip()
            if pathlib.Path(process_name).name != "nginx":
                continue
            try:
                return int(fields[0])
            except ValueError:
                continue
    return -1


def _query_worker_pid(master_pid: int) -> int:
    """Query the process table for a worker of the supplied master PID."""
    if master_pid <= 0:
        return -1
    ps_path = resolve_approved_executable("ps")
    if not ps_path:
        return -1
    try:
        ps = subprocess.run(
            [ps_path, "-axo", "pid=,ppid=,comm="],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return -1
    if ps.returncode != 0:
        return -1
    return _find_worker_child(ps.stdout, master_pid)


def read_process_ids(pid: int) -> dict[str, tuple[int, ...]] | None:
    """Return a process's uid and gid columns from /proc, or None if unreadable.

    Each is the real/effective/saved/fs set the kernel actually applied, so this
    is the only source that cannot be fooled by how the ``user`` directive was
    written or by which ids those names happen to resolve to.
    """
    try:
        status = pathlib.Path(f"/proc/{pid}/status").read_text(encoding="utf-8")
    except OSError:
        return None
    found: dict[str, tuple[int, ...]] = {}
    for line in status.splitlines():
        label, _, rest = line.partition(":")
        key = label.strip()
        if key not in ("Uid", "Gid"):
            continue
        try:
            found[key] = tuple(int(value) for value in rest.split())
        except ValueError:
            return None
    # Both columns are required: checking uid alone would pass a worker whose
    # primary group is still root.
    return found if "Uid" in found and "Gid" in found else None


def assert_worker_dropped_privileges(worker_pid: int) -> None:
    """Fail unless the NGINX worker really runs as a non-root user and group.

    The gate starts NGINX as root, so the workers are supposed to drop. Reading
    the account name is not evidence: a `user nobody;` line whose name resolves
    to uid 0 leaves the workers running as root, and the run would still pass.

    Both ids are checked, in all four columns. A process needs one of them to be
    0 to regain privilege: effective is who it is now, saved is what it can
    setuid() to without privilege, and fs governs file access. NGINX's setuid
    clears the effective uid but leaves the saved-set-uid alone, so all four are
    read. The group is included because a worker whose primary group is still
    root keeps root's file access even with an unprivileged uid.
    """
    ids = read_process_ids(worker_pid)
    if ids is None:
        raise ValueError(
            f"cannot read the NGINX worker identity for pid {worker_pid}; "
            "refusing to assume the workers dropped privileges"
        )
    retained = {
        f"{label.lower()}[{index}]": value
        for label, values in ids.items()
        for index, value in enumerate(values)
        if value == 0
    }
    if retained:
        raise ValueError(
            f"the NGINX worker {worker_pid} retains privileged ids "
            f"{sorted(retained)} (uid={ids['Uid']}, gid={ids['Gid']}); the soak "
            "must exercise the same privilege separation a deployment has"
        )


def find_worker_pid(runtime_dir: pathlib.Path) -> int:
    """Wait briefly for the NGINX master and return one worker PID."""
    pid_file = runtime_dir / "nginx.pid"
    deadline = time.time() + 15
    while time.time() < deadline:
        master_pid = _read_master_pid(pid_file)
        if master_pid is not None:
            worker_pid = _query_worker_pid(master_pid)
            if worker_pid > 0:
                return worker_pid
        time.sleep(0.5)
    return -1


def run_load_loop(
    corpus: dict,
    worker_pid: int,
    duration: int,
    started: float,
    concurrency: int,
    runtime_dir: pathlib.Path,
) -> tuple:
    """Run the sustained load loop, returning (rss_series, scenario_metrics)."""
    finished = started + duration
    print(f"Soak load started: {duration}s, concurrency {concurrency}", flush=True)
    rss_series = []
    scenario_metrics = {sid: [] for sid in corpus}
    if worker_pid > 0:
        rss_series.append([round(time.time() - started, 1),
                           read_worker_rss(worker_pid)])
    while time.time() < finished:
        remaining = finished - time.time()
        if remaining <= 0:
            break
        # Divide the remaining time budget across the corpus scenarios so
        # sequential per-scenario chunks cannot exceed the manifest
        # duration; re-check the remaining time immediately before each
        # chunk so the budget is not overshot.
        for sid in corpus:
            remaining_now = finished - time.time()
            if remaining_now <= 0:
                break
            chunk_seconds = max(
                1, min(60, int(remaining_now / max(1, len(corpus))))
            )
            url = f"http://127.0.0.1:{SOAK_PORT}/{corpus[sid]}"
            report = run_hey_chunk(url, concurrency, chunk_seconds, runtime_dir, label=sid)
            scenario_metrics[sid].append(report)
            print(
                f"Soak progress: {time.time() - started:.0f}/{duration}s "
                f"scenario={sid}, completed={report.get('completed_requests', 0)}",
                flush=True,
            )
        if worker_pid > 0:
            rss_series.append([round(time.time() - started, 1),
                               read_worker_rss(worker_pid)])
    while worker_pid > 0 and len(rss_series) < MIN_RSS_SAMPLES:
        rss_series.append([round(time.time() - started, 1),
                           read_worker_rss(worker_pid)])
        time.sleep(0.1)
    return rss_series, scenario_metrics


def measure_drain(worker_pid: int) -> tuple[int | None, bool, list[int]]:
    """Sample worker RSS after load; return delta, monotonic flag, and samples."""
    print("Soak load finished; waiting for worker RSS drain samples", flush=True)
    time.sleep(30)
    drain = []
    attempts = 0
    max_attempts = 10
    while worker_pid > 0 and len(drain) < MIN_RSS_SAMPLES and attempts < max_attempts:
        sample = read_worker_rss(worker_pid)
        if sample >= 0:
            drain.append(sample)
        attempts += 1
        time.sleep(5)
    drain_delta = None
    if len(drain) >= 2:
        drain_delta = max(drain) - min(drain)
    monotonic = (
        len(drain) >= 3
        and all(left < right for left, right in zip(drain, drain[1:]))
        and drain[-1] > drain[0] + 1024
    )
    return drain_delta, monotonic, drain


def _avg(values: list, default: float = 0.0) -> float:
    """Average a list of floats, or the default when empty."""
    if not values:
        return default
    return round(sum(values) / len(values), 2)


def _scenario_row(sid: str, reports: list) -> dict:
    """Aggregate one scenario's hey reports into a record row."""
    total_completed = sum(r.get("completed_requests", 0) for r in reports)
    total_failed = sum(r.get("failed_requests", 0) for r in reports)
    error_rate = total_failed / total_completed if total_completed else 1.0
    p50s = [r.get("p50_ms", 0.0) for r in reports if r.get("p50_ms")]
    p99s = [r.get("p99_ms", 0.0) for r in reports if r.get("p99_ms")]
    rps = [r.get("rps", 0.0) for r in reports if r.get("rps")]
    return {
        "id": sid,
        "completed_requests": total_completed,
        "failed_requests": total_failed,
        "error_rate": round(error_rate, 6),
        "p50_ms": _avg(p50s),
        "p99_ms": _avg(p99s),
        "rps": _avg(rps),
    }


def build_scenario_metrics(scenario_metrics: dict) -> list:
    """Aggregate hey reports per scenario into the qualification record rows."""
    return [_scenario_row(sid, reports)
            for sid, reports in scenario_metrics.items()]


def _write_record(record: dict, args: argparse.Namespace) -> pathlib.Path:
    """Persist a record below the fixed generated release-output directory."""
    raw_output = pathlib.Path(args.output or args.record)
    raw_name = raw_output.name
    output_parts = raw_output.parts
    if raw_name in {"", ".", ".."}:
        raise ValueError(f"Invalid output filename for {RECORD_OUTPUT_LABEL}")
    if not (len(output_parts) == 1
            or (len(output_parts) == 4
                and output_parts[:3] == RECORD_OUTPUT_ROOT.parts)):
        raise ValueError(
            "Output path must be '<filename>' or "
            f"'artifacts/release/{DEFAULT_RELEASE_VERSION}/<filename>'"
        )
    safe_name = validate_filename_strict(
        raw_name, purpose=RECORD_OUTPUT_LABEL
    )
    candidate_output = REPO_ROOT / RECORD_OUTPUT_ROOT / safe_name
    resolved_candidate = candidate_output.resolve(strict=False)
    resolved_root = REPO_ROOT.resolve(strict=False)
    if not resolved_candidate.is_relative_to(resolved_root):
        raise ValueError(
            f"Refusing to write outside repository root: {resolved_candidate}"
        )
    validated_path = validate_write_path_within_root(
        resolved_candidate, REPO_ROOT, purpose=RECORD_OUTPUT_LABEL
    )
    validated_path.parent.mkdir(parents=True, exist_ok=True)
    # NOSONAR suppression for pythonsecurity:S2083: the fixed output root and
    # strict filename validation prevent CLI-selected targets.
    validated_path.write_text(  # NOSONAR
        json.dumps(record, indent=2) + "\n", encoding="utf-8"
    )
    # SONAR_NOTE(S2083): Filename is allowlisted and the path is built from
    # the trusted generated-output root, so CLI input cannot select a target.
    return validated_path


def _validated_nginx_binary() -> pathlib.Path | None:
    """Resolve NGINX_BIN and reject traversal or non-executable files."""
    raw_path = os.environ.get("NGINX_BIN", "")
    if not raw_path:
        return None
    try:
        resolved = validate_read_path(raw_path, purpose="NGINX_BIN")
    except FileNotFoundError:
        return None
    if not resolved.is_file() or not os.access(resolved, os.X_OK):
        return None
    return resolved


def _validated_module() -> pathlib.Path | None:
    """Resolve MODULE_SO and reject missing or unreadable module files."""
    raw_path = os.environ.get("MODULE_SO", "")
    if not raw_path:
        return None
    try:
        resolved = validate_read_path(raw_path, purpose="MODULE_SO")
    except FileNotFoundError:
        return None
    if not resolved.is_file() or not os.access(resolved, os.R_OK):
        return None
    return resolved


def _git_head_sha() -> str:
    """Return the checked-out commit SHA used for candidate binding."""
    git = resolve_approved_executable("git")
    if git is None:
        raise ValueError("unable to resolve git HEAD: approved git not found")
    try:
        result = subprocess.run(
            [git, "rev-parse", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"unable to resolve git HEAD: {exc}") from exc
    if result.returncode != 0:
        raise ValueError(f"unable to resolve git HEAD: {result.stderr.strip()}")
    return result.stdout.strip()


def _grant_worker_traversal(*directories: pathlib.Path) -> None:
    """Let the unprivileged worker traverse directories it must read.

    A worker that cannot traverse into the runtime directory gets a bare 403
    from NGINX with no usable diagnosis, because the fixture itself is readable.

    Ownership is left alone: a validation gate has no business transferring a
    directory to the worker account, and doing so would break later writes and
    trip git's dubious-ownership check. Only execute-for-other is added, so the
    worker can walk to a file it already knows the name of while the directory
    stays unlistable and unwritable -- and group gains nothing, which is why
    this is o+x rather than the o+rx of 0o711.
    """
    if nginx_worker_user() is None:
        # No privilege drop, so the master keeps its own access.
        return
    for directory in directories:
        try:
            current = directory.stat().st_mode & 0o777
            wanted = current | 0o001
            if current != wanted:
                directory.chmod(wanted)
        except OSError:
            # Best-effort: a directory we cannot inspect or widen is reported by
            # the preflight, so skipping it here keeps the grant from aborting.
            continue


def _unreachable_ancestor(directory: pathlib.Path) -> pathlib.Path | None:
    """Return the first ancestor the worker could not traverse, if any.

    The chain walk below stops at the checkout root on purpose: widening the
    checkout or anything above it would be exposure, not a fix. That leaves a real
    failure mode -- a 0700 home directory above the checkout, which is exactly
    what a root-run CI checkout usually does not have. Name it instead of
    letting NGINX answer 403 with no usable diagnosis.
    """
    if nginx_worker_user() is None:
        return None
    root = REPO_ROOT.resolve()
    current = directory.resolve()
    while current != root and current.parent != current:
        try:
            if not current.stat().st_mode & 0o001:
                return current
        except OSError:
            return current
        current = current.parent
    # Above the checkout the gate must not change anything, so a blocked
    # ancestor there is reported rather than fixed.
    current = root
    while current.parent != current:
        try:
            if not current.stat().st_mode & 0o001:
                return current
        except OSError:
            return current
        current = current.parent
    return None


def _grant_worker_traversal_chain(directory: pathlib.Path) -> None:
    """Grant traversal on `directory` and each ancestor up to the repository.

    Only directories inside the repository are touched, and only the execute
    bit is added, so nothing above the checkout changes and no directory
    becomes listable.
    """
    root = REPO_ROOT.resolve()
    current = directory.resolve()
    chain: list[pathlib.Path] = []
    while current != root and current.parent != current:
        # Strictly below the checkout root: the root and the directories the gate
        # did not create must keep their owner. A validation gate has no business
        # transferring the checkout to the worker account.
        chain.append(current)
        current = current.parent
    _grant_worker_traversal(*chain)


# The directory this process created and must remove. A configured
# SOAK_RUNTIME_DIR is not named markdown-soak-*, so the prefix rule that keeps
# cleanup from deleting anything else would otherwise leave every run's
# directory behind.
_OWNED_RUNTIME_DIR: pathlib.Path | None = None


def _runtime_directory() -> pathlib.Path:
    """Return a private runtime directory under the repository build tree."""
    global _OWNED_RUNTIME_DIR
    # Resolve the worker account first: on a root host with no unprivileged
    # account this raises, and doing it first means no directory is created for a
    # run that cannot start.
    nginx_worker_user()
    configured = os.environ.get("SOAK_RUNTIME_DIR")
    if configured:
        runtime_dir = validate_write_path_within_root(
            configured, REPO_ROOT, purpose="SOAK_RUNTIME_DIR"
        )
        # Only a directory this call created may be chmodded, traversed and
        # later removed. A pre-existing non-empty one belongs to somebody else:
        # adopting it would tighten its permissions and then delete it and
        # everything in it.
        if runtime_dir.exists() and any(runtime_dir.iterdir()):
            raise ValueError(
                f"SOAK_RUNTIME_DIR {runtime_dir} already exists and is not empty; "
                "refusing to reuse and then delete a directory this gate did "
                "not create"
            )
        runtime_dir.mkdir(parents=True, exist_ok=True)
        runtime_dir.chmod(0o700)
        # mkdir only creates the leaf; every ancestor it had to invent is 0700
        # too when the umask is restrictive, so grant traversal along the chain.
        _grant_worker_traversal_chain(runtime_dir)
        _OWNED_RUNTIME_DIR = runtime_dir.resolve()
        return runtime_dir

    runtime_root = validate_write_path_within_root(
        SOAK_RUNTIME_ROOT, REPO_ROOT, purpose="soak temporary root"
    )
    runtime_root.mkdir(parents=True, exist_ok=True)
    runtime_root.chmod(0o700)
    runtime_dir = pathlib.Path(
        tempfile.mkdtemp(prefix="markdown-soak-", dir=runtime_root)
    )
    # Both layers block the worker: mkdtemp makes the per-run directory 0700
    # and the runtime root is 0700 too. mkdir(parents=True) can also invent
    # ancestors above the root, so walk the whole chain rather than naming two
    # directories that may not be the ones in the way.
    _grant_worker_traversal_chain(runtime_dir)
    return runtime_dir


def nginx_worker_user() -> str | None:
    """Return the unprivileged user NGINX's workers run as, if it will drop.

    NGINX only honours the ``user`` directive when the master starts as root;
    it then runs the workers as that user instead of root. Pinning the identity
    keeps that drop explicit and reproducible rather than implicit, and keeps
    the soak from running workers as root the way the master did.

    Returns None only when no privilege drop is possible or needed. A root
    master with no unprivileged account available is an error rather than a
    silent fallback: without a ``user`` directive the workers would keep running
    as root, which is exactly what this gate exists to avoid, and the run would
    still pass.

    The check is on the resolved uid, not the name. A container may ship an
    account called ``nobody`` that maps to uid 0, and ``setuid(0)`` is a no-op, so
    the workers would stay root while the gate reported success.
    """
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        return None
    for candidate in ("nobody", "nginx"):
        try:
            entry = pwd.getpwnam(candidate)
        except KeyError:
            continue
        if entry.pw_uid == 0:
            # Named like an unprivileged account but resolves to root; NGINX's
            # setuid would be a no-op and the workers would keep root.
            continue
        return candidate
    raise RuntimeError(
        "the soak runs NGINX as root but no unprivileged account (nobody, nginx) "
        "resolves to a non-root uid to run the workers as; refusing to start "
        "NGINX with root workers"
    )


def handle_missing_nginx(args: argparse.Namespace, manifest: dict) -> int | None:
    """Require both NGINX_BIN and MODULE_SO, or record an explicit skip."""
    missing = []
    if _validated_nginx_binary() is None:
        missing.append("NGINX_BIN")
    if _validated_module() is None:
        missing.append("MODULE_SO")
    if not missing:
        return None
    missing_text = " and ".join(missing)
    if args.allow_skip_soak:
        record = {
            "schema_version": RECORD_SCHEMA_VERSION,
            "candidate_sha": manifest["candidate_sha"],
            "run_id": f"soak-{int(time.time())}",
            "duration_seconds": 0,
            "concurrency": manifest["concurrency"],
            "per_scenario": [],
            "rss_time_series": [],
            "worker_rss_drain_delta_kb": None,
            "worker_rss_drain_samples": [],
            "monotonic_growth_after_drain": False,
            "module_managed_peak_observed": False,
            "per_request_peak_bytes": None,
            "status": "skip",
            "skip_reason": f"{missing_text} not set or unavailable",
            "policy_reference": "release short-soak qualification thresholds",
        }
        output_path = _write_record(record, args)
        print(f"SKIP: {missing_text} unavailable; skip recorded at {output_path}")
        return 0
    print(
        f"ERROR: {missing_text} not set or unavailable; "
        "set NGINX_BIN (and MODULE_SO) or pass --allow-skip-soak",
        file=sys.stderr,
    )
    return 1


def prepare_runtime(base_url: str, manifest: dict, module_so: str) -> tuple:
    """Create the runtime dir, corpus, nginx config, and start nginx."""
    runtime_dir = _runtime_directory()
    try:
        # Inside the try so the per-run directory is removed before the refusal
        # propagates: raising here would leave the very directory we are
        # complaining about behind.
        blocked = _unreachable_ancestor(runtime_dir)
        if blocked is not None:
            raise ValueError(
                f"the NGINX worker ({nginx_worker_user()}) cannot reach "
                f"{runtime_dir}: {blocked} is not traversable by other; grant o+x "
                "on that directory or place the checkout somewhere the worker can "
                "walk to"
            )
        corpus = build_corpus(runtime_dir, manifest)
        port = int(base_url.rsplit(":", 1)[1])
        write_nginx_conf(
            runtime_dir,
            port,
            str(runtime_dir / "html"),
            module_so or None,
            parser_budget_bytes=SOAK_PARSER_BUDGET_BYTES,
        )
        nginx_bin = _validated_nginx_binary()
        if nginx_bin is None:
            raise ValueError("NGINX_BIN is not a readable executable")
        # Keep NGINX's diagnostics: a readiness failure is otherwise
        # unattributable, because `nginx: [emerg] ...` is the only place the
        # reason appears (a bad module path, a missing directive, a port
        # clash).  The log is read back by _startup_failure_reason() before
        # the runtime directory is removed.
        # A stale NGINX from an earlier run still holds the port; say so now
        # rather than after a full readiness timeout reports it as "not ready".
        # Checked before the log is opened so this path holds no descriptor.
        if holder := _port_holder(port):
            raise ValueError(
                f"cannot start NGINX: {holder}; a previous soak run may still "
                "be running"
            )
        nginx_log = validate_write_path_within_root(
            runtime_dir / "logs" / "startup.log",
            REPO_ROOT,
            purpose="soak NGINX startup log",
        )
        nginx_log.parent.mkdir(parents=True, exist_ok=True)
        # The context manager closes our copy whether Popen succeeds or raises;
        # the child keeps its own descriptor, so closing here is safe and leaves
        # the log readable for the failure path.
        with nginx_log.open("w", encoding="utf-8") as startup_log:
            nginx = subprocess.Popen(
                [str(nginx_bin), "-p", str(runtime_dir), "-c", "nginx.conf"],
                stdout=startup_log,
                stderr=subprocess.STDOUT,
                # Own session, so _stop_nginx can signal the worker along with
                # the master instead of leaving it holding the listen socket.
                start_new_session=True,
            )
    except Exception:
        # Any failure after the runtime directory exists must not leave it
        # behind; remove it before re-raising.
        _cleanup_runtime_directory(runtime_dir)
        raise
    return runtime_dir, corpus, nginx


def _port_holder(port: int) -> str | None:
    """Return a description of whatever is already listening on ``port``.

    A stale NGINX from an interrupted run keeps the port, and the failure then
    reads as "nginx did not become ready" for a full readiness timeout. Naming
    the holder turns that into an actionable message. Probed with a socket
    rather than `ss`/`lsof` so it works the same on every runner image.
    """
    import socket

    # Two probes, because neither alone covers every holder:
    #   - loopback: catches a loopback or wildcard holder without this probe
    #     claiming every interface (a wildcard probe trips code-scanning);
    #   - wildcard: catches a holder bound to a specific non-loopback address,
    #     which a loopback bind would miss entirely.
    # NGINX generates `listen <port>;`, whose wildcard bind fails for all three,
    # so between them these two reproduce NGINX's own bind outcome. Under
    # SO_REUSEADDR neither trips on a TIME_WAIT socket, which NGINX ignores too.
    # The generated config is `listen <port>;`, which binds IPv4 wildcard only.
    # Probing IPv6 as well would report an occupied v6 socket as a conflict for
    # a port NGINX can bind regardless.
    for address in ("127.0.0.1", "0.0.0.0"):
        # A fresh socket per address: a bound socket cannot be rebound, and the
        # context manager closes it on both the success and failure paths.
        try:
            candidate = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        except OSError:
            # A host that cannot construct the socket at all (no IPv4 stack, or
            # a restrictive sandbox) cannot be probed. That is not a conflict:
            # let NGINX try the bind itself rather than abort a serviceable run.
            return None
        with candidate:
            # Mirror NGINX: its listen socket sets SO_REUSEADDR, so a port left
            # in TIME_WAIT binds fine for it. Without this the probe would
            # refuse a port NGINX can actually use and abort a valid run.
            candidate.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                # codeql[py/bind-socket-all-network-interfaces]: the loopback
                # bind avoids claiming every interface; the wildcard bind
                # reproduces NGINX's own `listen <port>;` outcome.
                candidate.bind((address, port))  # codeql[py/bind-socket-all-network-interfaces]
            except OSError as exc:
                # Only an address-in-use is a conflict. Reporting the rest as
                # one points the reader at a stale process when the real
                # cause is a host that cannot hand out that address. This
                # address simply cannot be probed; the wildcard one still
                # can, so keep going rather than answering early.
                if exc.errno == errno.EADDRINUSE:
                    return "port %d is already in use" % port
    return None


def _stop_nginx(nginx: subprocess.Popen) -> None:
    """Stop NGINX and every process it started.

    NGINX runs a master plus one worker per `worker_processes`. Signalling only
    the master leaves the worker alive holding the listen socket, so a second
    run in the same environment fails to bind. The child is started in its own
    session, which makes the whole group addressable here.
    """
    import signal

    # Resolve the group once, while the master is certainly still alive. Once
    # it exits, getpgid(nginx.pid) fails and the surviving workers -- which hold
    # the listen socket -- would never be signalled.
    try:
        pgid = os.getpgid(nginx.pid)
    except OSError:
        # The child is started with start_new_session=True, so it is a session
        # leader and its pgid equals its pid by construction. Fall back to that
        # rather than to signalling the master alone, which would leave the
        # workers holding the listen socket.
        pgid = nginx.pid

    def _signal_group(sig: int) -> None:
        # ProcessLookupError is an OSError subclass, so OSError covers both a
        # missing process and a permission failure.
        try:
            os.killpg(pgid, sig)
            return
        except ProcessLookupError:
            # The whole group is gone; nothing left to signal.
            return
        except OSError as group_exc:
            # The group signal failed but the process one may still work, so this
            # is not fatal. It is still worth saying: the workers are what hold
            # the listen socket, and a silent failure here leaves them running.
            print(
                f"WARNING: could not signal the NGINX process group ({sig}): "
                f"{group_exc}; falling back to the master process only",
                file=sys.stderr,
            )
        try:
            nginx.send_signal(sig)
        except ProcessLookupError:
            return
        except OSError as exc:
            # A permission failure means NGINX keeps running and keeps holding
            # the listen socket. Staying silent would leave the next run to
            # fail on a port conflict with no hint why.
            print(
                f"WARNING: could not signal NGINX ({sig}): {exc}; "
                "a stale process may still hold the soak port",
                file=sys.stderr,
            )

    _signal_group(signal.SIGTERM)
    try:
        nginx.wait(timeout=10)
    except subprocess.TimeoutExpired:
        # Expected whenever a worker ignores SIGTERM; the unconditional SIGKILL
        # below is what makes the timeout harmless.
        pass
    # Unconditional, not just on timeout: the master can honour SIGTERM and
    # exit while a worker lingers. Either way the group gets a final SIGKILL so
    # no survivor keeps the listen socket bound.
    _signal_group(signal.SIGKILL)
    try:
        nginx.wait(timeout=5)
    except subprocess.TimeoutExpired:
        # Already SIGKILLed and still unreaped: a process wedged in an
        # uninterruptible state. Report it rather than blocking the gate on
        # wait(), and leave the group for the operating system to reap.
        print(
            "WARNING: NGINX did not exit after SIGKILL; a process in the group "
            "may still hold the soak port",
            file=sys.stderr,
        )


def _remove_runtime_tree(resolved_runtime_dir: pathlib.Path) -> None:
    """Remove a runtime tree, reporting rather than swallowing a failure.

    ignore_errors=True hides a tree that could not be deleted -- root-owned
    files after a privileged run, for instance -- which is the one case where the
    next run then fails on a leftover directory and nobody knows why.
    """
    try:
        shutil.rmtree(resolved_runtime_dir)
    except OSError as exc:
        print(
            f"WARNING: could not remove the soak runtime directory "
            f"{resolved_runtime_dir}: {exc}; it will block the next run",
            file=sys.stderr,
        )


def _cleanup_runtime_directory(runtime_dir: pathlib.Path) -> None:
    global _OWNED_RUNTIME_DIR
    resolved_runtime_dir = runtime_dir.resolve()
    if _OWNED_RUNTIME_DIR is not None and resolved_runtime_dir == _OWNED_RUNTIME_DIR:
        _remove_runtime_tree(resolved_runtime_dir)
        # Forget it: a path this run created and removed may be recreated by
        # somebody else, and a later cleanup must not treat it as ours.
        _OWNED_RUNTIME_DIR = None
        return
    runtime_root = SOAK_RUNTIME_ROOT.resolve()
    if (
        resolved_runtime_dir.name.startswith("markdown-soak-")
        and resolved_runtime_dir.parent == runtime_root
    ):
        _remove_runtime_tree(resolved_runtime_dir)


def _run_soak_session(
    base_url: str, manifest: dict, module_so: str
) -> dict:
    runtime_dir, corpus, nginx = prepare_runtime(base_url, manifest, module_so)
    started = time.time()
    rss_series = []
    scenario_metrics = {sid: [] for sid in corpus}
    drain_delta = None
    monotonic = False
    drain_samples = []
    peak_memory_bytes = None
    ready_error = None
    ended = None
    try:
        ready_fixture = next(iter(corpus.values()), None)
        ready, last_error = (
            wait_for_ready(f"{base_url}/{ready_fixture}") if ready_fixture
            else (False, "no corpus fixture to probe")
        )
        if not ready:
            detail = _startup_failure_reason(runtime_dir)
            parts = [p for p in ("nginx did not become ready", last_error, detail) if p]
            ready_error = ": ".join(parts)
        else:
            # Do not charge NGINX startup/readiness time to the sustained-load
            # duration recorded in the qualification evidence.
            started = time.time()
            worker_pid = find_worker_pid(runtime_dir)
            if worker_pid > 0:
                # Confirm the separation the soak claims to exercise actually
                # happened, rather than trusting the `user` directive.
                assert_worker_dropped_privileges(worker_pid)
            duration = int(manifest["duration_minutes"] * 60)
            rss_series, scenario_metrics = run_load_loop(
                corpus, worker_pid, duration, started,
                manifest["concurrency"], runtime_dir)
            # Capture the sustained-load end immediately after the load loop
            # returns, before drain measurement and shutdown cleanup, so the
            # recorded duration reflects the load window only.
            ended = time.time()
            drain_delta, monotonic, drain_samples = measure_drain(worker_pid)
            peak_memory_bytes = read_module_peak_memory(base_url)
    finally:
        if ended is None:
            # Readiness failure or a load-branch exception: record a
            # fallback end timestamp so callers always receive a numeric
            # window instead of None (readiness errors are reported via
            # ready_error; the window is empty).
            ended = time.time()
        _stop_nginx(nginx)
        _cleanup_runtime_directory(runtime_dir)

    return {
        "started": started,
        "ended": ended,
        "rss_series": rss_series,
        "scenario_metrics": scenario_metrics,
        "drain_delta": drain_delta,
        "monotonic": monotonic,
        "drain_samples": drain_samples,
        "peak_memory_bytes": peak_memory_bytes,
        "ready_error": ready_error,
    }


def _build_soak_record(
    manifest: dict,
    elapsed: float,
    per_scenario: list,
    session: dict,
) -> dict:
    peak_bytes = session.get("peak_memory_bytes")
    peak_observed = (
        isinstance(peak_bytes, int)
        and not isinstance(peak_bytes, bool)
        and peak_bytes > 0
    )
    return {
        "schema_version": RECORD_SCHEMA_VERSION,
        "candidate_sha": manifest["candidate_sha"],
        "run_id": f"soak-{int(time.time())}",
        "started_at": _format_utc_timestamp(session["started"]),
        "finished_at": _format_utc_timestamp(session["ended"]),
        "duration_seconds": round(elapsed, 1),
        "concurrency": manifest["concurrency"],
        "per_scenario": per_scenario,
        "rss_time_series": session["rss_series"],
        "worker_rss_drain_delta_kb": session["drain_delta"],
        "worker_rss_drain_samples": session["drain_samples"],
        "monotonic_growth_after_drain": session["monotonic"],
        # The gauge is a run-wide high-water mark: every successful
        # conversion (streaming AND full-buffer) publishes its peak
        # working-set estimate into the shared field via a CAS max, so a
        # positive sample certifies a per-request peak for the whole run.
        # Zero/None means no conversion completed at all — a genuine
        # evidence failure, not an instrumentation gap.
        "module_managed_peak_observed": peak_observed,
        "per_request_peak_bytes": peak_bytes if peak_observed else None,
        # v1 schema field name is historical (streaming-only era); the
        # value is the run-wide high-water mark covering streaming AND
        # full-buffer conversions, matching the gauge semantics above.
        "last_streaming_peak_estimate_bytes": peak_bytes,
        "errors": [],
        "status": "pass",
    }


def _soak_failures(
    record: dict, manifest: dict, elapsed: float, ready_error: str | None
) -> list[str]:
    """Return blocking failures for the soak qualification record.

    The module-managed per-request peak gauge is a run-wide high-water
    mark covering streaming AND full-buffer conversions, so a missing
    observation means no conversion completed — a hard evidence failure.
    Actual limit violations (peak above ceiling, missing ceilings,
    malformed values) remain blocking.
    """
    failures: list[str] = []
    if ready_error:
        failures.append(ready_error)
    if elapsed < manifest["duration_minutes"] * 60 * 0.95:
        failures.append(f"duration {elapsed}s below floor")
    if any(
        not isinstance(s.get("error_rate"), (int, float))
        or s.get("error_rate", 0.0) > 0.0
        for s in record["per_scenario"]
    ):
        failures.append("error_rate != 0")
    if record["monotonic_growth_after_drain"]:
        failures.append("monotonic RSS growth after drain")
    rss_issue = _rss_evidence_issue(record)
    if rss_issue:
        failures.append(rss_issue)
    peak_issue = _peak_memory_issue(record, manifest)
    if peak_issue:
        failures.append(peak_issue)
    return failures


def real_main(args: argparse.Namespace) -> int:
    manifest = load_manifest(args.manifest)
    expected_sha = _expected_candidate_sha(args)
    if expected_sha is not None and manifest["candidate_sha"] != expected_sha:
        print(
            "ERROR: stale-digest: soak manifest candidate_sha "
            f"{manifest['candidate_sha']} != expected candidate {expected_sha}",
            file=sys.stderr,
        )
        return 1
    skip_result = handle_missing_nginx(args, manifest)
    if skip_result is not None:
        return skip_result

    module_so = os.environ.get("MODULE_SO", "")
    base_url = f"http://127.0.0.1:{SOAK_PORT}"
    try:
        session = _run_soak_session(base_url, manifest, module_so)
    except (ValueError, RuntimeError) as exc:
        # A failed precondition the soak refuses to run under is a qualification
        # failure, not a crash: the worker did not drop privileges (ValueError),
        # no unprivileged account exists to drop to (RuntimeError), or the tree is
        # unreachable. The session already tore NGINX down, so record the reason
        # and exit 1 rather than propagating a traceback with no record written.
        print(f"ERROR: soak failure: {exc}", file=sys.stderr)
        # A refused run has no measurements; the record still has to satisfy the
        # schema so the release evidence names the reason instead of going missing.
        stamp = time.time()
        record = _build_soak_record(
            manifest,
            0.0,
            [],
            {
                "started": stamp,
                "ended": stamp,
                "rss_series": [],
                "drain_delta": None,
                "drain_samples": [],
                "monotonic": False,
                "ready_error": str(exc),
            },
        )
        record["status"] = "fail"
        record["errors"] = [str(exc)]
        _write_record(record, args)
        return 1

    per_scenario = build_scenario_metrics(session["scenario_metrics"])
    elapsed = session["ended"] - session["started"]
    record = _build_soak_record(manifest, elapsed, per_scenario, session)
    failures = []
    try:
        # Real-mode records must satisfy the same scenario-row checks as
        # fixture records (missing scenarios, non-pass status, error_rate,
        # positive completed_requests); run BEFORE the soak-failure pass so
        # malformed error_rate values are classified here instead of
        # surfacing as TypeError inside _soak_failures.
        _check_scenario_rows(record, manifest)
    except SoakScenarioValidationError as exc:
        failures.append(str(exc))
    soak_failures = _soak_failures(
        record, manifest, elapsed, session["ready_error"]
    )
    failures.extend(soak_failures)
    if failures:
        record["status"] = "fail"
        record["errors"] = failures
    _write_record(record, args)
    if failures:
        for failure in failures:
            print(f"ERROR: soak failure: {failure}", file=sys.stderr)
        return 1
    print(f"PASS: soak qualification completed ({elapsed:.0f}s, {manifest['concurrency']} concurrent)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Soak qualification gate")
    parser.add_argument("--mode", choices=["real", "verify", "fixture"], default="real")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    parser.add_argument(
        "--record", default=str(DEFAULT_RECORD.relative_to(REPO_ROOT))
    )
    parser.add_argument(
        "--record-input", default=None,
        help="existing evidence to check in verify or fixture mode",
    )
    parser.add_argument("--output", default=None)
    parser.add_argument("--allow-skip-soak", action="store_true")
    parser.add_argument(
        "--candidate-sha",
        default=None,
        help=(
            "expected 40-hex candidate SHA; verify mode rejects a manifest or "
            "record bound to another commit"
        ),
    )
    parser.add_argument(
        "--git-head",
        action="store_true",
        help="require the candidate manifest SHA to equal git HEAD",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """
    Run a measurement or validate an existing qualification record.

    Parameters:
        argv: Optional command-line arguments. Uses process arguments when omitted.

    Returns:
        0 on success, 1 for operational or qualification errors, or 2 when a
        record validation mode is missing its required input.
    """
    args = build_parser().parse_args(argv)
    try:
        if args.mode in ("fixture", "verify"):
            if not args.record_input:
                print(f"ERROR: {args.mode} mode requires --record-input", file=sys.stderr)
                return 2
            return record_main(args)
        return real_main(args)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
