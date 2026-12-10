"""The invariant inventory is the eight LTS-R018 rows and their test paths."""

from __future__ import annotations

import copy
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import invariants


def _seed() -> dict:
    return invariants._load_seed()


def _present(seed: dict) -> set[str]:
    return {row["test_path"] for row in seed["rows"]}


ROOT = Path(__file__).resolve().parents[3]


def test_seed_has_eight_rows_and_paths_resolve() -> None:
    seed = _seed()
    found = invariants._present(ROOT, seed)
    assert found == {path for _, path in invariants.EXPECTED_ROWS.values()}
    assert invariants.problems(seed, found) == []
    for row in seed["rows"]:
        assert (ROOT / row["test_path"]).is_file()


def test_missing_test_path_fails() -> None:
    seed = _seed()
    present = _present(seed)
    present.remove(seed["rows"][0]["test_path"])
    reasons = invariants.problems(seed, present)
    assert any("missing test path" in reason for reason in reasons)


def test_extra_row_id_fails() -> None:
    seed = _seed()
    broken = copy.deepcopy(seed)
    broken["rows"].append(
        {
            "id": "lts-r018:9",
            "claim": "Invented.",
            "test_path": broken["rows"][0]["test_path"],
            "label": "unlabeled",
        }
    )
    reasons = invariants.problems(broken, _present(broken))
    assert reasons == ["row ids are not the eight LTS-R018 ids"]


def test_changed_claim_fails() -> None:
    broken = copy.deepcopy(_seed())
    broken["rows"][0]["claim"] = "Altered."
    reasons = invariants.problems(broken, _present(broken))
    assert reasons == ["claim mismatch for lts-r018:1"]


def test_changed_test_path_fails() -> None:
    broken = copy.deepcopy(_seed())
    broken["rows"][0]["test_path"] = broken["rows"][1]["test_path"]
    reasons = invariants.problems(broken, _present(broken))
    assert reasons == ["test path mismatch for lts-r018:1"]


def test_outside_paths_are_not_present(tmp_path: Path) -> None:
    outside = tmp_path / "outside.c"
    outside.write_text("x", encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    seed = {
        "rows": [
            {"test_path": str(outside)},
            {"test_path": "../outside.c"},
        ]
    }
    assert invariants._present(repo, seed) == set()


def test_repo_root_ignores_git_overrides(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GIT_DIR", str(tmp_path))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))
    assert invariants._repo_root().resolve() == ROOT.resolve()


def test_label_value_is_not_pinned() -> None:
    seed = copy.deepcopy(_seed())
    for row in seed["rows"]:
        row["label"] = "labeled-later"
    found = invariants._present(ROOT, seed)
    assert invariants.problems(seed, found) == []


def test_absolute_path_is_rejected_even_inside_repo() -> None:
    seed = _seed()
    inside = str((ROOT / seed["rows"][0]["test_path"]).resolve())
    assert invariants._present(ROOT, {"rows": [{"test_path": inside}]}) == set()
