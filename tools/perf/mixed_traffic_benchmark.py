#!/usr/bin/env python3
"""Measure HTML and Markdown latency under representative mixed workloads.

The canonical eight-scenario benchmark and the module-overhead comparison both
send one representation at a time.  Real traffic does not: a site enables the
module for Markdown clients and keeps serving HTML to everyone else from the
same worker.  This tool answers the question those runs cannot: does converting
a minority of requests degrade the ordinary HTML requests that share the
worker?

Method:

* one image, one NGINX build, one module digest, one fixture per arm;
* the module is loaded and the filter is on for every arm, including the
  pure-HTML control, so residency cost is constant and only the workload mix
  changes between arms;
* the request plan carries exact proportions (not a random draw), shuffled with
  a recorded seed, so a rerun issues the same sequence;
* HTML and Markdown results are collected and summarised separately;
* the control arm (100% HTML) is the reference for the degradation ratios.

This is measurement, not a gate.  It records ratios and lets a maintainer
decide whether they justify an acceptance threshold; inventing one here would
turn noise on a shared machine into a release verdict.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import itertools
import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time

REPO_ROOT = Path(__file__).resolve().parents[2]
# Import the shared helpers through the package path, not the script directory:
# a second module instance loaded as ``docker_module_benchmark`` would carry its
# own REPO_ROOT and its own monkeypatch surface, so a test or caller that adjusts
# one copy would silently leave the other in place.
sys.path.insert(0, str(REPO_ROOT))
from tools.perf.docker_module_benchmark import (  # noqa: E402
    ARM_LOADED_FILTER_ON,
    HTML,
    HTML_TYPE,
    MARKDOWN,
    MARKDOWN_TYPE,
    MODULE,
    arm_configuration,
    docker,
    percentiles,
    request,
    resolve_local_image,
    resources,
    validate_image_reference,
    validate_report_path,
    write_report_json,
)

DEFAULT_MIXES = ("95:5", "80:20", "50:50")
CONTROL_MIX = "100:0"
CONFIG = """{load_module}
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
        {filter_directive}
    }}
}}
"""


def parse_mix(text):
    """Parse an ``HTML:MARKDOWN`` ratio into two non-negative fractions."""
    parts = text.split(":")
    if len(parts) != 2 or not all(part.strip().isdigit() for part in parts):
        raise argparse.ArgumentTypeError(
            f"expected HTML:MARKDOWN integer ratio, got {text!r}"
        )
    html_share, markdown_share = (int(part) for part in parts)
    if html_share + markdown_share <= 0:
        raise argparse.ArgumentTypeError(f"ratio {text!r} describes no requests")
    return html_share, markdown_share


def mix_label(html_share, markdown_share):
    """Return the report key for one ratio."""
    return f"{html_share}_{markdown_share}"


def build_plan(requests, html_share, markdown_share, seed):
    """Return one deterministic request plan with exact proportions."""
    total = html_share + markdown_share
    html_count = round(requests * html_share / total)
    plan = [HTML_TYPE] * html_count + [MARKDOWN_TYPE] * (requests - html_count)
    random.Random(seed).shuffle(plan)
    return plan


def expected_type(accept):
    """Return the media type the loaded-and-enabled arm must serve."""
    return MARKDOWN_TYPE if accept == MARKDOWN_TYPE else HTML_TYPE


def start_container(image_id, root):
    """Start one benchmark container with the module loaded and enabled."""
    configuration = arm_configuration(ARM_LOADED_FILTER_ON)
    config_path = root / "nginx.conf"
    config_path.write_text(
        CONFIG.format(html_type=HTML_TYPE, **configuration), encoding="utf-8"
    )
    # The container's unprivileged user must read this generated configuration.
    config_path.chmod(0o644)
    return docker(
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


def wait_until_ready(port):
    """Block until both representations are served as expected."""
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if request(port, HTML_TYPE, HTML_TYPE) and request(
            port, MARKDOWN_TYPE, MARKDOWN_TYPE
        ):
            return
        time.sleep(0.1)
    raise RuntimeError("NGINX did not serve both representations")


def issue_plan(port, plan, concurrency):
    """Issue every request in ``plan``; return per-representation samples."""
    counter = itertools.count()
    lock = threading.Lock()
    collected = {HTML_TYPE: [], MARKDOWN_TYPE: []}

    def worker():
        local = {HTML_TYPE: [], MARKDOWN_TYPE: []}
        while True:
            index = next(counter)
            if index >= len(plan):
                break
            accept = plan[index]
            local[accept].append(
                request(port, accept, expected_type(accept))
            )
        with lock:
            for accept, samples in local.items():
                collected[accept].extend(samples)

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        workers = [pool.submit(worker) for _ in range(concurrency)]
        for future in workers:
            future.result()
    return collected


def summarize_representation(samples, wall):
    """Summarise one representation's outcomes."""
    successful = [sample for sample in samples if sample is not None]
    return {
        "requests": len(samples),
        "succeeded": len(successful),
        "measured_requests_per_second": len(successful) / wall if wall else 0.0,
        "error_rate": (len(samples) - len(successful)) / len(samples)
        if samples
        else 0.0,
        "ttfb": percentiles(sample[0] for sample in successful),
        "latency": percentiles(sample[1] for sample in successful),
    }


def summarize_arm(samples, wall, cpu_usec_delta):
    """Summarise one arm across both representations."""
    per_representation = {
        accept.removeprefix("text/"): summarize_representation(group, wall)
        for accept, group in samples.items()
    }
    return {
        "measured_requests_per_second": sum(
            len(group) for group in samples.values()
        )
        / wall,
        "wall_seconds": wall,
        "cpu_usec_delta": cpu_usec_delta,
        "error_rate": max(
            (group["error_rate"] for group in per_representation.values()),
            default=0.0,
        ),
        **per_representation,
    }


def measure_arm(image_id, root, plan, concurrency):
    """Run one arm in its own container and return its measurements."""
    container = start_container(image_id, root)
    try:
        port = int(docker("port", "--", container, "8080/tcp").rsplit(":", 1)[1])
        wait_until_ready(port)
        before = resources(container)
        started = time.perf_counter()
        samples = issue_plan(port, plan, concurrency)
        wall = time.perf_counter() - started
        after = resources(container)
        return summarize_arm(
            samples, wall, after["container_cpu_usec"] - before["container_cpu_usec"]
        )
    except Exception as error:  # noqa: BLE001 - re-raised with container logs
        raise RuntimeError(
            f"mixed traffic arm failed: {docker('logs', '--', container)}"
        ) from error
    finally:
        docker("rm", "--force", "--", container)


def ratio(value, baseline):
    """Return ``value / baseline`` or ``None`` when the baseline is unusable."""
    if not baseline or value is None:
        return None
    return value / baseline


def degradation(mixed, control):
    """Return HTML-only ratios of one mixed arm against the pure-HTML control."""
    if not control.get("html"):
        return {}
    baseline = control["html"]
    arm = mixed["html"]
    return {
        "html_throughput_ratio": ratio(
            arm["measured_requests_per_second"],
            baseline["measured_requests_per_second"],
        ),
        "html_p95_latency_ratio": ratio(
            arm["latency"].get("p95_ms"), baseline["latency"].get("p95_ms")
        ),
        "html_p99_latency_ratio": ratio(
            arm["latency"].get("p99_ms"), baseline["latency"].get("p99_ms")
        ),
        "html_p95_ttfb_ratio": ratio(
            arm["ttfb"].get("p95_ms"), baseline["ttfb"].get("p95_ms")
        ),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--image",
        required=True,
        type=validate_image_reference,
        help="Local official NGINX module image",
    )
    parser.add_argument(
        "--mix",
        type=parse_mix,
        action="append",
        default=None,
        help=f"HTML:MARKDOWN ratio to measure (repeatable, default {DEFAULT_MIXES})",
    )
    parser.add_argument("--requests", type=int, default=2000)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--seed", type=int, default=20261214)
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="New JSON report path within the checkout",
    )
    args = parser.parse_args(argv)
    if (
        not 1 <= args.concurrency <= 64
        or not args.concurrency <= args.requests <= 100_000
    ):
        parser.error("require 1-64 concurrent clients and concurrency-100000 requests")

    mixes = args.mix or [parse_mix(text) for text in DEFAULT_MIXES]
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

    arms = {}
    with TemporaryDirectory(prefix="nginx-mixed-traffic-") as temporary:
        root = Path(temporary).resolve()
        root.chmod(0o755)
        fixture_path = root / "fixture.html"
        fixture_path.write_bytes(HTML)
        fixture_path.chmod(0o644)
        # The control arm is pure HTML: it is the reference a mixed arm's HTML
        # latency is compared against, so it must carry HTML traffic only.
        planned = [(args.requests, 0)] + mixes
        for html_share, markdown_share in planned:
            label = mix_label(html_share, markdown_share)
            plan = build_plan(
                args.requests, html_share, markdown_share, args.seed
            )
            arms[label] = {
                "html_share": html_share / (html_share + markdown_share),
                "markdown_share": markdown_share
                / (html_share + markdown_share),
                **measure_arm(image_id, root, plan, args.concurrency),
            }

    control_label = mix_label(args.requests, 0)
    control = arms[control_label]
    for label, arm in arms.items():
        arm["html_degradation_vs_control"] = (
            {} if label == control_label else degradation(arm, control)
        )

    report = {
        "measured_utc": datetime.now(timezone.utc).isoformat(),
        "tool": "tools/perf/mixed_traffic_benchmark.py",
        "image_id": image_id,
        "image_repo_digests": image["RepoDigests"],
        "architecture": image["Architecture"],
        "module_sha256": module_digest,
        "fixture_sha256": hashlib.sha256(HTML).hexdigest(),
        "markdown_fixture_sha256": hashlib.sha256(MARKDOWN).hexdigest(),
        "docker_server": json.loads(docker("version", "--format", "{{json .Server}}")),
        "module_mode": ARM_LOADED_FILTER_ON,
        "streaming_policy": "unset (module default)",
        "cpu_limit": 1,
        "memory_limit_bytes": 256 * 1024 * 1024,
        "requests_per_arm": args.requests,
        "concurrency": args.concurrency,
        "plan_seed": args.seed,
        "control_arm": control_label,
        "arms": arms,
    }
    try:
        write_report_json(args.output, report)
    except FileExistsError:
        parser.error(f"report path already exists: {args.output}")
    except ValueError as error:
        parser.error(str(error))
    return int(any(arm["error_rate"] for arm in arms.values()))


if __name__ == "__main__":
    raise SystemExit(main())
