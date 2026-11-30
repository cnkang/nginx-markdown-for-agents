"""Tests for the source-aware install-verification target model."""

from __future__ import annotations

from tools.ci.ubuntu_native_targets import (
    NGINX_ORG_MIN_BY_SUITE,
    UBUNTU_NATIVE_SUITES,
    nginx_org_version_for_suite,
    ubuntu_native_targets,
)


def _asset(
    release: str, suite: str, revision: str, arch: str
) -> str:
    return (
        "nginx-module-markdown-for-agents-ubuntu_"
        f"{release}_ubuntu-{suite}_nginx-{revision}_{arch}.deb"
    )


def _fixture() -> tuple[set[str], dict[str, str], dict[str, str]]:
    names = {
        _asset("0.9.4", "24.04", "1.24.0-2ubuntu7.21", "amd64"),
        _asset("0.9.4", "24.04", "1.24.0-2ubuntu7.21", "arm64"),
        _asset("0.9.4", "26.04", "1.28.3-2ubuntu1.14", "amd64"),
        _asset("0.9.4", "26.04", "1.28.3-2ubuntu1.14", "arm64"),
    }
    urls = {name: f"https://example.invalid/{name}" for name in names}
    digests = {name: f"{index:064x}" for index, name in enumerate(sorted(names))}
    return names, urls, digests


def test_ubuntu_native_targets_cover_both_suites_and_architectures() -> None:
    names, urls, digests = _fixture()

    targets = ubuntu_native_targets("0.9.4", names, urls, digests)

    assert len(targets) == 4
    by_key = {(t["ubuntu_suite"], t["ubuntu_arch"]): t for t in targets}
    assert set(by_key) == {
        ("24.04", "amd64"),
        ("24.04", "arm64"),
        ("26.04", "amd64"),
        ("26.04", "arm64"),
    }
    assert by_key[("24.04", "amd64")]["expected_nginx_revision"] == (
        "1.24.0-2ubuntu7.21"
    )
    assert by_key[("26.04", "arm64")]["expected_nginx_revision"] == (
        "1.28.3-2ubuntu1.14"
    )
    assert by_key[("24.04", "amd64")]["nginx"] == "1.24.0"
    assert by_key[("26.04", "arm64")]["nginx"] == "1.28.3"
    assert by_key[("24.04", "arm64")]["runner"] == "ubuntu-24.04-arm"
    assert by_key[("26.04", "amd64")]["source"] == "ubuntu-default-repo"
    assert by_key[("24.04", "amd64")]["expected_install_success"] is True


def test_missing_asset_is_a_failing_target_not_a_skip() -> None:
    names, urls, digests = _fixture()
    names.remove(_asset("0.9.4", "24.04", "1.24.0-2ubuntu7.21", "arm64"))

    targets = ubuntu_native_targets("0.9.4", names, urls, digests)
    target = next(
        t
        for t in targets
        if t["ubuntu_suite"] == "24.04" and t["ubuntu_arch"] == "arm64"
    )

    assert target["expected_install_success"] is False
    assert target["expected_error_category"] == "missing_artifact"


def test_ambiguous_asset_is_rejected() -> None:
    names, urls, digests = _fixture()
    extra = _asset("0.9.4", "24.04", "1.24.0-2ubuntu7.22", "amd64")
    names.add(extra)
    urls[extra] = "https://example.invalid/extra"
    digests[extra] = "f" * 64

    targets = ubuntu_native_targets("0.9.4", names, urls, digests)
    target = next(
        t
        for t in targets
        if t["ubuntu_suite"] == "24.04" and t["ubuntu_arch"] == "amd64"
    )

    assert target["expected_install_success"] is False
    assert target["expected_error_category"] == "ambiguous_artifact"


def test_missing_checksum_is_a_failing_target() -> None:
    names, urls, digests = _fixture()
    removed = _asset("0.9.4", "26.04", "1.28.3-2ubuntu1.14", "amd64")
    del digests[removed]

    targets = ubuntu_native_targets("0.9.4", names, urls, digests)
    target = next(
        t
        for t in targets
        if t["ubuntu_suite"] == "26.04" and t["ubuntu_arch"] == "amd64"
    )

    assert target["expected_install_success"] is False
    assert target["expected_error_category"] == "missing_checksum"


def test_nginx_org_minimum_keeps_native_lower_bound_separate() -> None:
    assert NGINX_ORG_MIN_BY_SUITE["24.04"] == "1.26.3"
    assert UBUNTU_NATIVE_SUITES["24.04"]["nginx"] == "1.24.0"
    assert nginx_org_version_for_suite("1.24.0", "24.04") == "1.26.3"
    assert nginx_org_version_for_suite("1.30.7", "24.04") == "1.30.7"
    assert nginx_org_version_for_suite("1.24.0", "22.04") == "1.24.0"
