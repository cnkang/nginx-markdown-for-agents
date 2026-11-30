"""The canonical release workflow must enforce the cross-release contract.

The pull-request gate compares a candidate with the frozen manifests of every
published release tag.  The release workflow is a second, independent entry
point: a tag push or an artifact-only dispatch can publish without ever
merging the candidate, so the same gate has to run there, with the tags
available, before the publish job is eligible.

These tests parse the checked-in workflow.  They fail when a step is removed,
when the checkout stops fetching tags, or when publish stops depending on a
successful release gate.
"""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release-packages.yml"

ANCHOR_COMMAND = "tools.compatibility verify-anchors"
CONTRACT_COMMAND = "make compatibility-contract-check"


def _document() -> dict[str, Any]:
    document = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def _steps(document: dict[str, Any], job_id: str) -> list[dict[str, Any]]:
    job = document.get("jobs", {}).get(job_id)
    assert isinstance(job, dict), f"job {job_id} is missing"
    steps = job.get("steps", [])
    assert isinstance(steps, list), f"job {job_id} has no steps"
    return [step for step in steps if isinstance(step, dict)]


def _run_blocks(steps: list[dict[str, Any]]) -> list[str]:
    return [
        step["run"] for step in steps if isinstance(step.get("run"), str)
    ]


def _checkout_step(steps: list[dict[str, Any]]) -> dict[str, Any] | None:
    for step in steps:
        uses = step.get("uses")
        if isinstance(uses, str) and uses.startswith("actions/checkout@"):
            return step
    return None


def _check_checkout(checkout: dict[str, Any] | None) -> list[str]:
    violations: list[str] = []
    if checkout is None:
        violations.append("release-gate has no checkout step")
        return violations
    options = checkout.get("with", {})
    if isinstance(options, dict):
        if str(options.get("fetch-depth")) != "0":
            violations.append("release-gate checkout does not fetch full history")
        if options.get("fetch-tags") is not True:
            violations.append("release-gate checkout does not fetch tags")
    else:
        violations.append("release-gate checkout options are not a mapping")
    return violations


def _check_publish(publish: dict[str, Any] | None) -> list[str]:
    violations: list[str] = []
    if not isinstance(publish, dict):
        violations.append("publish job is missing")
        return violations
    needs = publish.get("needs", [])
    if not isinstance(needs, list) or "release-gate" not in needs:
        violations.append("publish does not depend on the release gate")
    condition = publish.get("if", "")
    if not isinstance(condition, str) or (
        "needs.release-gate.result == 'success'" not in condition
    ):
        violations.append("publish is not gated on release-gate success")
    return violations


def gate_violations(document: dict[str, Any]) -> list[str]:
    """Return every way the release workflow fails to enforce the gate."""
    violations: list[str] = []

    steps = _steps(document, "release-gate")
    runs = _run_blocks(steps)
    if not any(ANCHOR_COMMAND in run for run in runs):
        violations.append("release-gate does not verify the frozen anchors")
    if not any(CONTRACT_COMMAND in run for run in runs):
        violations.append("release-gate does not run the cross-release gate")

    checkout = _checkout_step(steps)
    violations.extend(_check_checkout(checkout))

    publish = document.get("jobs", {}).get("publish")
    violations.extend(_check_publish(publish))

    return violations


def test_release_gate_enforces_the_cross_release_contract() -> None:
    assert gate_violations(_document()) == []


def test_missing_anchor_verification_is_detected() -> None:
    document = deepcopy(_document())
    job = document["jobs"]["release-gate"]
    job["steps"] = [
        step
        for step in job["steps"]
        if ANCHOR_COMMAND not in str(step.get("run", ""))
    ]
    assert "release-gate does not verify the frozen anchors" in gate_violations(
        document
    )


def test_missing_contract_step_is_detected() -> None:
    document = deepcopy(_document())
    job = document["jobs"]["release-gate"]
    job["steps"] = [
        step
        for step in job["steps"]
        if CONTRACT_COMMAND not in str(step.get("run", ""))
    ]
    assert "release-gate does not run the cross-release gate" in gate_violations(
        document
    )


def test_checkout_without_tags_is_detected() -> None:
    document = deepcopy(_document())
    for step in document["jobs"]["release-gate"]["steps"]:
        uses = step.get("uses")
        if isinstance(uses, str) and uses.startswith("actions/checkout@"):
            step["with"]["fetch-tags"] = False
    assert "release-gate checkout does not fetch tags" in gate_violations(document)


def test_publish_without_the_release_gate_is_detected() -> None:
    document = deepcopy(_document())
    document["jobs"]["publish"]["needs"] = [
        need for need in document["jobs"]["publish"]["needs"] if need != "release-gate"
    ]
    assert "publish does not depend on the release gate" in gate_violations(document)


def test_publish_condition_must_require_success() -> None:
    document = deepcopy(_document())
    publish = document["jobs"]["publish"]
    publish["if"] = publish["if"].replace(
        "needs.release-gate.result == 'success'",
        "needs.release-gate.result != 'failure'",
    )
    assert "publish is not gated on release-gate success" in gate_violations(
        document
    )
