"""Exercise the actual release recipes against an isolated Git index."""

import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

from tools.release.read_release_identity import read_release_identity

ROOT = Path(__file__).resolve().parents[4]
VERSION = read_release_identity()
FILES = (
    "reason-registry-report.json",
    "generated-reason-artifacts.json",
    "official-build-feature-manifest.json",
)


def run(root, *args):
    """Run a fixture command without touching the developer checkout."""
    return subprocess.run(args, cwd=root, capture_output=True, text=True, check=False)


@pytest.fixture
def checkout(tmp_path):
    """Track the three active files and generated Rust source at HEAD."""
    for name in ("Makefile", "tools/release/read_release_identity.py",
                 "tools/lib/semver.py", "components/rust-converter/Cargo.toml",
                 "components/rust-converter/src/decision/reason_code.rs",
                 *(f"artifacts/release/{VERSION}/{name}" for name in FILES)):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    assert run(tmp_path, "git", "init", "-q").returncode == 0
    assert run(tmp_path, "git", "add", ".").returncode == 0
    assert run(tmp_path, "git", "-c", "user.name=Fixture", "-c",
               "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
               "commit", "-qm", "fixture").returncode == 0
    result = run(tmp_path, "make", "release-artifacts-check")
    assert result.returncode == 0, result.stderr
    return tmp_path


@pytest.mark.parametrize("name", FILES)
def test_active_artifact_drift(checkout, name):
    """Reject unstaged, staged, missing and untracked release inputs."""
    path = checkout / "artifacts/release" / VERSION / name
    path.write_text("{}\n", encoding="utf-8")
    assert run(checkout, "make", "release-artifacts-check").returncode
    assert run(checkout, "git", "add", str(path)).returncode == 0
    assert run(checkout, "make", "release-artifacts-check").returncode
    assert run(checkout, "git", "rm", "--cached", str(path)).returncode == 0
    assert run(checkout, "make", "release-artifacts-check").returncode
    path.unlink()
    assert run(checkout, "make", "release-artifacts-check").returncode


@pytest.mark.parametrize("override", [
    "SCHEMA_RELEASE_VERSION=0.9.2", f"SCHEMA_RELEASE_VERSION={VERSION}-invalid",
    "RELEASE_LINE=0.9.2", "RELEASE_GATE_EXPECTED_VERSION=0.9.2",
])
def test_wrong_identity_fails_before_generation(checkout, override):
    """Reject stale versions even when invoked through the contract target."""
    result = run(checkout, "make", "release-contract-check", override)
    assert result.returncode != 0
    assert "disagree with Cargo" in result.stderr


def test_nested_schema_check_uses_active_version():
    """Every recursive schema validator must use the stable schema identity."""
    result = run(ROOT, "make", "-n", "release-gates-check-canonical")
    assert result.returncode == 0, result.stderr
    commands = [line for line in result.stdout.splitlines()
                if "validate_schema_drift.py --version" in line]
    assert len(commands) >= 2
    assert all(shlex.split(line)[-1] == VERSION.split("-", 1)[0] for line in commands)
