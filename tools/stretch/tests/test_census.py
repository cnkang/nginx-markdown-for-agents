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
