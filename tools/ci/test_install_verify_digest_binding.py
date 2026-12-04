"""Install verification must bind overrides to the authenticated manifest."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "install-verify.yml"


def _workflow() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def test_manifest_is_authenticated_before_asset_pinning() -> None:
    text = _workflow()

    verify_index = text.index("Verify the signed release manifest")
    pin_index = text.index("Pin the resolved release asset")
    assert verify_index < pin_index
    assert "--verify /tmp/SHA256SUMS.asc /tmp/SHA256SUMS" in text
    assert "VALIDSIG ${expected}" in text


def test_pin_step_uses_the_authenticated_digest_helper() -> None:
    text = _workflow()
    pin_section = text[text.index("Pin the resolved release asset") :]

    assert "pin_release_asset_digest.sh" in pin_section
    assert "--manifest /tmp/SHA256SUMS" in pin_section
    assert "--resolver-sha256" in pin_section
    assert "DOWNLOAD_SHA256=${RESOLVER_SHA256}" not in pin_section


def test_targets_carry_an_artifact_name_for_manifest_lookup() -> None:
    text = _workflow()

    assert '"expected_artifact_name": asset_name' in text


def test_helper_checkout_covers_image_and_musl_targets() -> None:
    text = _workflow()

    helper_index = text.index("Checkout trust-policy helper")
    helper_section = text[helper_index : helper_index + 1500]
    assert "matrix.target.expected_install_success" in helper_section
    assert "matrix.target.pkg_manager == 'apt'" in helper_section
    assert "matrix.target.nginx_install_method == 'repo'" in helper_section
    assert "steps.js_actions_support.outputs.supported == 'true'" in helper_section
    assert "Checkout trust-policy helper (no JavaScript actions)" in text
    assert 'git -C .ci-harness fetch --depth=1 origin "${WORKFLOW_SHA}"' in text
