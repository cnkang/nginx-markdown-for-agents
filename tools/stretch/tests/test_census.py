"""The census accepts the a5dd3584 fixture and rejects an off-by-one."""

from __future__ import annotations

import copy
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import census


def test_fixture_matches_a5dd3584_recount():
    measured = census.census_dict(census.FIXTURE_COMMIT)
    fixture = census.load_fixture()
    assert census.mismatch(measured, fixture) == []
    groups = {row["group"]: row["lines"] for row in fixture["groups"]}
    assert groups["c_module_src"] == 44835
    assert groups["rust_src"] == 47600
    assert fixture["production_lines"] == 44835 + 47600
    assert fixture["tracked_lines"] == 1231207
    assert fixture["proptest_files"] == 28
    assert fixture["fuzz_targets"] == 15
    assert fixture["baseline_092"]["platform"] == "linux-x86_64"
    assert (
        fixture["baseline_092"]["git_commit"]
        == "712c5300228373677c367e6c0d83ac9d729ff63b"
    )


def test_text_lines_counts_a_bare_cr_final_line():
    assert census.text_lines(b"") == 0
    assert census.text_lines(b"abc") == 1
    assert census.text_lines(b"abc\n") == 1
    assert census.text_lines(b"abc\r\n") == 1
    assert census.text_lines(b"abc\r") == 1
    assert census.text_lines(b"abc\ndef\r") == 2


def test_git_env_drops_location_overrides(monkeypatch):
    monkeypatch.setenv("GIT_DIR", "/tmp/not-this-repo")
    monkeypatch.setenv("GIT_WORK_TREE", "/tmp/not-this-repo")
    monkeypatch.setenv("GIT_OBJECT_DIRECTORY", "/tmp/not-this-repo/objects")
    env = census.git_env()
    assert "GIT_DIR" not in env
    assert "GIT_WORK_TREE" not in env
    assert "GIT_OBJECT_DIRECTORY" not in env
    assert env["GIT_NO_REPLACE_OBJECTS"] == "1"


def test_head_commit_ignores_inherited_git_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_DIR", str(tmp_path))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))
    monkeypatch.setenv("GIT_OBJECT_DIRECTORY", str(tmp_path / "objects"))
    commit = census.head_commit(census.repo_root())
    assert len(commit) == 40


def test_rejects_production_lines_off_by_one():
    measured = census.census_dict(census.FIXTURE_COMMIT)
    fixture = census.load_fixture()
    broken = copy.deepcopy(fixture)
    broken["production_lines"] += 1
    reasons = census.mismatch(measured, broken)
    assert reasons == [
        "production_lines measured %s fixture %s"
        % (measured["production_lines"], broken["production_lines"])
    ]
