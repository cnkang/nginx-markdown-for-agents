#!/usr/bin/env python3
"""Select explicitly requested pending NGINX targets for qualification.

The release workflow normally builds only supported, release-blocking matrix
rows.  A pending row needs real build and runtime evidence before a maintainer
can promote it, so this module exposes a narrow, dispatch-only selection lane:

* only versions named by the operator are considered;
* only ``best-effort`` + ``pending`` dynamic-module rows owned by the release
  workflow are eligible;
* every requested version must resolve to the complete glibc/musl × amd64/
  arm64 identity set;
* a supported or verified row is rejected rather than silently rebuilt.

The caller still owns artifact production and evidence writing.  This module
never promotes a row.
"""

from __future__ import annotations

import re

OWNER = ".github/workflows/release-packages.yml"
MAX_TARGETS = 16
_VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
_ARCHS = ("amd64", "arm64")
_LIBCS = ("glibc", "musl")


class QualificationTargetError(ValueError):
    """Raised when a requested qualification target is not eligible."""


def parse_versions(raw: str) -> list[str]:
    """Parse a comma-separated version list, preserving request order."""
    versions: list[str] = []
    for token in raw.split(","):
        version = token.strip()
        if not version:
            continue
        if not _VERSION_RE.match(version):
            raise QualificationTargetError(
                f"invalid qualification version: {version!r}"
            )
        if version not in versions:
            versions.append(version)
    if len(versions) > MAX_TARGETS:
        raise QualificationTargetError(
            f"too many qualification versions: {len(versions)} > {MAX_TARGETS}"
        )
    return versions


def _is_eligible_row(entry: dict) -> bool:
    """Return whether a row belongs to the release-owned nginx.org module set."""
    return (
        entry.get("owner_workflow") == OWNER
        and entry.get("source") == "nginx.org"
        and entry.get("artifact_type") == "dynamic-module"
        and entry.get("os") == "linux"
    )


def _row_arch(entry: dict) -> str | None:
    """Resolve a canonical row's package architecture."""
    arch = entry.get("arch")
    if arch is None and entry.get("target"):
        arch = {
            "x86_64": "amd64",
            "aarch64": "arm64",
            "amd64": "amd64",
            "arm64": "arm64",
        }.get(entry["target"])
    return arch


def _validated_row(entry: dict) -> dict:
    """Validate one pending row and return its qualification identity."""
    version = entry["nginx_version"]
    if (
        entry.get("support_tier") != "best-effort"
        or entry.get("verification_state") != "pending"
    ):
        raise QualificationTargetError(
            f"{version} is not a pending best-effort target"
        )
    arch = _row_arch(entry)
    libc = entry.get("libc")
    if arch not in _ARCHS or libc not in _LIBCS:
        raise QualificationTargetError(
            f"{version} has an unsupported identity: {libc}/{arch}"
        )
    return {
        "nginx_version": version,
        "libc": libc,
        "arch": arch,
        "musl_arch": "x86_64" if arch == "amd64" else "aarch64",
    }


def _require_complete(selected: dict[tuple[str, str, str], dict], version: str) -> None:
    """Reject a requested version that lacks a complete identity set."""
    identities = {
        (libc, arch)
        for (row_version, libc, arch) in selected
        if row_version == version
    }
    expected = {(libc, arch) for libc in _LIBCS for arch in _ARCHS}
    if identities != expected:
        missing = sorted(expected - identities)
        raise QualificationTargetError(
            f"{version} has an incomplete target set; missing {missing}"
        )


def select_entries(entries: list[dict], versions: list[str]) -> list[dict]:
    """Return eligible dynamic-module rows for the requested versions."""
    if not versions:
        return []

    requested = set(versions)
    selected: dict[tuple[str, str, str], dict] = {}
    for entry in entries:
        if entry.get("nginx_version") not in requested:
            continue
        if not _is_eligible_row(entry):
            continue
        row = _validated_row(entry)
        selected[(row["nginx_version"], row["libc"], row["arch"])] = row

    for version in versions:
        _require_complete(selected, version)

    return [
        selected[key]
        for key in sorted(
            selected,
            key=lambda item: (
                tuple(int(part) for part in item[0].split(".")),
                item[1],
                item[2],
            ),
        )
    ]
