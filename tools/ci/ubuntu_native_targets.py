"""Resolve Ubuntu-native install-verification targets.

The install-verification workflow distinguishes three NGINX sources:

* ``nginx.org`` packages, selected by upstream version,
* the Ubuntu Archive package, selected by suite and exact package revision,
* official NGINX container images.

This module owns the Ubuntu-native target model so the selection rules are
unit tested instead of living only in workflow YAML.  The published release
asset name embeds the module version, Ubuntu suite, exact NGINX package
revision, and architecture.  A target is valid only when exactly one asset
matches that identity and the signed checksum manifest lists it.
"""

from __future__ import annotations

from typing import Any

# Pinned multi-architecture Ubuntu images used by the release workflow.  The
# same digest is used here so a target cannot silently move to a different
# archive state between the build and the install verification.
UBUNTU_NATIVE_SUITES: dict[str, dict[str, str]] = {
    "24.04": {
        "nginx": "1.24.0",
        "image": (
            "docker.io/library/ubuntu@"
            "sha256:fe81560990fae86dc4743202b2cb4d3df98d0bcf949173cecef15ce1127ef852"
        ),
    },
    "26.04": {
        "nginx": "1.28.3",
        "image": (
            "docker.io/library/ubuntu@"
            "sha256:6a06111c3b0a8600feadb270aec771dc239bf407b25625f93f44ab00e11f4d3c"
        ),
    },
}

# nginx.org does not publish every supported upstream version for every
# Ubuntu suite.  The first version in the supported release matrix that
# nginx.org publishes for noble is 1.26.3 (1.26.0 is not a matrix version);
# the native 1.24.0 target is covered by the Ubuntu Archive package instead.
NGINX_ORG_MIN_BY_SUITE: dict[str, str] = {
    "24.04": "1.26.3",
}

ARCH_TO_RUNNER = {
    "amd64": "ubuntu-24.04",
    "arm64": "ubuntu-24.04-arm",
}

ARCH_TO_MACHINE = {
    "amd64": "x86_64",
    "arm64": "aarch64",
}


def _asset_revision(asset_name: str, suite: str, arch: str) -> str:
    suffix = f"_{arch}.deb"
    if not asset_name.endswith(suffix):
        raise ValueError(f"asset does not end with {suffix}: {asset_name}")
    stem = asset_name[: -len(suffix)]
    marker = f"_ubuntu-{suite}_nginx-"
    if marker not in stem:
        raise ValueError(f"asset does not carry suite {suite}: {asset_name}")
    revision = stem.rsplit(marker, 1)[1]
    if not revision or "-" not in revision:
        raise ValueError(f"asset does not carry an exact revision: {asset_name}")
    return revision


def _base_target(suite: str, arch: str, suite_spec: dict[str, str]) -> dict[str, Any]:
    return {
        "source": "ubuntu-default-repo",
        "artifact_type": "ubuntu-native-deb",
        "nginx": suite_spec["nginx"],
        "os_type": "glibc",
        "arch": ARCH_TO_MACHINE[arch],
        "runner": ARCH_TO_RUNNER[arch],
        "container": suite_spec["image"],
        "pkg_manager": "apt",
        "nginx_install_method": "ubuntu-native",
        "ubuntu_suite": suite,
        "ubuntu_arch": arch,
        "environment_slug": f"ubuntu-{suite.replace('.', '')}-native-glibc-{arch}",
        "name": (
            f"Ubuntu {suite} native (glibc {ARCH_TO_MACHINE[arch]}) "
            f"— nginx {suite_spec['nginx']} (Ubuntu Archive)"
        ),
        "artifact_name": (
            f"install-verify-ubuntu-{suite.replace('.', '')}-native-{arch}"
        ),
    }


def _matching_assets(
    release_version: str, suite: str, arch: str, asset_names: set[str]
) -> list[str]:
    prefix = (
        "nginx-module-markdown-for-agents-ubuntu_"
        f"{release_version}_ubuntu-{suite}_nginx-"
    )
    suffix = f"_{arch}.deb"
    return sorted(
        name
        for name in asset_names
        if name.startswith(prefix) and name.endswith(suffix)
    )


def _missing_asset_target(
    target: dict[str, Any], matches: list[str]
) -> dict[str, Any]:
    target.update(
        {
            "expected_install_success": False,
            "expected_error_category": (
                "missing_artifact" if not matches else "ambiguous_artifact"
            ),
            "expected_artifact_name": "",
            "expected_sha256": "",
            "asset_url": "",
            "expected_nginx_revision": "",
        }
    )
    return target


def _resolved_asset_target(
    target: dict[str, Any],
    asset_name: str,
    suite: str,
    arch: str,
    asset_urls: dict[str, str],
    manifest_digests: dict[str, str],
) -> dict[str, Any]:
    revision = _asset_revision(asset_name, suite, arch)
    digest = manifest_digests.get(asset_name, "")
    target.update(
        {
            "expected_install_success": bool(digest),
            "expected_error_category": "" if digest else "missing_checksum",
            "expected_artifact_name": asset_name,
            "expected_sha256": digest,
            "asset_url": asset_urls.get(asset_name, ""),
            "expected_nginx_revision": revision,
        }
    )
    return target


def ubuntu_native_targets(
    release_version: str,
    asset_names: set[str],
    asset_urls: dict[str, str],
    manifest_digests: dict[str, str],
) -> list[dict[str, Any]]:
    """Return one target per Ubuntu suite and architecture.

    A missing or ambiguous asset produces a target with
    ``expected_install_success`` false and a concrete error category.  The
    workflow must fail that target instead of skipping it.
    """
    targets: list[dict[str, Any]] = []
    for suite, suite_spec in UBUNTU_NATIVE_SUITES.items():
        for arch in ("amd64", "arm64"):
            target = _base_target(suite, arch, suite_spec)
            matches = _matching_assets(
                release_version, suite, arch, asset_names
            )
            if len(matches) != 1:
                targets.append(_missing_asset_target(target, matches))
                continue
            targets.append(
                _resolved_asset_target(
                    target,
                    matches[0],
                    suite,
                    arch,
                    asset_urls,
                    manifest_digests,
                )
            )
    return targets


def nginx_org_version_for_suite(
    requested: str, suite: str
) -> str:
    """Raise a requested nginx.org version to the suite's published minimum."""
    minimum = NGINX_ORG_MIN_BY_SUITE.get(suite)
    if minimum is None:
        return requested
    requested_parts = tuple(int(part) for part in requested.split("."))
    minimum_parts = tuple(int(part) for part in minimum.split("."))
    return minimum if requested_parts < minimum_parts else requested
