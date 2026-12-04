"""The release workflow exposes a dispatch-only pending-target lane."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release-packages.yml"

_QUALIFICATION_EMPTY = "inputs.qualification_versions == ''"
_ISOLATED_BUNDLE_CONDITION = (
    "github.event_name == 'workflow_dispatch' && "
    "github.ref_type == 'branch' && "
    "inputs.require_blocking && "
    "inputs.final_metadata && "
    + _QUALIFICATION_EMPTY
)
_ISOLATED_BUNDLE_STEPS = (
    "Create reusable release qualification bundle",
    "Upload reusable release qualification bundle",
)
_ISOLATED_ARTIFACT_STEP = "Upload as workflow artifacts (workflow_dispatch)"


def _document() -> dict[str, Any]:
    # BaseLoader keeps workflow keys as strings. yaml.safe_load turns an
    # unquoted `on:` key into boolean True under YAML 1.1.
    with WORKFLOW.open(encoding="utf-8") as handle:
        document = yaml.load(handle, Loader=yaml.BaseLoader)  # noqa: S506
    assert isinstance(document, dict)
    return document


def _job(document: dict[str, Any], job_id: str) -> dict[str, Any]:
    job = document.get("jobs", {}).get(job_id)
    assert isinstance(job, dict), f"job {job_id} is missing"
    return job


def _named_step(job: dict[str, Any], name: str) -> dict[str, Any]:
    matches = [
        step
        for step in job.get("steps", [])
        if isinstance(step, dict) and step.get("name") == name
    ]
    assert len(matches) == 1, (
        f"expected exactly one step named {name!r}, found {len(matches)}"
    )
    return matches[0]


def _step_condition(step: dict[str, Any]) -> str:
    condition = step.get("if")
    assert isinstance(condition, str), (
        f"step {step.get('name')!r} is missing an isolation condition"
    )
    assert condition, (
        f"step {step.get('name')!r} has an empty isolation condition"
    )
    return condition


def test_qualification_input_is_dispatch_only_and_empty_by_default() -> None:
    document = _document()
    inputs = document.get("on", {}).get("workflow_dispatch", {}).get("inputs", {})
    assert isinstance(inputs, dict)
    qualification = inputs.get("qualification_versions")
    assert isinstance(qualification, dict)
    assert qualification.get("default") == ""
    assert qualification.get("required") == "false"

    prepare = _job(document, "prepare")
    isolation = _named_step(prepare, "Validate qualification input isolation")
    env = isolation.get("env", {})
    assert isinstance(env, dict)
    assert env.get("QUALIFICATION_VERSIONS") == (
        "${{ inputs.qualification_versions }}"
    )


def test_qualification_rows_extend_build_and_evidence_matrices() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")

    assert "select_entries(" in text
    assert 'row["libc"] == "glibc"' in text
    assert 'row["libc"] == "musl"' in text
    assert "nginx_org_evidence_entries.extend(" in text


def test_qualification_dispatch_rejects_final_bundle_inputs() -> None:
    prepare = _job(_document(), "prepare")
    isolation = _named_step(prepare, "Validate qualification input isolation")
    script = isolation.get("run")
    assert isinstance(script, str)
    assert "qualification_versions requires require_blocking=false" in script
    assert "FINAL_METADATA_INPUT" in script
    assert "REQUIRE_BLOCKING_INPUT" in script


def test_normal_filters_still_require_a_supported_blocking_row() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")

    assert 'e.get("support_tier") == "supported"' in text
    assert 'e.get("release_blocking") is True' in text


def test_qualification_dispatch_cannot_create_final_bundle() -> None:
    release_gate = _job(_document(), "release-gate")
    for name in _ISOLATED_BUNDLE_STEPS:
        condition = _step_condition(_named_step(release_gate, name))
        assert condition == _ISOLATED_BUNDLE_CONDITION


def test_qualification_dispatch_cannot_upload_aggregate_artifacts() -> None:
    publish = _job(_document(), "publish")
    condition = _step_condition(_named_step(publish, _ISOLATED_ARTIFACT_STEP))
    assert condition == (
        "github.event_name == 'workflow_dispatch' && "
        + _QUALIFICATION_EMPTY
    )


def test_qualification_dispatch_cannot_reach_github_release() -> None:
    publish = _job(_document(), "publish")
    release_step = _named_step(publish, "Upload to GitHub Release (tag push)")
    condition = _step_condition(release_step)
    assert "github.event_name == 'push'" in condition
    assert "github.ref_type == 'tag'" in condition
    assert "qualification_versions" not in condition
