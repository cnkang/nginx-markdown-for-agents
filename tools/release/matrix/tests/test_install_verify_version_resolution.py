"""Regression tests for the install-verification version resolver.

The resolver is an inline Python block in
``.github/workflows/install-verify.yml``.  These tests extract that block from
the workflow and run it against a stub release API.  The tests therefore
exercise the code that CI runs, not a copy of it.

Covered behaviour:

* a stable tag such as ``v0.9.4`` is accepted;
* a SemVer prerelease tag such as ``v1.0.0-rc.1`` is accepted;
* malformed tag shapes are rejected before any network call;
* a prerelease tag resolves the published asset names that embed
  ``1.0.0-rc.1``;
* the latest-release path stays unchanged when the input is empty.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "install-verify.yml"

MANIFEST_URL = "https://example.test/SHA256SUMS"
MANIFEST_ASC_URL = "https://example.test/SHA256SUMS.asc"
RELEASES_API = (
    "https://api.github.com/repos/cnkang/nginx-markdown-for-agents/releases"
)

# Exact Ubuntu Archive revisions that the published release assets embed.
UBUNTU_REVISIONS = {
    "24.04": "1.24.0-2ubuntu7.21",
    "26.04": "1.28.3-2ubuntu1.14",
}

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _resolver_source() -> str:
    """Return the resolver Python block without the heredoc wrapper."""
    workflow = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["resolve-matrix"]["steps"]
    step = next(
        item
        for item in steps
        if item.get("name") == "Select representative matrix entries"
    )
    lines = step["run"].splitlines()
    assert lines[0].strip() == "python3 - <<'PY'"
    assert lines[-1].strip() == "PY"
    return "\n".join(lines[1:-1]) + "\n"


def _ubuntu_asset_names(module_version: str) -> list[str]:
    """Return the Ubuntu-native asset names for one module version."""
    names = []
    for suite, revision in UBUNTU_REVISIONS.items():
        for arch in ("amd64", "arm64"):
            names.append(
                "nginx-module-markdown-for-agents-ubuntu_"
                f"{module_version}_ubuntu-{suite}_nginx-{revision}_{arch}.deb"
            )
    return names


def _release_payload(tag: str) -> dict[str, Any]:
    """Build a release payload whose assets embed the tag's version."""
    version = tag.removeprefix("v")
    assets = [
        {"name": name, "browser_download_url": f"https://example.test/{name}"}
        for name in _ubuntu_asset_names(version)
    ]
    assets.extend(
        [
            {"name": "SHA256SUMS", "browser_download_url": MANIFEST_URL},
            {"name": "SHA256SUMS.asc", "browser_download_url": MANIFEST_ASC_URL},
        ]
    )
    return {"tag_name": tag, "assets": assets}


def _manifest_text(payload: dict[str, Any]) -> str:
    """Return a SHA256SUMS body that lists every payload asset."""
    lines = []
    for asset in payload["assets"]:
        if asset["name"] == "SHA256SUMS":
            continue
        digest = hashlib.sha256(asset["name"].encode("utf-8")).hexdigest()
        lines.append(f"{digest}  {asset['name']}")
    return "\n".join(lines) + "\n"


class _Response:
    """Minimal context-managed response object for the stub API."""

    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *exc_info: object) -> bool:
        return False


class _StubReleaseApi:
    """Serve the release, manifest, and nginx.org pages from memory."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.requested_urls: list[str] = []

    def __call__(self, request: object, timeout: int = 30) -> _Response:
        url = getattr(request, "full_url", str(request))
        self.requested_urls.append(url)
        if url == MANIFEST_URL:
            body = _manifest_text(self.payload).encode("utf-8")
        elif url == MANIFEST_ASC_URL:
            body = b"stub signature"
        elif "nginx.org/en/download.html" in url:
            body = b'<a href="/download/nginx-1.31.10.tar.gz">1.31.10</a>'
        elif url.startswith(f"{RELEASES_API}/tags/") or url == f"{RELEASES_API}/latest":
            body = json.dumps(self.payload).encode("utf-8")
        else:
            raise AssertionError(f"unexpected URL requested: {url}")
        return _Response(body)


def _run_resolver(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    requested_version: str,
    payload: dict[str, Any],
    stub: _StubReleaseApi | None = None,
) -> tuple[str, _StubReleaseApi]:
    """Execute the workflow resolver block and return its GITHUB_OUTPUT."""
    monkeypatch.chdir(REPO_ROOT)
    monkeypatch.setenv("REQUESTED_VERSION", requested_version)
    monkeypatch.setenv("RELEASES_API_TOKEN", "stub-token")
    output_path = tmp_path / "github-output.txt"
    output_path.write_text("", encoding="utf-8")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))

    if stub is None:
        stub = _StubReleaseApi(payload)
    monkeypatch.setattr("urllib.request.urlopen", stub)

    saved_path = list(sys.path)
    try:
        code = compile(_resolver_source(), "install-verify-resolver", "exec")
        exec(code, {"__name__": "install_verify_resolver"})  # noqa: S102
    finally:
        sys.path[:] = saved_path
    return output_path.read_text(encoding="utf-8"), stub


def _parse_output(text: str) -> dict[str, str]:
    """Parse GITHUB_OUTPUT lines into a key/value map."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        key, separator, value = line.partition("=")
        assert separator == "=", line
        values[key] = value
    return values


def test_stable_tag_is_accepted_and_keeps_asset_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _release_payload("v0.9.4")
    output, stub = _run_resolver(tmp_path, monkeypatch, "v0.9.4", payload)

    values = _parse_output(output)
    assert set(values) == {
        "targets",
        "ubuntu_targets",
        "manifest_url",
        "manifest_signature_url",
    }
    assert values["manifest_url"] == MANIFEST_URL
    assert values["manifest_signature_url"] == MANIFEST_ASC_URL

    ubuntu_targets = json.loads(values["ubuntu_targets"])
    assert len(ubuntu_targets) == 4
    assert {t["expected_artifact_name"] for t in ubuntu_targets} == set(
        _ubuntu_asset_names("0.9.4")
    )
    assert all(t["expected_install_success"] for t in ubuntu_targets)
    assert any(
        url.endswith("/releases/tags/v0.9.4") for url in stub.requested_urls
    )


def test_prerelease_tag_is_accepted_and_resolves_prerelease_assets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _release_payload("v1.0.0-rc.1")
    output, stub = _run_resolver(tmp_path, monkeypatch, "v1.0.0-rc.1", payload)

    values = _parse_output(output)
    ubuntu_targets = json.loads(values["ubuntu_targets"])
    assert len(ubuntu_targets) == 4
    for target in ubuntu_targets:
        assert target["expected_install_success"] is True
        assert target["expected_error_category"] == ""
        assert target["expected_sha256"]
        assert "1.0.0-rc.1" in target["expected_artifact_name"]
    assert {t["expected_artifact_name"] for t in ubuntu_targets} == set(
        _ubuntu_asset_names("1.0.0-rc.1")
    )
    assert any(
        url.endswith("/releases/tags/v1.0.0-rc.1") for url in stub.requested_urls
    )

    nginx_targets = json.loads(values["targets"])
    assert nginx_targets
    for target in nginx_targets:
        assert target["expected_artifact_name"].startswith(
            "ngx_http_markdown_filter_module-"
        )


def test_latest_release_path_stays_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _release_payload("v0.9.4")
    _output, stub = _run_resolver(tmp_path, monkeypatch, "", payload)

    assert any(url.endswith("/releases/latest") for url in stub.requested_urls)
    assert not any("/releases/tags/" in url for url in stub.requested_urls)


def test_surrounding_whitespace_is_trimmed_before_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep the pre-existing trim of the dispatch input.

    The ref input step trims the same way.  Internal whitespace is rejected
    by the tag grammar and is covered below.
    """
    payload = _release_payload("v1.0.0-rc.1")
    output, _stub = _run_resolver(
        tmp_path, monkeypatch, "  v1.0.0-rc.1  ", payload
    )

    ubuntu_targets = json.loads(_parse_output(output)["ubuntu_targets"])
    assert {t["expected_artifact_name"] for t in ubuntu_targets} == set(
        _ubuntu_asset_names("1.0.0-rc.1")
    )


@pytest.mark.parametrize(
    "requested_version",
    [
        "v1.0.0-",
        "v1.0.0-rc..1",
        "v1.0.0-rc.",
        "1.0.0-rc.1",
        "refs/tags/v1.0.0",
        "-v1.0.0-rc.1",
        "v1.0.0 rc.1",
        "v1.0.0-rc .1",
        "v1.0.0\t-rc.1",
        "v1.0.0-rc_1",
        "v1.0.0-rc.1+build.7",
        "v1",
        "v1.0",
        "v1.0.0.0",
        "vv1.0.0",
        "V1.0.0-rc.1",
    ],
)
def test_malformed_version_is_rejected_before_the_network(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    requested_version: str,
) -> None:
    payload = _release_payload("v0.9.4")
    stub = _StubReleaseApi(payload)

    with pytest.raises(SystemExit) as excinfo:
        _run_resolver(tmp_path, monkeypatch, requested_version, payload, stub=stub)

    message = str(excinfo.value)
    assert "published tag" in message
    assert "prerelease" in message
    assert "v1.0.0-rc.1" in message
    assert (tmp_path / "github-output.txt").read_text(encoding="utf-8") == ""
    assert stub.requested_urls == []
