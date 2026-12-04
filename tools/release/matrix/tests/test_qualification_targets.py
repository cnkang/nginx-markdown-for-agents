"""Tests for the pending-target qualification selector."""

from __future__ import annotations

import pytest

from tools.release.matrix.qualification_targets import (
    OWNER,
    QualificationTargetError,
    parse_versions,
    select_entries,
)


def _entries(version: str = "1.30.8") -> list[dict]:
    rows = []
    for libc, arch, target in (
        ("glibc", "amd64", "x86_64"),
        ("glibc", "arm64", "aarch64"),
        ("musl", "amd64", "x86_64"),
        ("musl", "arm64", "aarch64"),
    ):
        rows.append(
            {
                "nginx_version": version,
                "owner_workflow": OWNER,
                "source": "nginx.org",
                "artifact_type": "dynamic-module",
                "os": "linux",
                "libc": libc,
                "arch": arch,
                "target": target,
                "support_tier": "best-effort",
                "verification_state": "pending",
                "release_blocking": False,
            }
        )
    return rows


def test_parse_versions_deduplicates_and_preserves_order() -> None:
    assert parse_versions("1.31.10, 1.30.8,1.31.10") == ["1.31.10", "1.30.8"]


@pytest.mark.parametrize("raw", ["1.30", "1.30.8;rm -rf /", "v1.30.8"])
def test_parse_versions_rejects_invalid_tokens(raw: str) -> None:
    with pytest.raises(QualificationTargetError):
        parse_versions(raw)


def test_parse_versions_rejects_too_many_targets() -> None:
    raw = ",".join(f"1.30.{index}" for index in range(17))
    with pytest.raises(QualificationTargetError):
        parse_versions(raw)


def test_select_entries_returns_the_complete_identity_set() -> None:
    rows = select_entries(_entries(), ["1.30.8"])

    assert [(row["libc"], row["arch"]) for row in rows] == [
        ("glibc", "amd64"),
        ("glibc", "arm64"),
        ("musl", "amd64"),
        ("musl", "arm64"),
    ]


def test_select_entries_rejects_supported_rows() -> None:
    rows = _entries()
    rows[0]["support_tier"] = "supported"
    rows[0]["verification_state"] = "verified"

    with pytest.raises(QualificationTargetError, match="not a pending"):
        select_entries(rows, ["1.30.8"])


def test_select_entries_rejects_an_incomplete_identity_set() -> None:
    rows = _entries()[:3]
    with pytest.raises(QualificationTargetError, match="incomplete"):
        select_entries(rows, ["1.30.8"])


def test_select_entries_accepts_target_only_rows() -> None:
    rows = _entries()
    for row in rows:
        row.pop("arch")

    selected = select_entries(rows, ["1.30.8"])

    assert [(row["libc"], row["arch"]) for row in selected] == [
        ("glibc", "amd64"),
        ("glibc", "arm64"),
        ("musl", "amd64"),
        ("musl", "arm64"),
    ]
    assert {row["musl_arch"] for row in selected} == {"x86_64", "aarch64"}


def test_select_entries_ignores_unrelated_rows() -> None:
    rows = _entries()
    rows.append(
        {
            "nginx_version": "1.30.8",
            "owner_workflow": "other-workflow",
            "source": "nginx.org",
            "artifact_type": "dynamic-module",
            "os": "linux",
            "libc": "glibc",
            "arch": "amd64",
            "support_tier": "supported",
            "verification_state": "verified",
        }
    )

    assert len(select_entries(rows, ["1.30.8"])) == 4
