"""Validate the bounded registry's source identities and evidence."""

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


def test_fixture_bullets_become_rows_in_source_order() -> None:
    rows = bug_registry.extract(_CHANGELOG, _MAPPING, "docs/architecture")
    changelog_rows = [row for row in rows if row["source"] == "CHANGELOG.md"]
    assert [row["id"] for row in changelog_rows] == [
        "changelog:1.0.0-rc.1:001",
        "changelog:1.0.0-rc.1:002",
        "changelog:0.9.4:001",
    ]
    assert all(row["input"] is None for row in changelog_rows)
    assert all(row["disposition"] == "unclassified" for row in changelog_rows)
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
    assert bug_registry.corpus_problems(seed, rows, root) == []
    assert bug_registry.histogram(rows) == {
        "behavior": 1, "compatibility": 5, "lifecycle": 8, "release_tooling": 6,
    }


def test_matching_seed_edits_cannot_override_the_immutable_source() -> None:
    root = Path(__file__).resolve().parents[3]
    seed = bug_registry._load_seed()
    extracted = bug_registry._extract_repo(root)
    extracted[0]["source_sha256"] = "1" * 64
    seed["rows"][0]["source_sha256"] = "1" * 64
    assert bug_registry.corpus_problems(seed, extracted, root) == [
        "current source identities differ from the immutable registry sources"
    ]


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


@pytest.mark.parametrize("bullets", [
    "- The parser rejects a NUL byte.\n- The docs now list the gate.",
    "- The docs now list a different gate.\n- The parser rejects a NUL byte.",
    "- The docs now list the gate.\nThis line adds a detail.\n"
    + "- The parser rejects a NUL byte.",
    "- The docs now list the gate.\n  This line adds a detail.\n"
    + "- The parser rejects a NUL byte.",
    "- The docs now list the gate.\n\n  This paragraph adds a detail.\n"
    + "- The parser rejects a NUL byte.",
])
def test_same_class_source_edits_invalidate_saved_dispositions(bullets: str) -> None:
    original = "- The docs now list the gate.\n- The parser rejects a NUL byte."
    old = bug_registry._changelog_rows(_CHANGELOG, "1.0.0-rc.1")
    updated = bug_registry._changelog_rows(
        _CHANGELOG.replace(original, bullets), "1.0.0-rc.1",
    )
    old[0]["disposition"] = "existing_test"
    assert [row["id"] for row in old] == [row["id"] for row in updated]
    assert [row["class"] for row in old] == [row["class"] for row in updated]
    assert "changelog:1.0.0-rc.1:001 source identity differs from the extract" in (
        bug_registry._identity_problems(old, updated)
    )


@pytest.mark.parametrize(("edit", "message"), [
    ("duplicate", "duplicate row id"),
    ("missing", "missing row"),
    ("unexpected", "unexpected row"),
    ("absolute", "invalid test_path"),
    ("parent", "invalid test_path"),
    ("missing-file", "invalid test_path"),
    ("path-type", "invalid test_path"),
    ("observation-type", "invalid observable"),
    ("invalid-digest", "invalid source_sha256"),
    ("unknown-disposition", "unknown disposition"),
])
def test_corpus_rejects_invalid_seed(
    edit: str, message: str, tmp_path: Path,
) -> None:
    root = Path(__file__).resolve().parents[3]
    extracted = bug_registry._extract_repo(root)
    seed = bug_registry._load_seed()
    rows = seed["rows"]
    if edit == "duplicate":
        rows.append(rows[0])
    elif edit == "missing":
        rows.pop()
    elif edit == "unexpected":
        rows.append({**rows[0], "id": "changelog:outside-scope:001"})
    else:
        _change_evidence(rows[0], edit, tmp_path)
    assert any(message in reason for reason in bug_registry.corpus_problems(seed, extracted, root))


def _change_evidence(row: dict, edit: str, tmp_path: Path) -> None:
    key, value = {
        "absolute": ("test_path", str(tmp_path / "outside")),
        "parent": ("test_path", "tools/stretch/../../AGENTS.md"),
        "missing-file": ("test_path", "tools/stretch/no-such-test.py"),
        "path-type": ("test_path", []),
        "observation-type": ("observable", {"unexpected": "record"}),
        "invalid-digest": ("source_sha256", "broken"),
        "unknown-disposition": ("disposition", ["property"]),
    }[edit]
    row[key] = value


def test_test_path_rejects_a_symlink_outside_the_repo(tmp_path: Path) -> None:
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    outside = tmp_path / "outside.py"
    outside.touch()
    (checkout / "link.py").symlink_to(outside)
    assert not bug_registry._inside_repo(checkout, "link.py")


def test_seed_shape_requires_scope_and_row_keys() -> None:
    reasons = bug_registry.seed_problems({"scope": "all-commits", "rows": [{"id": "x"}]})
    assert any("bounded" in reason for reason in reasons)
    assert any("missing" in reason for reason in reasons)


def test_check_rejects_a_null_seed(monkeypatch, capsys) -> None:
    monkeypatch.setattr(bug_registry, "_load_seed", lambda: None)
    assert bug_registry.main(["--check"]) == 1
    assert "seed is not an object" in capsys.readouterr().err


def test_report_uses_reviewed_disposition(monkeypatch, capsys) -> None:
    seed = bug_registry._load_seed()
    first = seed["rows"][0]
    first["disposition"] = "existing_test"
    monkeypatch.setattr(bug_registry, "_load_seed", lambda: seed)
    assert bug_registry.main(["--check"]) == 0
    report = capsys.readouterr().out
    assert f"{first['id']}\t{first['class']}\texisting_test" in report
    assert first["input"] in report
    assert first["observable"] in report
    assert first["test_path"] in report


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
