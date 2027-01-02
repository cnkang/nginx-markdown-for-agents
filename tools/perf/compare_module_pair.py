"""Compare two independently built modules measured in one hosted runner job."""

import json
import os
from pathlib import Path

import evidence_gate as gate

REPORTS = Path("perf/reports")


def load_sample(role, sha, run):
    """Require this attempt's finalized report and retained raw measurement."""
    path = REPORTS / f"module-{role}.json"
    sample = json.loads(path.read_text(encoding="utf-8"))
    errors = gate._validate_benchmark_evidence(sample, role="baseline")
    if errors:
        raise ValueError(f"{role} evidence: {errors}")
    policy = sample["baseline_policy"]
    if (policy["source_run"] != run or policy["source_git_commit"] != sha
            or policy["source_artifact"] != str(REPORTS / f"module-{role}-raw.json")
            or policy["type"] != "verbatim_run"):
        raise ValueError(f"wrong {role} run, commit or raw source")
    return sample


def workload(sample):
    """Compare all eight inputs and outputs, excluding timings and HTTP dates."""
    benchmark = sample["module_benchmark"]
    if benchmark["platform"] != "linux-x86_64" or benchmark["load_generator"] != "hey":
        raise ValueError("expected native Linux x86_64 and hey")
    return [
        (row["name"], row["scenario_config"], row["compression"],
         row["transfer_encoding"], row["concurrency"], row["metrics"]["input_bytes"],
         row["load_integrity"]["configured_requests"],
         row["response_correctness"]["body_sha256"])
        for row in benchmark["scenarios"]
    ]


def compare(candidate, reference):
    """Apply the same regression budgets as the independent frozen gate."""
    if candidate["module_benchmark"]["git_commit"] == reference["module_benchmark"]["git_commit"]:
        raise ValueError("self-comparison")
    if gate._check_environment_compatibility(candidate, reference) or workload(candidate) != workload(reference):
        raise ValueError("incompatible paired measurements")
    return gate.evaluate_module_level(
        gate._extract_evidence_metrics(candidate), gate._extract_evidence_metrics(reference),
        gate._load_thresholds(), has_baseline=True,
    )


def main():
    """Retain both source identities and the verdict even on a threshold failure."""
    run = (f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/"
           f"{os.environ['GITHUB_RUN_ID']}/attempts/{os.environ['GITHUB_RUN_ATTEMPT']}")
    candidate = load_sample("candidate", os.environ["GITHUB_SHA"], run)
    reference = load_sample("reference", os.environ["REFERENCE_SHA"], run)
    result = compare(candidate, reference)
    result["candidate"] = candidate["baseline_policy"]
    result["reference"] = reference["baseline_policy"]
    result["environment_sha256"] = gate._sha256_file(REPORTS / "paired-environment.txt")
    output = json.dumps(result, indent=2)
    (REPORTS / "paired-comparison.json").write_text(output + "\n", encoding="utf-8")
    print(output)
    return 0 if result["verdict"] == "GO" else 1


if __name__ == "__main__":
    raise SystemExit(main())
