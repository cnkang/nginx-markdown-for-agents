"""The release workflow exposes a dispatch-only pending-target lane."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release-packages.yml"


def test_qualification_input_is_dispatch_only_and_empty_by_default() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")

    assert "qualification_versions:" in text
    assert 'default: ""' in text
    assert "QUALIFICATION_VERSIONS: ${{ inputs.qualification_versions }}" in text


def test_qualification_rows_extend_build_and_evidence_matrices() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")

    assert "select_entries(" in text
    assert "row[\"libc\"] == \"glibc\"" in text
    assert "row[\"libc\"] == \"musl\"" in text
    assert "nginx_org_evidence_entries.extend(" in text


def test_normal_filters_still_require_a_supported_blocking_row() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")

    assert 'e.get("support_tier") == "supported"' in text
    assert 'e.get("release_blocking") is True' in text
