#!/usr/bin/env python3
"""Reduce repeated benchmark reports into per-metric medians.

A single run cannot distinguish a regression from noise on a shared machine, so
each canonical measurement is repeated and reduced here.  The tool refuses to
mix reports that do not describe the same measurement: a different image, module
digest, architecture, request count, or settings block means the reports are not
repeats of one experiment, and averaging them would invent a number that no run
produced.

Every numeric leaf of the report is collected by dotted path and reduced to
count, median, minimum, and maximum.  Non-numeric leaves are compared instead of
reduced, so an identity change fails closed rather than being averaged away.

Usage:
    python3 tools/perf/summarize_repeats.py \
        --output perf/reports/mixed-summary.json \
        perf/reports/mixed-run-1.json perf/reports/mixed-run-2.json ...
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
# Import through the repository package path so every consumer shares one module
# instance of the report writer.  A second copy loaded as ``perf.*`` would carry
# its own REPO_ROOT and write outside the root a caller validated.
sys.path.insert(0, str(REPO_ROOT))
from tools.lib.path_validation import (  # noqa: E402
    validate_filename_strict,
)
from tools.perf.docker_module_benchmark import (  # noqa: E402
    validate_report_path,
    write_report_json,
)

#: Reports are read from this one directory.  Taking a bare file name, and
#: rebuilding the path from a constant directory, keeps a caller from pointing
#: the reducer at an arbitrary file.
REPORTS_DIR = REPO_ROOT / "perf" / "reports"

IDENTITY_FIELDS = (
    "tool",
    "image_id",
    "module_sha256",
    "architecture",
    "fixture_sha256",
    "markdown_fixture_sha256",
    "streaming_policy",
    "scenario_set",
    "requests_per_scenario",
    "requests_per_arm",
    "concurrency",
    "settings",
    "plan_seed",
    "control_arm",
)


class RepeatsError(RuntimeError):
    """Raised when the reports are not repeats of one measurement."""


def numeric_leaves(value, prefix=""):
    """Yield ``(path, number)`` for every numeric leaf under ``value``."""
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        yield prefix, float(value)
    elif isinstance(value, dict):
        for key, child in value.items():
            yield from numeric_leaves(child, f"{prefix}.{key}" if prefix else str(key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from numeric_leaves(child, f"{prefix}.{index}")


def reduce_reports(reports):
    """Return per-path statistics for a list of already-validated reports."""
    series = {}
    for report in reports:
        for path, number in numeric_leaves(report):
            series.setdefault(path, []).append(number)
    return {
        path: {
            "count": len(values),
            "median": statistics.median(values),
            "min": min(values),
            "max": max(values),
        }
        for path, values in sorted(series.items())
    }


def identity(report):
    """Return the fields that must match across repeats."""
    return {field: report.get(field) for field in IDENTITY_FIELDS if field in report}


def report_path(name):
    """Return the path of one report inside the reports directory."""
    validated_name = validate_filename_strict(name, purpose="benchmark report name")
    return REPORTS_DIR / validated_name


def load_reports(names):
    """Load every named report and ensure they describe one measurement."""
    paths = [report_path(name) for name in names]
    reports = []
    for path in paths:
        reports.append(json.loads(path.read_text(encoding="utf-8")))
    if len(reports) < 2:
        raise RepeatsError("at least two reports are required to distinguish noise")
    baseline = identity(reports[0])
    for path, report in zip(paths[1:], reports[1:]):
        current = identity(report)
        if current != baseline:
            differing = sorted(
                key
                for key in set(baseline) | set(current)
                if baseline.get(key) != current.get(key)
            )
            raise RepeatsError(
                f"{path} does not repeat the first report; differing fields: "
                + ", ".join(differing)
            )
    return reports, baseline


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "reports",
        nargs="+",
        help="report file names inside perf/reports/",
    )
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="New JSON summary path within the checkout",
    )
    args = parser.parse_args(argv)

    try:
        validate_report_path(args.output)
        reports, measurement_identity = load_reports(args.reports)
    except (OSError, ValueError, RepeatsError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1

    summary = {
        "tool": "tools/perf/summarize_repeats.py",
        "repeat_count": len(reports),
        "identity": measurement_identity,
        "metrics": reduce_reports(reports),
    }
    try:
        write_report_json(args.output, summary)
    except FileExistsError:
        parser.error(f"summary path already exists: {args.output}")
        return 2
    except ValueError as error:
        parser.error(str(error))
        return 2
    print(f"PASS: summarised {len(reports)} repeats into {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
