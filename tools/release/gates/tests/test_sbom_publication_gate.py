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


def test_sbom_index_generate_binds_rust_production_inventory() -> None:
    """Binary artifacts need the cargo-metadata inventory (SBOM-INV-01)."""
    makefile = (REPO_ROOT / "Makefile").read_text(encoding="utf-8")
    start = makefile.index("release-sbom-index-generate:")
    # Stop at the next top-level Make target, not a mid-recipe comment.
    next_target = makefile.find("\ntest-", start + 1)
    body = makefile[start:next_target] if next_target > 0 else makefile[start:]
    assert "generate_rust_production_inventory.py" in body
    assert "--production-inventory-dir" in body
    assert "--arch" in body
    assert "--feature-manifest" in body
    assert "rust-production-inventory-$${arch}.json" in body
    inventory = (
        REPO_ROOT / "tools" / "release" / "gates" / "generate_rust_production_inventory.py"
    )
    assert inventory.is_file()
    schema = REPO_ROOT / "schemas" / "rust-production-inventory.schema.json"
    assert schema.is_file()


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


def test_sbom_loop_uses_the_shared_published_artifact_list() -> None:
    """Tag source and installer bindings come from the same list as packages."""
    text = _workflow()
    start = text.index("Generate artifact SBOMs and bind the index")
    end = text.index("Upload SBOM evidence", start)
    body = text[start:end]
    assert "manifest_artifacts" in body
    assert 'm["packages"]' not in body


def test_sbom_rehearsal_runs_on_the_final_metadata_dispatch() -> None:
    """A final-metadata dispatch must exercise the same SBOM path as a tag."""
    text = _workflow()
    start = text.index("Install Rust toolchain for the SBOM inventory")
    upload = text.index("Upload to GitHub Release (tag push)")
    body = text[start:upload]
    dispatch_condition = (
        "github.event_name == 'workflow_dispatch' "
        "&& inputs.qualification_versions == '' && inputs.final_metadata"
    )
    # Toolchain, syft, generation, and evidence upload all share it.
    assert body.count(dispatch_condition) >= 4
    assert "${RUST_TOOLCHAIN}" in body


def test_dispatch_checkout_precedes_the_artifact_downloads() -> None:
    """The rehearsal needs the tree, and a later checkout could disturb assets."""
    text = _workflow()
    publish = text.index("  publish:\n    name: Publish")
    checkout = text.index("Check out build inputs (dispatch rehearsal)", publish)
    first_download = text.index("Download all DEB artifacts", publish)
    assert checkout < first_download
