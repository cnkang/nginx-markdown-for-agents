"""Contract tests for the SBOM publication gate.

release/provenance-policy.json requires artifact-bound SBOM evidence, but
nothing enforced it: RC.1 published with no SBOM record.  These tests keep the
gate wired where it matters — before the release upload, on tag publications,
and fail-closed.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release-packages.yml"


def _workflow() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def test_sbom_steps_exist_in_the_publish_job() -> None:
    text = _workflow()
    assert "Generate artifact SBOMs and bind the index" in text
    assert "make release-sbom-index-generate" in text
    assert "make release-sbom-index-check" in text
    assert "name: sbom-index" in text


def test_sbom_gate_runs_before_the_release_upload() -> None:
    text = _workflow()
    gate = text.index("Generate artifact SBOMs and bind the index")
    upload = text.index("Upload to GitHub Release (tag push)")
    assert gate < upload, "the SBOM gate must precede the release upload"


def test_sbom_gate_is_bound_to_tag_publication() -> None:
    text = _workflow()
    gate = text.index("Generate artifact SBOMs and bind the index")
    window = text[max(0, gate - 400) : gate + 400]
    assert "github.event_name == 'push' && github.ref_type == 'tag'" in window


def test_sbom_gate_fails_closed_on_missing_manifest() -> None:
    text = _workflow()
    gate = text.index("Generate artifact SBOMs and bind the index")
    upload = text.index("Upload to GitHub Release (tag push)")
    body = text[gate:upload]
    assert "set -euo pipefail" in body
    assert "release manifest is missing" in body
    assert "manifest artifact is missing" in body
    assert "no artifact produced an SBOM" in body
    assert "sbom-index.json" in body
