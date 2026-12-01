"""Tests for release-asset digest binding against an authenticated manifest."""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "tools" / "ci" / "pin_release_asset_digest.sh"
ASSET = "ngx_http_markdown_filter_module-1.30.7-glibc-x86_64.tar.gz"
DIGEST = "a" * 64


def _run(tmp_path: Path, manifest: Path, *args: str) -> subprocess.CompletedProcess[str]:
    output = tmp_path / "override.env"
    return subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "--manifest",
            str(manifest),
            "--asset",
            ASSET,
            "--asset-url",
            "https://example.invalid/asset",
            "--output",
            str(output),
            *args,
        ],
        text=True,
        capture_output=True,
    )


def _manifest(tmp_path: Path, lines: list[str]) -> Path:
    path = tmp_path / "SHA256SUMS"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_valid_entry_writes_authenticated_override(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path, [f"{DIGEST}  {ASSET}"])

    result = _run(tmp_path, manifest, "--resolver-sha256", DIGEST)

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "override.env").read_text(encoding="utf-8") == (
        "DOWNLOAD_URL_OVERRIDE=https://example.invalid/asset\n"
        f"DOWNLOAD_SHA256={DIGEST}\n"
    )


def test_missing_entry_is_rejected(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path, [f"{DIGEST}  another-asset.tar.gz"])

    result = _run(tmp_path, manifest)

    assert result.returncode == 1
    assert "expected exactly one" in result.stderr


def test_duplicate_entry_is_rejected(tmp_path: Path) -> None:
    manifest = _manifest(
        tmp_path,
        [f"{DIGEST}  {ASSET}", f"{'b' * 64}  {ASSET}"],
    )

    result = _run(tmp_path, manifest)

    assert result.returncode == 1
    assert "expected exactly one" in result.stderr


def test_malformed_digest_is_rejected(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path, [f"not-a-digest  {ASSET}"])

    result = _run(tmp_path, manifest)

    assert result.returncode == 1
    assert "malformed" in result.stderr


def test_resolver_mismatch_is_rejected(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path, [f"{DIGEST}  {ASSET}"])

    result = _run(tmp_path, manifest, "--resolver-sha256", "b" * 64)

    assert result.returncode == 1
    assert "does not match" in result.stderr


def test_asterisk_binary_marker_is_accepted(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path, [f"{DIGEST} *{ASSET}"])

    result = _run(tmp_path, manifest)

    assert result.returncode == 0, result.stderr


def test_missing_manifest_is_rejected(tmp_path: Path) -> None:
    result = _run(tmp_path, tmp_path / "absent")

    assert result.returncode == 1
    assert "manifest is missing" in result.stderr


def test_asset_name_with_path_separator_is_rejected(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path, [f"{DIGEST}  {ASSET}"])

    result = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "--manifest",
            str(manifest),
            "--asset",
            "../escape",
            "--asset-url",
            "https://example.invalid/asset",
            "--output",
            str(tmp_path / "override.env"),
        ],
        text=True,
        capture_output=True,
    )

    assert result.returncode == 1
    assert "not a safe manifest filename" in result.stderr


def test_asset_url_with_newline_is_rejected(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path, [f"{DIGEST}  {ASSET}"])

    result = _run(tmp_path, manifest, "--resolver-sha256", DIGEST)
    assert result.returncode == 0

    result = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "--manifest",
            str(manifest),
            "--asset",
            ASSET,
            "--asset-url",
            "https://example.invalid/asset\nINJECTED=1",
            "--output",
            str(tmp_path / "override.env"),
        ],
        text=True,
        capture_output=True,
    )

    assert result.returncode == 1
    assert "whitespace or control characters" in result.stderr
