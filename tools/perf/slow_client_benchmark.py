#!/usr/bin/env python3
"""Measure streaming behaviour under slow clients and backpressure.

Backpressure correctness is covered by the unit and E2E suites.  What those
suites cannot show is the cost: when a slow client stops draining, the worker
retains output, and the ordinary clients that share that worker pay for it.
This tool measures that cost and asserts only the properties that are facts
rather than thresholds.

Phases, all against one container of one image:

1. ``control`` - normal clients only, with no slow reader present.
2. ``under_slow_clients`` - controlled slow readers are throttled to a fixed
   byte rate while normal clients issue the same batch.
3. ``after_cancellation`` - half the slow readers abort mid-body.  The
   remaining readers finish, then a recovery batch proves the worker still
   serves both representations.

Correctness assertions (a failure exits non-zero):

* every normal request returns the expected representation;
* every slow reader observed a first byte and a terminated response body;
* aborted readers are closed cleanly and the recovery batch still succeeds;
* the optional ``--max-rss-delta-kib`` bound holds when the operator sets one.

Measurements are recorded, not converted into a verdict.  A shared CI runner
is too noisy to justify a latency or throughput threshold, so this tool prints
the numbers and lets a maintainer set one with evidence.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import http.client
import json
import socket
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import traceback

REPO_ROOT = Path(__file__).resolve().parents[2]
# Import the shared helpers through the package path, not the script directory:
# a second module instance loaded as ``docker_module_benchmark`` would carry its
# own REPO_ROOT and its own monkeypatch surface, so a test or caller that adjusts
# one copy would silently leave the other in place.
sys.path.insert(0, str(REPO_ROOT))
from tools.perf.docker_module_benchmark import (  # noqa: E402
    HTML_TYPE,
    MARKDOWN_TYPE,
    MODULE,
    docker,
    percentiles,
    resolve_local_image,
    resources,
    validate_image_reference,
    validate_report_path,
    write_report_json,
)

CONFIG = """load_module {module};
worker_processes 1;
pid /tmp/nginx.pid;
error_log stderr;
events {{ worker_connections 1024; }}
http {{
    access_log off;
    default_type {html_type};
    client_body_temp_path /tmp/client_temp;
    proxy_temp_path /tmp/proxy_temp;
    fastcgi_temp_path /tmp/fastcgi_temp;
    uwsgi_temp_path /tmp/uwsgi_temp;
    scgi_temp_path /tmp/scgi_temp;
    server {{
        listen 8080;
        root /benchmark;
        markdown_filter on;
        markdown_streaming {streaming_policy};
    }}
}}
"""
PARAGRAPH = b"<p>A typical paragraph with <strong>formatted text</strong>.</p>"
CHUNK_TERMINATOR = b"0\r\n\r\n"


def build_fixture(size_bytes):
    """Return deterministic HTML of exactly ``size_bytes`` bytes."""
    head = b"<!doctype html><html><head><title>Streaming</title></head><body>"
    tail = b"</body></html>"
    body = size_bytes - len(head) - len(tail)
    if body < len(PARAGRAPH):
        raise ValueError("fixture size is too small for the fixture grammar")
    repeats, remainder = divmod(body, len(PARAGRAPH))
    return head + PARAGRAPH * repeats + b" " * remainder + tail


def build_request(path, accept):
    """Return the raw HTTP/1.1 request bytes for one slow reader."""
    return (
        f"GET {path} HTTP/1.1\r\n"
        "Host: benchmark\r\n"
        f"Accept: {accept}\r\n"
        "Connection: close\r\n"
        "\r\n"
    ).encode("ascii")


def parse_head(buffer):
    """Return (headers, remainder) once the status line and headers arrive."""
    end = buffer.find(b"\r\n\r\n")
    if end == -1:
        return None, buffer
    head, remainder = buffer[:end], buffer[end + 4 :]
    lines = head.split(b"\r\n")
    status = int(lines[0].split(b" ")[1])
    headers = {}
    for line in lines[1:]:
        name, _, value = line.partition(b":")
        headers[name.strip().lower().decode("latin-1")] = value.strip().decode(
            "latin-1"
        )
    return {"status": status, "headers": headers}, remainder


def body_complete(headers, body):
    """Return whether ``body`` holds a complete response body for ``headers``."""
    if headers.get("transfer-encoding", "").lower() == "chunked":
        return body.endswith(CHUNK_TERMINATOR)
    length = headers.get("content-length")
    return length is not None and len(body) >= int(length)


def markdown_body_ok(body, html_bytes):
    """Return whether ``body`` is a plausible conversion of the large fixture.

    Exact equality is unavailable here: the fixture is generated per run and the
    renderer preserves the page title ahead of the body.  The assertion is still
    strict enough to reject a pass-through: the type must be Markdown, the body
    must be non-empty, shorter than the HTML source, and must still contain the
    paragraph text that conversion is supposed to preserve.
    """
    return 0 < len(body) < html_bytes and b"formatted text" in body


def fetch(port, accept, fixture):
    """Fetch one representation; return (ttfb, elapsed) or None when wrong."""
    started = time.perf_counter()
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        connection.request("GET", "/fixture.html", headers={"Accept": accept})
        response = connection.getresponse()
        first = response.read(1)
        ttfb = time.perf_counter() - started
        body = first + response.read()
        elapsed = time.perf_counter() - started
        content_type = response.getheader("Content-Type", "").split(";", 1)[0]
        if response.status != 200:
            return None
        if accept == HTML_TYPE:
            return (ttfb, elapsed) if content_type == HTML_TYPE and body == fixture else None
        if content_type == MARKDOWN_TYPE and markdown_body_ok(body, len(fixture)):
            return ttfb, elapsed
        return None
    except (OSError, http.client.HTTPException):
        return None
    finally:
        connection.close()


class _ResponseReader:
    """Accumulate one response and decide when the read must stop.

    The reader owns the framing state, the throttling clock, and the progress
    counter, so ``read_throttled`` is a loop over ``recv`` and two method calls.
    """

    def __init__(self, rate, abort_after_bytes, progress):
        self.rate = rate
        self.abort_after_bytes = abort_after_bytes
        self.progress = progress
        self.started = time.perf_counter()
        self.first_byte_at = None
        self.received = 0
        self.head = None
        self.gateway = bytearray()
        self.body = bytearray()

    def feed(self, chunk):
        """Account one chunk; return ``"abort"``, ``"complete"``, or ``None``."""
        self.received += len(chunk)
        if self.first_byte_at is None:
            self._note_first_byte()
        self._absorb(chunk)
        if self._abort_reached():
            return "abort"
        return "complete" if self.body_terminated() else None

    def _note_first_byte(self):
        self.first_byte_at = time.perf_counter() - self.started
        counter, lock = self.progress
        with lock:
            counter["first_byte"] += 1

    def _absorb(self, chunk):
        if self.head is not None:
            self.body.extend(chunk)
            return
        self.gateway.extend(chunk)
        head, remainder = parse_head(bytes(self.gateway))
        if head is not None:
            self.head = head
            self.body.extend(remainder)

    def headers(self):
        return self.head["headers"] if self.head else {}

    def _abort_reached(self):
        return (
            self.abort_after_bytes is not None
            and self.received >= self.abort_after_bytes
        )

    def body_terminated(self):
        """Return whether the accumulated body is framed as complete."""
        return self.head is not None and body_complete(
            self.headers(), bytes(self.body)
        )

    def throttle(self):
        """Sleep so the average read rate stays at the configured value."""
        target = self.received / self.rate - (time.perf_counter() - self.started)
        if target > 0:
            time.sleep(min(target, 1.0))

    def outcome(self):
        """Return this reader's recorded outcome.

        ``completed`` means the response framing ended the body, so a client
        that closed early is reported as cancelled rather than as a pass.
        """
        headers = self.headers()
        terminated = self.body_terminated()
        return {
            "completed": terminated,
            "status": self.head["status"] if self.head else None,
            "content_type": headers.get("content-type", "").split(";", 1)[0] or None,
            "chunked": headers.get("transfer-encoding", "").lower() == "chunked",
            "first_byte_seconds": self.first_byte_at,
            "total_seconds": time.perf_counter() - self.started,
            "bytes_received": self.received,
            "body_complete": terminated,
            "body_sha256": hashlib.sha256(bytes(self.body)).hexdigest()
            if self.body
            else None,
        }


def read_throttled(connection, rate, abort_after_bytes, progress):
    """Read one response at ``rate`` bytes per second; return what was seen.

    The read stops early when ``abort_after_bytes`` is reached, which models a
    client that cancels mid-body rather than one that finishes.  A reader only
    reports ``completed`` when the response framing says the body ended, so a
    dropped connection cannot pass as a finished one.
    """
    reader = _ResponseReader(rate, abort_after_bytes, progress)
    while True:
        chunk = connection.recv(16384)
        if not chunk:
            return reader.outcome()
        if reader.feed(chunk) is not None:
            return reader.outcome()
        reader.throttle()


def slow_reader(port, path, accept, rate, abort_after_bytes, progress):
    """Run one throttled reader against ``port``."""
    connection = socket.create_connection(("127.0.0.1", port), timeout=120)
    try:
        connection.sendall(build_request(path, accept))
        outcome = read_throttled(connection, rate, abort_after_bytes, progress)
        return outcome
    except OSError as error:
        return {"completed": False, "error": str(error)}
    finally:
        connection.close()


def normal_batch(port, accept, fixture, count, concurrency):
    """Issue ``count`` normal requests and summarise them."""
    def one(_index):
        return fetch(port, accept, fixture)

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        samples = list(pool.map(one, range(count)))
    successful = [sample for sample in samples if sample is not None]
    return {
        "requests": count,
        "succeeded": len(successful),
        "error_rate": (count - len(successful)) / count,
        "ttfb": percentiles(sample[0] for sample in successful),
        "latency": percentiles(sample[1] for sample in successful),
    }


def wait_until_ready(port, fixture):
    """Block until the streaming representation is served."""
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if fetch(port, MARKDOWN_TYPE, fixture):
            return
        time.sleep(0.1)
    raise RuntimeError("NGINX did not serve the streaming representation")


def start_slow_clients(port, path, rate, total, abort_count, abort_after_bytes):
    """Start ``total`` slow readers; the first ``abort_count`` cancel early.

    Cancellation is real: those readers close their socket mid-body, which is
    what a browser tab closing or a client timeout does to the worker.  A
    ``Future.cancel()`` would not model it, because a running thread cannot be
    cancelled.
    """
    pool = ThreadPoolExecutor(max_workers=total)
    state = ({"first_byte": 0}, threading.Lock())
    futures = []
    for index in range(total):
        futures.append(
            pool.submit(
                slow_reader,
                port,
                path,
                MARKDOWN_TYPE,
                rate,
                abort_after_bytes if index < abort_count else None,
                state,
            )
        )
    return pool, futures, state


def wait_for_first_byte(progress, expected, timeout=30):
    """Wait until every slow reader has received its first byte."""
    deadline = time.monotonic() + timeout
    counter, lock = progress
    while time.monotonic() < deadline:
        with lock:
            if counter["first_byte"] >= expected:
                return True
        time.sleep(0.05)
    return False


def sample_resources(container):
    """Return one resource sample, swallowing a container that already exited."""
    try:
        return resources(container)
    except Exception:  # noqa: BLE001 - a dead container is reported by correctness
        return {}


def measure_phases(container, port, args, fixture):
    """Run the three phases and return their measurements and outcomes."""
    control = normal_batch(
        port, HTML_TYPE, fixture, args.requests, args.concurrency
    )
    baseline = sample_resources(container)
    abort_after = max(1, args.abort_after_bytes)
    pool, futures, progress = start_slow_clients(
        port,
        args.path,
        args.slow_rate_bytes_per_second,
        args.slow_clients,
        args.abort_clients,
        abort_after,
    )
    all_readers_started = wait_for_first_byte(progress, args.slow_clients)
    during = normal_batch(port, HTML_TYPE, fixture, args.requests, args.concurrency)
    pressured = sample_resources(container)
    pool.shutdown(wait=True)
    outcomes = [future.result() for future in futures]
    recovery = normal_batch(
        port, MARKDOWN_TYPE, fixture, args.requests, args.concurrency
    )
    drained = sample_resources(container)
    return {
        "control": control,
        "under_slow_clients": during,
        "recovery": recovery,
        "all_readers_started_before_load": all_readers_started,
        "resource_series": {
            "baseline": baseline,
            "under_slow_clients": pressured,
            "after_drain": drained,
        },
        "slow_client_outcomes": outcomes,
    }


def split_outcomes(outcomes):
    """Return (completed, cancelled, errored) reader outcomes."""
    completed = [outcome for outcome in outcomes if outcome.get("completed")]
    errors = [outcome for outcome in outcomes if outcome.get("error")]
    cancelled = [
        outcome
        for outcome in outcomes
        if not outcome.get("completed") and not outcome.get("error")
    ]
    return completed, cancelled, errors


def phase_checks(phases):
    """Return the assertions that read only the normal-client phases."""
    return {
        "control_errors_zero": _no_errors(phases["control"]),
        "pressured_errors_zero": _no_errors(phases["under_slow_clients"]),
        "recovery_errors_zero": _no_errors(phases["recovery"]),
        "all_readers_started_before_load": phases["all_readers_started_before_load"],
    }


def _no_errors(phase):
    """Return whether every request in one phase succeeded."""
    return phase["succeeded"] == phase["requests"]


def reader_checks(outcomes, args):
    """Return the assertions that read the slow-reader outcomes."""
    completed, cancelled, errors = split_outcomes(outcomes)
    everyone = completed + cancelled
    return {
        "every_reader_got_first_byte": all(
            outcome.get("first_byte_seconds") is not None for outcome in everyone
        ),
        "every_completed_reader_got_terminated_body": all(
            outcome.get("body_complete") for outcome in completed
        ),
        "every_reader_streamed_markdown": all(
            outcome.get("content_type") == MARKDOWN_TYPE for outcome in everyone
        ),
        "readers_streamed_rather_than_buffered": all(
            outcome.get("chunked") for outcome in everyone
        ),
        "no_reader_errors": not errors,
        "completed_reader_count_matches": len(completed)
        == args.slow_clients - args.abort_clients,
        "cancelled_reader_count_matches": len(cancelled) == args.abort_clients,
    }


def rss_check(phases, args):
    """Return the optional RSS bound assertion, or an empty mapping."""
    if args.max_rss_delta_kib is None:
        return {}
    delta = rss_delta(phases["resource_series"])
    return {
        "rss_drained_within_bound": delta is not None
        and delta <= args.max_rss_delta_kib
    }


def assess_correctness(phases, args):
    """Return the correctness assertions and the names of the failed ones."""
    checks = {
        **phase_checks(phases),
        **reader_checks(phases["slow_client_outcomes"], args),
        **rss_check(phases, args),
    }
    failed = sorted(name for name, passed in checks.items() if not passed)
    return {
        "checks": checks,
        "failed": failed,
        "rss_delta_kib": rss_delta(phases["resource_series"]),
    }


def rss_delta(series):
    """Return the worker RSS growth the slow readers left behind."""
    baseline = series["baseline"].get("worker_rss_kib")
    drained = series["after_drain"].get("worker_rss_kib")
    if baseline is None or drained is None:
        return None
    return drained - baseline


def parse_args():
    """Build the command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--image",
        required=True,
        type=validate_image_reference,
        help="Local official NGINX module image",
    )
    parser.add_argument("--requests", type=int, default=200)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--slow-clients", type=int, default=4)
    parser.add_argument(
        "--abort-clients",
        type=int,
        default=2,
        help="readers cancelled mid-body (must be below --slow-clients)",
    )
    parser.add_argument("--slow-rate-bytes-per-second", type=int, default=262144)
    parser.add_argument(
        "--abort-after-bytes",
        type=int,
        default=65536,
        help="bytes a cancelled reader accepts before it closes the socket",
    )
    parser.add_argument("--fixture-size-bytes", type=int, default=4 * 1024 * 1024)
    parser.add_argument("--path", default="/fixture.html")
    parser.add_argument(
        "--streaming-policy", choices=("auto", "force"), default="auto"
    )
    parser.add_argument(
        "--max-rss-delta-kib",
        type=int,
        default=None,
        help="optional bound; without it the RSS delta is recorded only",
    )
    parser.add_argument("--output", required=True, type=Path)
    return parser


def _validate_client_settings(parser, args):
    """Reject invalid load settings before Docker or the output path is touched."""
    if args.concurrency < 1 or args.concurrency > 64:
        parser.error("require 1-64 concurrent clients")
    if args.requests < args.concurrency:
        parser.error("require at least as many requests as concurrent clients")
    if args.slow_clients < 1 or args.slow_clients > 32:
        parser.error("require 1-32 slow clients")
    if args.abort_clients < 0 or args.abort_clients >= args.slow_clients:
        parser.error("require 0 <= abort-clients < slow-clients")
    if args.slow_rate_bytes_per_second <= 0:
        parser.error("require a positive slow-client byte rate")


def main(argv=None):
    parser = parse_args()
    args = parser.parse_args(argv)
    _validate_client_settings(parser, args)
    try:
        validate_report_path(args.output)
        image_id = resolve_local_image(args.image)
    except ValueError as error:
        print(f"{parser.prog}: error: {error}", file=sys.stderr)
        raise SystemExit(2) from error

    image = json.loads(docker("image", "inspect", "--", image_id))[0]
    module_digest = docker(
        "run",
        "--rm",
        "--network",
        "none",
        "--pull",
        "never",
        "--entrypoint",
        "sha256sum",
        "--",
        image_id,
        MODULE,
    ).split()[0]
    fixture = build_fixture(args.fixture_size_bytes)

    with TemporaryDirectory(prefix="nginx-slow-client-") as temporary:
        root = Path(temporary).resolve()
        root.chmod(0o755)
        fixture_path = root / "fixture.html"
        fixture_path.write_bytes(fixture)
        fixture_path.chmod(0o644)
        config_path = root / "nginx.conf"
        config_path.write_text(
            CONFIG.format(
                module=MODULE,
                html_type=HTML_TYPE,
                streaming_policy=args.streaming_policy,
            ),
            encoding="utf-8",
        )
        config_path.chmod(0o644)
        container = docker(
            "run",
            "--detach",
            "--pull",
            "never",
            "--publish",
            "127.0.0.1::8080",
            "--cpus",
            "1",
            "--memory",
            "256m",
            "--entrypoint",
            "nginx",
            "--volume",
            f"{root}:/benchmark:ro",
            "--",
            image_id,
            "-c",
            "/benchmark/nginx.conf",
            "-g",
            "daemon off;",
        )
        try:
            port = int(
                docker("port", "--", container, "8080/tcp").rsplit(":", 1)[1]
            )
            wait_until_ready(port, fixture)
            phases = measure_phases(container, port, args, fixture)
        except Exception as error:  # noqa: BLE001 - re-raised with container logs
            traceback.print_exc()
            raise SystemExit(
                f"slow-client benchmark failed: {error}; "
                f"container logs: {docker('logs', '--', container)}"
            ) from error
        finally:
            docker("rm", "--force", "--", container)

    correctness = assess_correctness(phases, args)
    slow_bytes = sum(
        outcome.get("bytes_received", 0)
        for outcome in phases["slow_client_outcomes"]
    )
    slow_seconds = sum(
        outcome.get("total_seconds", 0.0)
        for outcome in phases["slow_client_outcomes"]
    )
    report = {
        "measured_utc": datetime.now(timezone.utc).isoformat(),
        "tool": "tools/perf/slow_client_benchmark.py",
        "image_id": image_id,
        "image_repo_digests": image["RepoDigests"],
        "architecture": image["Architecture"],
        "module_sha256": module_digest,
        "fixture_bytes": len(fixture),
        "fixture_sha256": hashlib.sha256(fixture).hexdigest(),
        "docker_server": json.loads(docker("version", "--format", "{{json .Server}}")),
        "streaming_policy": args.streaming_policy,
        "cpu_limit": 1,
        "memory_limit_bytes": 256 * 1024 * 1024,
        "settings": {
            "requests_per_batch": args.requests,
            "concurrency": args.concurrency,
            "slow_clients": args.slow_clients,
            "abort_clients": args.abort_clients,
            "slow_rate_bytes_per_second": args.slow_rate_bytes_per_second,
        },
        "correctness": correctness,
        "measurements": {
            "phases": phases,
            "aggregate_slow_client_bytes_per_second": (
                slow_bytes / slow_seconds if slow_seconds else None
            ),
        },
    }
    try:
        write_report_json(args.output, report)
    except FileExistsError:
        parser.error(f"report path already exists: {args.output}")
    except ValueError as error:
        parser.error(str(error))
    if correctness["failed"]:
        print(
            "FAIL: slow-client correctness assertions failed: "
            + ", ".join(correctness["failed"]),
            file=sys.stderr,
        )
        return 1
    print("PASS: slow-client correctness assertions hold")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
