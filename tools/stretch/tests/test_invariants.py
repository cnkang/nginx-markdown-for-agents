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


def test_seed_has_eight_rows_and_paths_resolve() -> None:
    seed = _seed()
    root = Path(__file__).resolve().parents[3]
    assert invariants.problems(seed, _present(seed)) == []
    for row in seed["rows"]:
        assert row["label"] == "unlabeled"
        assert (root / row["test_path"]).is_file()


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
