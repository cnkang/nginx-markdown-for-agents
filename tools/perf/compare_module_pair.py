"""Compare two independently built modules measured in one hosted runner job.

Supports multi-round alternating paired execution (default 3 rounds:
reference, candidate, candidate, reference, reference, candidate) and
evaluates the per-metric median against the unchanged thresholds in
``perf/thresholds.json``.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import statistics
import sys

# Support direct execution (`python3 tools/perf/compare_module_pair.py`) as
# well as module import from pytest.
_THIS_DIR = str(Path(__file__).resolve().parent)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import evidence_gate as gate  # pylint: disable=wrong-import-position

REPORTS = Path("perf/reports")
DEFAULT_ROUNDS = 3
SCENARIO_VARIABILITY_METRICS = (
    "latency_p50_ms",
    "latency_p95_ms",
    "latency_p99_ms",
    "rps",
    "ttfb_p50_ms",
    "ttfb_p95_ms",
    "baseline_rss_bytes",
    "peak_rss_bytes",
    "worker_rss_mb",
)


def expected_execution_order(rounds: int) -> list[str]:
    """Return balanced alternating order for ``rounds`` paired iterations."""
    order: list[str] = []
    for index in range(1, rounds + 1):
        if index % 2 == 1:
            order.extend(("reference", "candidate"))
        else:
            order.extend(("candidate", "reference"))
    return order


def _parse_utc(timestamp: str) -> datetime:
    """Parse an ISO-8601 UTC timestamp string."""
    normalized = timestamp[:-1] + "+00:00" if timestamp.endswith("Z") else timestamp
    return datetime.fromisoformat(normalized)


def _artifact_rel_path(reports_dir: Path, filename: str) -> str:
    """Normalize the expected source_artifact path recorded by the finalizer."""
    candidate = reports_dir / filename
    if not candidate.is_absolute():
        return candidate.as_posix()
    try:
        return candidate.resolve().relative_to(gate.REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return str(REPORTS / filename)


def load_sample(
    role: str,
    sha: str,
    run: str,
    *,
    reports_dir: Path = REPORTS,
    round_index: int | None = None,
) -> dict:
    """Require this attempt's finalized report and retained raw measurement."""
    suffix = f"-r{round_index}" if round_index is not None else ""
    final_name = f"module-{role}{suffix}.json"
    raw_name = f"module-{role}{suffix}-raw.json"
    path = reports_dir / final_name
    raw_path = reports_dir / raw_name
    if not path.is_file() or not raw_path.is_file():
        raise ValueError(f"missing {role} paired artifact: {final_name} or {raw_name}")
    sample = json.loads(path.read_text(encoding="utf-8"))
    errors = gate._validate_benchmark_evidence(sample, role="baseline")
    if errors:
        raise ValueError(f"{role} evidence: {errors}")
    policy = sample["baseline_policy"]
    expected_artifact = _artifact_rel_path(reports_dir, raw_name)
    actual_sha256 = gate._sha256_file(raw_path)
    if (
        policy["source_run"] != run
        or policy["source_git_commit"] != sha
        or policy["source_artifact"] != expected_artifact
        or policy["source_artifact_sha256"] != actual_sha256
        or policy["type"] != "verbatim_run"
    ):
        raise ValueError(f"wrong {role} run, commit, digest, or raw source ({final_name})")
    return sample


def workload(sample: dict) -> list[tuple]:
    """Compare all eight inputs and outputs, excluding timings and HTTP dates."""
    benchmark = sample["module_benchmark"]
    if benchmark["platform"] != "linux-x86_64" or benchmark["load_generator"] != "hey":
        raise ValueError("expected native Linux x86_64 and hey")
    return [
        (
            row["name"],
            row["scenario_config"],
            row["compression"],
            row["transfer_encoding"],
            row["concurrency"],
            row["metrics"]["input_bytes"],
            row["load_integrity"]["configured_requests"],
            row["response_correctness"]["body_sha256"],
        )
        for row in benchmark["scenarios"]
    ]


def compare(candidate: dict, reference: dict) -> dict:
    """Apply the same regression budgets as the independent frozen gate."""
    if (
        candidate["module_benchmark"]["git_commit"]
        == reference["module_benchmark"]["git_commit"]
    ):
        raise ValueError("self-comparison")
    if (
        gate._check_environment_compatibility(candidate, reference)
        or workload(candidate) != workload(reference)
    ):
        raise ValueError("incompatible paired measurements")
    return gate.evaluate_module_level(
        gate._extract_evidence_metrics(candidate),
        gate._extract_evidence_metrics(reference),
        gate._load_thresholds(),
        has_baseline=True,
    )


def _metric_stats(values: list[float]) -> dict[str, float | list[float]]:
    """Summarize repeated numeric samples with median, min, max, and spread."""
    median_val = float(statistics.median(values))
    min_val = float(min(values))
    max_val = float(max(values))
    spread_pct = ((max_val - min_val) / median_val * 100.0) if median_val > 0 else 0.0
    return {
        "values": [round(float(v), 6) for v in values],
        "median": round(median_val, 6),
        "min": round(min_val, 6),
        "max": round(max_val, 6),
        "spread_pct": round(spread_pct, 4),
    }


def _aggregate_gating_metrics(samples: list[dict]) -> tuple[dict[str, float], dict]:
    """Compute full-precision per-metric medians and variability across rounds."""
    per_round = [gate._extract_evidence_metrics(s) for s in samples]
    common_keys = sorted(set(per_round[0].keys()))
    medians: dict[str, float] = {}
    variability: dict[str, dict] = {}
    for key in common_keys:
        vals = [row.get(key) for row in per_round]
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
            raise ValueError(f"non-numeric or missing gating metric across rounds: {key}")
        numeric = [float(v) for v in vals]
        # Keep full float precision for threshold evaluation; round only in stats.
        medians[key] = float(statistics.median(numeric))
        variability[key] = _metric_stats(numeric)
    return medians, variability


def _scenario_map(sample: dict) -> dict[str, dict]:
    return {row["name"]: row for row in sample["module_benchmark"]["scenarios"]}


def _summarize_one_scenario(name: str, ref_samples: list[dict], cand_samples: list[dict]) -> dict:
    """Build median, regression percentage, and variability for one scenario."""
    ref_maps = [_scenario_map(s)[name] for s in ref_samples]
    cand_maps = [_scenario_map(s)[name] for s in cand_samples]
    metrics_out: dict[str, dict] = {}
    for metric in SCENARIO_VARIABILITY_METRICS:
        ref_vals = [m["metrics"].get(metric) for m in ref_maps]
        cand_vals = [m["metrics"].get(metric) for m in cand_maps]
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in ref_vals + cand_vals):
            continue
        ref_stat = _metric_stats([float(v) for v in ref_vals])
        cand_stat = _metric_stats([float(v) for v in cand_vals])
        delta_pct = (
            ((cand_stat["median"] - ref_stat["median"]) / ref_stat["median"] * 100.0)
            if ref_stat["median"] > 0
            else 0.0
        )
        metrics_out[metric] = {
            "reference": ref_stat,
            "candidate": cand_stat,
            "delta_pct": round(delta_pct, 4),
        }
    return {
        "name": name,
        "error_rate": 0.0,
        "response_completeness": "pass",
        "metrics": metrics_out,
    }


def _check_alternating_order(
    reference_samples: list[dict],
    candidate_samples: list[dict],
    order: list[str],
) -> None:
    """Enforce non-decreasing timestamps matching the alternating sequence."""
    by_role = {"reference": reference_samples, "candidate": candidate_samples}
    seen = {"reference": 0, "candidate": 0}
    prev_ts: datetime | None = None
    prev_label = ""
    for role in order:
        idx = seen[role]
        seen[role] += 1
        ts_raw = by_role[role][idx]["baseline_policy"]["measurement_timestamp"]
        current_ts = _parse_utc(ts_raw)
        label = f"{role}-r{idx + 1}"
        if prev_ts is not None and current_ts < prev_ts:
            raise ValueError(
                f"non-alternating timestamp order: {label} ({ts_raw}) precedes {prev_label}"
            )
        prev_ts = current_ts
        prev_label = label


def _build_round_entries(
    reference_samples: list[dict],
    candidate_samples: list[dict],
) -> list[dict]:
    entries: list[dict] = []
    for idx, (ref_s, cand_s) in enumerate(
        zip(reference_samples, candidate_samples), start=1
    ):
        entries.append({
            "round": idx,
            "reference": {
                "policy": ref_s["baseline_policy"],
                "metrics": gate._extract_evidence_metrics(ref_s),
            },
            "candidate": {
                "policy": cand_s["baseline_policy"],
                "metrics": gate._extract_evidence_metrics(cand_s),
            },
        })
    return entries


def compare_rounds(
    candidate_samples: list[dict],
    reference_samples: list[dict],
    *,
    verify_order: bool = True,
) -> dict:
    """Evaluate multi-round alternating paired samples by per-metric median."""
    rounds = len(candidate_samples)
    if rounds < DEFAULT_ROUNDS or rounds != len(reference_samples):
        raise ValueError(f"paired qualification requires at least {DEFAULT_ROUNDS} matching rounds")
    order = expected_execution_order(rounds)
    if verify_order:
        _check_alternating_order(reference_samples, candidate_samples, order)

    ref_commit = reference_samples[0]["module_benchmark"]["git_commit"]
    cand_commit = candidate_samples[0]["module_benchmark"]["git_commit"]
    if ref_commit == cand_commit:
        raise ValueError("self-comparison")

    for idx in range(rounds):
        ref_s = reference_samples[idx]
        cand_s = candidate_samples[idx]
        if (
            ref_s["module_benchmark"]["git_commit"] != ref_commit
            or cand_s["module_benchmark"]["git_commit"] != cand_commit
        ):
            raise ValueError("inconsistent commit across paired rounds")
        if (
            gate._check_environment_compatibility(cand_s, ref_s)
            or workload(cand_s) != workload(ref_s)
        ):
            raise ValueError(f"incompatible paired measurements in round {idx + 1}")

    ref_medians, ref_var = _aggregate_gating_metrics(reference_samples)
    cand_medians, cand_var = _aggregate_gating_metrics(candidate_samples)
    ref_round_metrics = [gate._extract_evidence_metrics(s) for s in reference_samples]
    cand_round_metrics = [gate._extract_evidence_metrics(s) for s in candidate_samples]
    evaluation = gate.evaluate_paired_rounds(
        cand_round_metrics, ref_round_metrics, gate._load_thresholds()
    )
    scenario_names = [s["name"] for s in reference_samples[0]["module_benchmark"]["scenarios"]]
    scenario_summary = [
        _summarize_one_scenario(name, reference_samples, candidate_samples)
        for name in scenario_names
    ]
    return {
        "schema_version": "2.1.0",
        "gate_model": "paired_interleaved_within_pair_median",
        "rounds_completed": rounds,
        "execution_order": order,
        "selected_verbatim_round": rounds,
        "verdict": evaluation["verdict"],
        "breaches": evaluation["breaches"],
        "results": evaluation["results"],
        "median_metrics": {"reference": ref_medians, "candidate": cand_medians},
        "measurement_variability": {"reference": ref_var, "candidate": cand_var},
        "scenario_summary": scenario_summary,
        "rounds": _build_round_entries(reference_samples, candidate_samples),
        "candidate": candidate_samples[-1]["baseline_policy"],
        "reference": reference_samples[-1]["baseline_policy"],
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compare paired module benchmark rounds.")
    parser.add_argument("--rounds", type=int, default=DEFAULT_ROUNDS)
    parser.add_argument("--reports-dir", default=str(REPORTS))
    parser.add_argument("--candidate-sha", default="")
    parser.add_argument("--reference-sha", default="")
    parser.add_argument("--source-run", default="")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Retain both source identities and the verdict even on a threshold failure."""
    args = _parse_args(argv)
    if args.rounds < DEFAULT_ROUNDS:
        raise ValueError(f"--rounds must be >= {DEFAULT_ROUNDS}")
    reports_dir = gate.validate_read_path(
        args.reports_dir, purpose="paired reports directory"
    )
    run = args.source_run or (
        f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/"
        f"{os.environ['GITHUB_RUN_ID']}/attempts/{os.environ['GITHUB_RUN_ATTEMPT']}"
    )
    cand_sha = args.candidate_sha or os.environ["GITHUB_SHA"]
    ref_sha = args.reference_sha or os.environ["REFERENCE_SHA"]
    candidate_samples = [
        load_sample("candidate", cand_sha, run, reports_dir=reports_dir, round_index=i)
        for i in range(1, args.rounds + 1)
    ]
    reference_samples = [
        load_sample("reference", ref_sha, run, reports_dir=reports_dir, round_index=i)
        for i in range(1, args.rounds + 1)
    ]
    result = compare_rounds(candidate_samples, reference_samples)
    env_path = reports_dir / "paired-environment.txt"
    result["environment_sha256"] = gate._sha256_file(env_path)
    output = json.dumps(result, indent=2)
    out_path = gate.validate_write_path_within_root(
        reports_dir / "paired-comparison.json",
        gate.REPO_ROOT,
        purpose="paired comparison output",
    )
    out_path.write_text(output + "\n", encoding="utf-8")
    print(output)
    return 0 if result["verdict"] == "GO" else 1


if __name__ == "__main__":
    raise SystemExit(main())
