"""Compare HTML and Markdown requests on an official NGINX module image."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools"))
from lib.path_validation import (  # noqa: E402
    validate_filename_strict,
    validate_write_path_within_root,
)


MODULE = "/etc/nginx/modules/ngx_http_markdown_filter_module.so"
HTML_TYPE = "text/html"
MARKDOWN_TYPE = "text/markdown"
PARAGRAPH_COUNT = 100
HTML = (
    b"<!doctype html><html><head><title>Benchmark</title></head><body>"
    b"<h1>Benchmark fixture</h1>"
    + b"<p>A typical paragraph with <strong>formatted text</strong>.</p>"
    * PARAGRAPH_COUNT
    + b"</body></html>"
)
MARKDOWN = (
    b"# Benchmark fixture"
    + b"\n\nA typical paragraph with **formatted text**." * PARAGRAPH_COUNT
)
# The module is either absent from the worker, loaded but not converting, or
# loaded and converting.  "Loaded but disabled" is a distinct measurement
# target: it isolates the cost of a resident module and its handler hooks from
# the cost of conversion itself, which a filter-off arm cannot show if the
# module is also unloaded.  Conflating the two would attribute module
# residency cost to the conversion path.
ARM_UNLOADED = "unloaded"
ARM_LOADED_FILTER_OFF = "loaded-filter-off"
ARM_LOADED_FILTER_ON = "loaded-filter-on"
ARM_MODES = (ARM_UNLOADED, ARM_LOADED_FILTER_OFF, ARM_LOADED_FILTER_ON)
# Canonical arm set: the two-by-two HTML/Markdown x module-off/module-on
# comparison that existing reports and readers already know.
CANONICAL_ARMS = (
    ("html_off", HTML_TYPE, ARM_UNLOADED),
    ("html_on", HTML_TYPE, ARM_LOADED_FILTER_ON),
    ("markdown_off", MARKDOWN_TYPE, ARM_UNLOADED),
    ("markdown_on", MARKDOWN_TYPE, ARM_LOADED_FILTER_ON),
)
# Overhead-isolation arm set: every rung of the same image, same fixture
# ladder, with the conversion arm last so a reader can subtract it.
OVERHEAD_ARMS = (
    ("html_unloaded", HTML_TYPE, ARM_UNLOADED),
    ("html_loaded_filter_off", HTML_TYPE, ARM_LOADED_FILTER_OFF),
    ("html_loaded_filter_on", HTML_TYPE, ARM_LOADED_FILTER_ON),
    ("markdown_loaded_filter_on", MARKDOWN_TYPE, ARM_LOADED_FILTER_ON),
)
SCENARIO_SETS = {"canonical": CANONICAL_ARMS, "overhead": OVERHEAD_ARMS}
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
WORKER_RESOURCES = """
set -eu
read -r worker < /proc/1/task/1/children || test -n "$worker"
awk '/^VmRSS:/ { rss=$2 } /^VmHWM:/ { peak=$2 }
    END { if (rss == "" || peak == "") exit 1; print rss, peak }' "/proc/$worker/status"
awk '$1 == "usage_usec" { print $2; found=1 } END { if (!found) exit 1 }' /sys/fs/cgroup/cpu.stat
cat /sys/fs/cgroup/memory.peak
"""


def docker(*args):
    return subprocess.check_output(
        ["docker", *args], text=True, timeout=30, stderr=subprocess.STDOUT
    ).strip()


def validate_image_reference(value):
    match = re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:@/-]*", value)
    if match is None:
        raise argparse.ArgumentTypeError(
            "expected a Docker image reference or image ID"
        )
    return match.group()


def image_reference_alias(reference):
    for prefix in ("index.docker.io/", "docker.io/"):
        reference = reference.removeprefix(prefix)
    if reference.count("/") == 1:
        reference = reference.removeprefix("library/")
    return reference


def matches_local_image(reference, row):
    image_id = row["ID"]
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image_id):
        return False
    hex_id = reference.removeprefix("sha256:")
    if re.fullmatch(r"[a-f0-9]{1,64}", hex_id) and image_id[7:].startswith(hex_id):
        return True

    repository = image_reference_alias(row["Repository"])
    tag, digest = row["Tag"], row["Digest"]
    tagged = f"{repository}:{tag}"
    if tag != "<none>" and reference == tagged:
        return True
    if tag == "latest" and reference == repository:
        return True
    return digest != "<none>" and reference in (
        f"{repository}@{digest}",
        f"{tagged}@{digest}",
    )


def resolve_local_image(reference):
    # The CLI input only selects a row in Python. Docker receives its own ID.
    inventory = docker(
        "image", "ls", "--all", "--digests", "--no-trunc", "--format", "{{json .}}"
    )
    reference = image_reference_alias(reference)
    rows = map(json.loads, inventory.splitlines())
    matches = {row["ID"] for row in rows if matches_local_image(reference, row)}
    if len(matches) != 1:
        raise ValueError(
            "expected an unambiguous reference to an existing local Docker image"
        )
    return matches.pop()


def request(port, accept, expected):
    started = time.perf_counter()
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.request("GET", "/fixture.html", headers={"Accept": accept})
        response = connection.getresponse()
        first = response.read(1)
        ttfb = time.perf_counter() - started
        body = first + response.read()
        elapsed = time.perf_counter() - started
        content_type = response.getheader("Content-Type", "").split(";", 1)[0]
        # Some supported renderers preserve the page title ahead of the body.
        correct_body = (
            body == HTML
            if expected == HTML_TYPE
            else body.strip().removeprefix(b"Benchmark\n\n") == MARKDOWN
        )
        if response.status == 200 and content_type == expected and correct_body:
            return ttfb, elapsed
    except (OSError, http.client.HTTPException):
        return None
    finally:
        connection.close()
    return None


def wait_until_ready(port, accept, expected):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if request(port, accept, expected):
            return
        time.sleep(0.1)
    raise RuntimeError(f"NGINX did not serve the expected {expected} response")


def resources(container):
    rss_kib, peak_kib, cpu_usec, memory_peak = map(
        int, docker("exec", "--", container, "sh", "-c", WORKER_RESOURCES).split()
    )
    return {
        "worker_rss_kib": rss_kib,
        "worker_peak_rss_kib": peak_kib,
        "container_cpu_usec": cpu_usec,
        "container_peak_memory_bytes": memory_peak,
    }


def percentiles(seconds):
    durations = sorted(seconds)
    if not durations:
        return {}
    return {
        f"p{p}_ms": durations[math.ceil(len(durations) * p / 100) - 1] * 1000
        for p in (50, 95, 99)
    }


def measure(container, port, accept, expected, requests, concurrency):
    wait_until_ready(port, accept, expected)
    before = resources(container)
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        samples = list(
            pool.map(lambda _: request(port, accept, expected), range(requests))
        )
    wall = time.perf_counter() - started
    after = resources(container)
    successful = [sample for sample in samples if sample is not None]
    return {
        "expected_content_type": expected,
        "requests_per_second": len(successful) / wall,
        "error_rate": (requests - len(successful)) / requests,
        "ttfb": percentiles(sample[0] for sample in successful),
        "latency": percentiles(sample[1] for sample in successful),
        "cpu_usec_delta": after.pop("container_cpu_usec")
        - before["container_cpu_usec"],
        "worker_rss_before_kib": before["worker_rss_kib"],
        **after,
    }


def arm_configuration(mode):
    """Return the NGINX configuration fragment that realises one arm mode."""
    if mode == ARM_UNLOADED:
        return {"load_module": "", "filter_directive": ""}
    if mode == ARM_LOADED_FILTER_OFF:
        return {
            "load_module": f"load_module {MODULE};",
            # Written out rather than omitted so the arm cannot silently become
            # "unloaded" if the module ever changes its default.
            "filter_directive": "markdown_filter off;",
        }
    if mode == ARM_LOADED_FILTER_ON:
        return {
            "load_module": f"load_module {MODULE};",
            "filter_directive": "markdown_filter on;",
        }
    raise ValueError(f"unsupported arm mode: {mode!r}")


def expected_type(mode, accept):
    """Return the media type a correctly configured arm must serve."""
    if mode == ARM_LOADED_FILTER_ON and accept == MARKDOWN_TYPE:
        return MARKDOWN_TYPE
    return HTML_TYPE


def scenario(image_id, root, mode, accept, requests, concurrency):
    expected = expected_type(mode, accept)
    config = CONFIG.format(
        html_type=HTML_TYPE, **arm_configuration(mode)
    )
    config_path = root / "nginx.conf"
    config_path.write_text(config, encoding="utf-8")
    # The container's unprivileged user must read this generated configuration.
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
        port = int(docker("port", "--", container, "8080/tcp").rsplit(":", 1)[1])
        return measure(container, port, accept, expected, requests, concurrency)
    except (subprocess.CalledProcessError, RuntimeError) as error:
        raise RuntimeError(
            f"NGINX benchmark failed: {docker('logs', '--', container)}"
        ) from error
    finally:
        docker("rm", "--force", "--", container)


def validate_report_path(path):
    """Return the validated report directory and filename for ``path``."""
    name = validate_filename_strict(path.name, purpose="benchmark report filename")
    directory = validate_write_path_within_root(
        path.parent, REPO_ROOT, purpose="benchmark report directory"
    )
    return directory, name


def write_report_json(path, payload):
    """Create ``path`` exclusively and write ``payload`` as 0600 JSON.

    Every benchmark tool writes its report through this one function so the
    containment and exclusive-create rules cannot drift between tools: the
    leaf is created relative to a validated directory handle with
    ``O_NOFOLLOW``, so a dangling symlink at the report path fails instead of
    being followed, and an existing report is never overwritten.
    """
    # Validate inline rather than through the helper: the harness path detector
    # reads the assignment that reaches os.open(), not a tuple unpacked from a
    # function it cannot see into.
    report_name = validate_filename_strict(
        path.name, purpose="benchmark report filename"
    )
    output_directory = validate_write_path_within_root(
        path.parent, REPO_ROOT, purpose="benchmark report directory"
    )
    serialized = json.dumps(payload, indent=2) + "\n"
    directory_fd = os.open(
        output_directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    )
    try:
        # Keep the leaf unresolved so exclusive creation rejects dangling symlinks.
        report_fd = os.open(
            report_name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
            dir_fd=directory_fd,
        )
        with os.fdopen(report_fd, "w", encoding="utf-8") as output:
            output.write(serialized)
    finally:
        os.close(directory_fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--image",
        required=True,
        type=validate_image_reference,
        help="Local official NGINX module image",
    )
    parser.add_argument(
        "--scenario-set",
        choices=sorted(SCENARIO_SETS),
        default="canonical",
        help=(
            "canonical keeps the four-arm off/on comparison; overhead adds the "
            "loaded-but-filter-off rung so module residency is separated from "
            "conversion cost"
        ),
    )
    parser.add_argument("--requests", type=int, default=1000)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="New JSON report path within the checkout",
    )
    args = parser.parse_args()
    if (
        not 1 <= args.concurrency <= 64
        or not args.concurrency <= args.requests <= 100_000
    ):
        parser.error("require 1–64 concurrent clients and concurrency–100000 requests")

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
    results = {}
    arms = SCENARIO_SETS[args.scenario_set]
    with TemporaryDirectory(prefix="nginx-module-benchmark-") as temporary:
        root = Path(temporary).resolve()
        root.chmod(0o755)
        fixture_path = root / "fixture.html"
        fixture_path.write_bytes(HTML)
        fixture_path.chmod(0o644)
        for label, accept, mode in arms:
            results[label] = scenario(
                image_id, root, mode, accept, args.requests, args.concurrency
            )
    report = {
        "measured_utc": datetime.now(timezone.utc).isoformat(),
        "scenario_set": args.scenario_set,
        "arms": [
            {"label": label, "accept": accept, "module_mode": mode}
            for label, accept, mode in arms
        ],
        "image_id": image_id,
        "image_repo_digests": image["RepoDigests"],
        "architecture": image["Architecture"],
        "image_revision": (image["Config"]["Labels"] or {}).get(
            "org.opencontainers.image.revision"
        ),
        "module_sha256": module_digest,
        "fixture_sha256": hashlib.sha256(HTML).hexdigest(),
        "docker_server": json.loads(docker("version", "--format", "{{json .Server}}")),
        "cpu_limit": 1,
        "memory_limit_bytes": 256 * 1024 * 1024,
        "requests_per_scenario": args.requests,
        "concurrency": args.concurrency,
        "scenarios": results,
    }
    try:
        write_report_json(args.output, report)
    except FileExistsError:
        parser.error(f"report path already exists: {args.output}")
    except ValueError as error:
        parser.error(str(error))
    return int(any(result["error_rate"] for result in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
