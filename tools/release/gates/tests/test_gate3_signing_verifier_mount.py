"""Gate 3 must provide the signing-key verifier inside its containers.

The package smoke test mounts `packaging/scripts` at `/scripts` and runs the
script from there.  The script resolves the verifier relative to its own
directory, so the container also needs the `tools/ci` policy helper.  Without
it every DEB and RPM smoke test fails before the package is installed.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
GATE3 = REPO_ROOT / "tools" / "release" / "gates" / "gate3_local_package_smoke.sh"
SMOKE = REPO_ROOT / "packaging" / "scripts" / "smoke-test-basic.sh"


def test_gate3_mounts_the_signing_verifier() -> None:
    text = GATE3.read_text(encoding="utf-8")

    assert '-v "${PROJECT_ROOT}/packaging/scripts:/scripts:ro"' in text
    assert '-v "${PROJECT_ROOT}/tools/ci:/tools/ci:ro"' in text


def test_smoke_test_uses_a_single_verifier_path() -> None:
    text = SMOKE.read_text(encoding="utf-8")

    assert 'SIGNING_KEY_VERIFIER="${SCRIPT_DIR}/../../tools/ci/' in text
    assert 'if [[ ! -f "${SIGNING_KEY_VERIFIER}" ]]; then' in text
    assert text.count('bash "${SIGNING_KEY_VERIFIER}"') == 2


def test_gate3_and_smoke_scripts_parse() -> None:
    for script in (GATE3, SMOKE):
        result = subprocess.run(
            ["bash", "-n", str(script)],
            text=True,
            capture_output=True,
        )
        assert result.returncode == 0, result.stderr
