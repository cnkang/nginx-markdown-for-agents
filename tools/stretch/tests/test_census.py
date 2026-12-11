"""The census accepts the a5dd3584 fixture and rejects an off-by-one."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest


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
    assert fixture["fuzz_targets"] == 14
    assert fixture["baseline_092"]["platform"] == "linux-x86_64"
    assert (
        fixture["baseline_092"]["git_commit"]
        == "712c5300228373677c367e6c0d83ac9d729ff63b"
    )


def test_text_lines_counts_lf_delimited_lines():
    assert census.text_lines(b"") == 0
    assert census.text_lines(b"abc") == 1
    assert census.text_lines(b"abc\n") == 1
    assert census.text_lines(b"abc\r\n") == 1
    assert census.text_lines(b"abc\r") == 1
    assert census.text_lines(b"abc\rdef\r") == 1
    assert census.text_lines(b"abc\ndef\r") == 2


@pytest.mark.parametrize(
    "path,group",
    [
        ("perf/baselines/module-baseline-092-raw-probes/summary.json", "perf_probe_payloads"),
        ("perf/baselines/raw-probes/nested/summary.json", "perf_probe_payloads"),
        ("perf/baselines/not-raw-probes-backup/summary.json", "perf_meta"),
        ("perf/baselines/raw-probes", "perf_meta"),
        ("perf/baselines/probe.headers", "perf_probe_payloads"),
    ],
)
def test_directory_group_distinguishes_probe_payloads(path, group):
    assert census.directory_group(path) == group


def test_git_env_drops_location_overrides(monkeypatch):
    monkeypatch.setenv("GIT_DIR", "/tmp/not-this-repo")
    monkeypatch.setenv("GIT_WORK_TREE", "/tmp/not-this-repo")
    monkeypatch.setenv("GIT_OBJECT_DIRECTORY", "/tmp/not-this-repo/objects")
    monkeypatch.setenv("GIT_CONFIG_PARAMETERS", "'core.bare=true'")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    env = census.git_env()
    assert "GIT_DIR" not in env
    assert "GIT_WORK_TREE" not in env
    assert "GIT_OBJECT_DIRECTORY" not in env
    assert "GIT_CONFIG_PARAMETERS" not in env
    assert "GIT_CONFIG_COUNT" not in env
    assert env["GIT_NO_REPLACE_OBJECTS"] == "1"


def test_head_commit_ignores_inherited_git_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_DIR", str(tmp_path))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))
    monkeypatch.setenv("GIT_OBJECT_DIRECTORY", str(tmp_path / "objects"))
    commit = census.head_commit(census.repo_root())
    assert len(commit) == 40


def test_repo_root_preserves_trailing_space(monkeypatch):
    monkeypatch.setattr(census, "_git", lambda *_args: b"/checkout \n")
    assert census.repo_root() == Path("/checkout ")


def test_symlinks_preserve_git_path_bytes_and_detect_cycles(monkeypatch, tmp_path):
    target = b"file-\xff\n"
    monkeypatch.setattr(
        census, "_git", lambda *_args: b"100644 blob target\t" + target + b"\0"
    )
    by_path = {path: (mode, sha) for mode, sha, path in census._list_tree(tmp_path, "HEAD")}
    blobs = {"target": b"content\n"}
    for index in range(10):
        link = f"link-{index}"
        by_path[link] = ("120000", link)
        blobs[link] = target if index == 9 else f"link-{index + 1}".encode()

    assert census._file_bytes("link-0", by_path, blobs.__getitem__) == b"content\n"
    blobs["link-9"] = b"link-0"
    with pytest.raises(census.CensusError, match="symlink cycle at link-0"):
        census._file_bytes("link-0", by_path, blobs.__getitem__)


def test_git_timeout_reports_census_error(monkeypatch, tmp_path):
    def timeout(command, **kwargs):
        assert kwargs["timeout"] == census.GIT_TIMEOUT_SECONDS
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(census.subprocess, "run", timeout)
    with (tmp_path / "batch").open("w+b") as batch:
        with pytest.raises(census.CensusError, match="git cat-file --batch timed out"):
            census._index_blobs(tmp_path, ["blob"], batch)


def test_report_counts_a_directory_symlink_without_counting_children_twice():
    entries = [
        ("100644", "baseline", census.BASELINE_PATH),
        ("100644", "fuzz", census.FUZZ_MANIFEST),
        ("100644", "rust", "components/rust-converter/fuzz/fuzz_targets/entry.rs"),
        ("100644", "rust", "components/rust-converter/fuzz/fuzz_targets/helper.rs"),
        (census.TREE_MODE, "tree", "docs"),
        ("100644", "content", "docs/file.md"),
        ("120000", "link", "docs-link"),
    ]
    baseline = census.load_fixture()["baseline_092"]
    blobs = {
        "baseline": json.dumps({"module_benchmark": baseline}).encode(),
        "fuzz": b'[[bin]]\nname = "entry"\npath = "fuzz_targets/entry.rs"\n',
        "rust": b"// Rust\n",
        "content": b"text\n",
        "link": b"docs",
    }
    report = census._report("HEAD", entries, blobs.__getitem__)

    assert report["tracked_files"] == 6
    assert report["tracked_lines"] == 7
    assert report["fuzz_targets"] == 1
    other = next(row for row in report["groups"] if row["group"] == "other")
    assert other == {"group": "other", "files": 1, "lines": 0, "bytes": 0}


@pytest.mark.parametrize("data", [b"[broken", b"bin = 14", b"\xff"])
def test_invalid_fuzz_manifest_fails_recount(data):
    by_path = {census.FUZZ_MANIFEST: ("100644", "fuzz")}
    with pytest.raises(census.CensusError, match="fuzz/Cargo.toml"):
        census._count_fuzz_targets(by_path, lambda _sha: data)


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


def test_join_link_rejects_absolute_and_escaping_targets():
    assert census._join_link("docs/setup", "../intro.md") == "intro.md"
    with pytest.raises(census.CensusError, match="absolute symlink target"):
        census._join_link("docs/setup", "/etc/passwd")
    with pytest.raises(census.CensusError, match="symlink escapes the repo"):
        census._join_link("docs", "../../etc/passwd")


def test_report_rejects_a_tree_without_the_baseline():
    with pytest.raises(census.CensusError, match=census.BASELINE_PATH):
        census._report("HEAD", [], lambda _sha: b"")


def test_baseline_identity_rejects_a_missing_block():
    with pytest.raises(census.CensusError, match="benchmark identity"):
        census._baseline_identity(b"{}")
