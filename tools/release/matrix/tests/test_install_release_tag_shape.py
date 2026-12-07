"""Regression tests for the installer release-tag shape gate.

``tools/install.sh`` refuses a release tag unless it has a SemVer shape.
The gate must accept a stable tag and a prerelease tag, and it must reject
malformed shapes.  The tests source the installer function block and call
``is_release_tag`` directly, so they cover the deployed shell code.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
INSTALLER = REPO_ROOT / "tools" / "install.sh"
# Everything before this marker is constants and function definitions.
MAIN_FLOW_MARKER = "# When --json is set, save original stdout"

ACCEPTED_TAGS = [
    "v0.9.4",
    "v1.0.0",
    "v1.0.0-rc.1",
    "v1.0.0-beta-2",
    "1.0.0-rc.1",
]

REJECTED_TAGS = [
    "",
    "v1.0.0-",
    "v1.0.0-rc..1",
    "v1.0.0-rc.",
    "refs/tags/v1.0.0",
    "-v1.0.0",
    "v1.0.0 rc.1",
    "v1.0.0-rc_1",
    "v1.0.0-rc.1+build.7",
    # Leading zero in a numeric core field or a numeric identifier is not
    # SemVer, and tools/lib/semver.py rejects it.
    "v01.0.0",
    "v1.00.0",
    "v1.0.00",
    "v1.0.0-01",
    "v1.0.0-rc.01",
]


@pytest.fixture(scope="module")
def function_block(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Write the installer function block to a sourceable file."""
    text = INSTALLER.read_text(encoding="utf-8")
    marker_index = text.index(MAIN_FLOW_MARKER)
    path = tmp_path_factory.mktemp("installer") / "install-functions.sh"
    path.write_text(text[:marker_index], encoding="utf-8")
    return path


def _tag_accepted(block: Path, tag: str) -> bool:
    result = subprocess.run(
        ["bash", "-c", 'source "$1"; is_release_tag "$2"', "_", str(block), tag],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode in (0, 1), result.stderr
    return result.returncode == 0


@pytest.mark.parametrize("tag", ACCEPTED_TAGS)
def test_release_tag_shape_is_accepted(function_block: Path, tag: str) -> None:
    assert _tag_accepted(function_block, tag)


@pytest.mark.parametrize("tag", REJECTED_TAGS)
def test_malformed_release_tag_is_rejected(
    function_block: Path, tag: str
) -> None:
    assert not _tag_accepted(function_block, tag)


def test_main_flow_uses_the_shape_helper() -> None:
    text = INSTALLER.read_text(encoding="utf-8")
    assert 'is_release_tag "$RELEASE_TAG"' in text
    assert '! "$RELEASE_TAG" =~ ^v?[0-9]+\\.[0-9]+\\.[0-9]+$' not in text


@pytest.mark.parametrize("tag", ACCEPTED_TAGS + REJECTED_TAGS)
def test_installer_agrees_with_the_shared_semver_grammar(
    function_block: Path, tag: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The installer and tools/lib/semver.py must accept the same tags."""
    monkeypatch.syspath_prepend(str(REPO_ROOT))
    from tools.lib.semver import is_release_version

    normalized = tag[1:] if tag.startswith("v") else tag
    assert _tag_accepted(function_block, tag) == is_release_version(normalized)
