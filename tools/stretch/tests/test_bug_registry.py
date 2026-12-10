"""Bounded registry rows keep their ids and do not invent inputs."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bug_registry


_CHANGELOG = """## [1.0.0-rc.1] - 2026-12-04

### Added

- The docs now list the gate.
- The parser rejects a NUL byte.

## [0.9.4] - 2026-11-22

### Changed

- Packaging metadata keeps the prerelease below the final release.

## [0.9.3] - 2026-11-02

- This bullet is outside the bounded sections.
"""

_MAPPING = """
| 1. Headers precede body bytes | production | [`stream_commit_test.c`](../../components/nginx-module/tests/unit/stream_commit_test.c) |
| 2. NGX_AGAIN | production | [`stream_postcommit_test.c`](../../components/nginx-module/tests/unit/stream_postcommit_test.c) |
| 3. NGX_DONE | production | [`stream_postcommit_test.c`](../../components/nginx-module/tests/unit/stream_postcommit_test.c) |
| 4. Latches | production | [`stream_postcommit_test.c`](../../components/nginx-module/tests/unit/stream_postcommit_test.c) |
| 5. Cleanup | production | [`stream_replay_test.c`](../../components/nginx-module/tests/unit/stream_replay_test.c) |
| 6. Allocation | production | [`streaming_replay_overflow_security_test.c`](../../components/nginx-module/tests/unit/streaming_replay_overflow_security_test.c) |
| 7. FFI | production | [`ffi_test.rs`](../../components/rust-converter/tests/ffi_test.rs) |
| 8. Metrics | production | [`metrics_v1_renderer_test.c`](../../components/nginx-module/tests/unit/metrics_v1_renderer_test.c) |
"""


def test_fixture_bullet_becomes_one_row_and_docs_are_not_behavior() -> None:
    rows = bug_registry.extract(_CHANGELOG, _MAPPING, "docs/architecture")
    changelog_rows = [row for row in rows if row["source"] == "CHANGELOG.md"]
    assert [row["id"] for row in changelog_rows] == [
        "changelog:1.0.0-rc.1:001",
        "changelog:1.0.0-rc.1:002",
        "changelog:0.9.4:001",
    ]
    docs = changelog_rows[0]
    assert docs["class"] == "not_a_behavior"
    assert docs["input"] is None
    assert docs["disposition"] == "unclassified"
    behavior = changelog_rows[1]
    assert behavior["class"] == "behavior"
    assert behavior["input"] is None
    assert "outside" not in {row["id"] for row in rows}


def test_second_extract_keeps_ids_and_lts_rows_cite_tests() -> None:
    first = bug_registry.extract(_CHANGELOG, _MAPPING, "docs/architecture")
    second = bug_registry.extract(_CHANGELOG, _MAPPING, "docs/architecture")
    assert bug_registry.identity(first) == bug_registry.identity(second)
    lts = [row for row in first if row["id"].startswith("lts-r018:")]
    assert len(lts) == 8
    assert lts[0]["test_path"] == (
        "components/nginx-module/tests/unit/stream_commit_test.c"
    )
    assert lts[0]["input"] is None
    assert lts[0]["class"] == "lifecycle"


def test_repo_seed_matches_extract_and_test_paths_exist() -> None:
    root = Path(__file__).resolve().parents[3]
    rows = bug_registry._extract_repo(root)
    seed = bug_registry._load_seed()
    assert bug_registry.identity(rows) == bug_registry.identity(seed["rows"])
    assert seed["scope"] == "bounded"
    assert bug_registry.seed_problems(seed) == []
    assert bug_registry._lts_paths_exist(root, rows)


def test_check_reads_the_seed_once(monkeypatch) -> None:
    calls = {"n": 0}
    real = bug_registry._load_seed

    def once() -> dict:
        calls["n"] += 1
        return real()

    monkeypatch.setattr(bug_registry, "_load_seed", once)
    assert bug_registry.main(["--check"]) == 0
    assert calls["n"] == 1


def test_duplicate_lts_id_is_rejected() -> None:
    link = "../../components/nginx-module/tests/unit/stream_commit_test.c"
    lines = [
        f"| {number}. item | [`t.c`]({link}) |"
        for number in (1, 1, 2, 3, 4, 5, 6, 7)
    ]
    try:
        bug_registry._lts_rows("\n".join(lines), "docs/architecture")
    except bug_registry.RegistryError as exc:
        assert "duplicate" in str(exc)
    else:
        raise AssertionError("duplicate id was accepted")


def test_escaped_lts_link_is_not_a_test_path() -> None:
    line = "| 1. item | [`t.c`](../../../../../../../../etc/passwd) |"
    assert bug_registry._first_test_path(line, "docs/architecture") is None
    root = Path(__file__).resolve().parents[3]
    assert not bug_registry._inside_repo(root, "/etc/passwd")


def test_seed_shape_requires_scope_and_row_keys() -> None:
    reasons = bug_registry.seed_problems({"scope": "all-commits", "rows": [{"id": "x"}]})
    assert any("bounded" in reason for reason in reasons)
    assert any("missing" in reason for reason in reasons)


def test_saved_state_replaces_the_extract_defaults() -> None:
    rows = [
        {
            "id": "a",
            "disposition": "unclassified",
            "input": None,
            "observable": None,
        }
    ]
    saved = [
        {
            "id": "a",
            "disposition": "property",
            "input": "NUL byte",
            "observable": "request rejected",
        }
    ]
    merged = bug_registry._with_seed_state(rows, saved)
    assert merged[0]["disposition"] == "property"
    assert merged[0]["input"] == "NUL byte"
    assert merged[0]["observable"] == "request rejected"


def test_identity_ignores_evidence_and_disposition() -> None:
    defined = {
        "id": "a",
        "source": "CHANGELOG.md",
        "class": "behavior",
        "input": "NUL byte",
        "observable": "request rejected",
        "disposition": "property",
        "test_path": None,
    }
    edited = {
        **defined,
        "input": None,
        "observable": None,
        "disposition": "unclassified",
    }
    assert bug_registry.identity([defined]) == bug_registry.identity([edited])
    assert "input" not in bug_registry.identity([defined])[0]


def test_p1_can_leave_inconclusive_once_evidence_is_complete() -> None:
    rows = [
        {
            "id": "a",
            "class": "behavior",
            "disposition": "unclassified",
            "input": "NUL byte",
            "observable": "request rejected",
        }
    ]
    assert bug_registry.p1_result(rows) == "behavior"


def test_repo_root_ignores_inherited_git_dir(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GIT_DIR", str(tmp_path))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))
    root = bug_registry._repo_root()
    assert (root / "tools/stretch/bug_registry.py").is_file()


def test_extract_repo_wraps_missing_sources(tmp_path: Path) -> None:
    with pytest.raises(bug_registry.RegistryError, match="cannot read registry sources"):
        bug_registry._extract_repo(tmp_path)


def test_load_seed_wraps_invalid_json(tmp_path: Path, monkeypatch) -> None:
    seed = tmp_path / "seed.json"
    seed.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(bug_registry, "SEED_NAME", str(seed))
    with pytest.raises(bug_registry.RegistryError, match="cannot read seed"):
        bug_registry._load_seed()


def test_largest_open_class_has_no_input_so_p1_stays_inconclusive() -> None:
    seed = bug_registry._load_seed()
    assert bug_registry.p1_result(seed["rows"]) == "INCONCLUSIVE"
    assert seed["p1"] == "INCONCLUSIVE"
    assert all(row["input"] is None for row in seed["rows"])
    assert set(seed["class_status"].values()) == {"open"}
