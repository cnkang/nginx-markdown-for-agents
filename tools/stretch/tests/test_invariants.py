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
        assert row["label"] == "counterexample-search"
        assert row["reason"].strip()
        assert row["pointer"]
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
            "label": "counterexample-search",
            "reason": "Invented.",
            "pointer": broken["rows"][0]["test_path"],
        }
    )
    reasons = invariants.problems(broken, _present(broken))
    assert reasons == ["row ids are not the eight LTS-R018 ids"]


def test_label_counts_have_no_unlabeled_rows() -> None:
    counts = invariants.label_counts(_seed())
    assert counts.get("unlabeled", 0) == 0
    assert counts == {"counterexample-search": 8}


def test_unlabeled_fails() -> None:
    seed = _seed()
    seed["rows"][0]["label"] = "unlabeled"
    reasons = invariants.problems(seed, _present(seed))
    assert any("unlabeled" in reason for reason in reasons)


def test_non_string_label_is_invalid() -> None:
    seed = _seed()
    seed["rows"][0]["label"] = ["counterexample-search"]
    reasons = invariants.problems(seed, _present(seed))
    assert any("label" in reason for reason in reasons)
    assert invariants.label_counts(seed)["counterexample-search"] == 7


def test_placeholder_pointer_fails() -> None:
    seed = _seed()
    seed["rows"][0]["pointer"] = "none"
    reasons = invariants.problems(seed, _present(seed))
    assert any("pointer" in reason for reason in reasons)


def test_present_rejects_paths_outside_the_repo(tmp_path: Path) -> None:
    inside = tmp_path / "evidence.c"
    inside.write_text("int x;\n", encoding="utf-8")
    assert invariants._contained_file(tmp_path, "evidence.c")
    assert not invariants._contained_file(tmp_path, "/etc/passwd")
    assert not invariants._contained_file(tmp_path, "../etc/passwd")
    assert not invariants._contained_file(tmp_path, "none")
    assert not invariants._contained_file(tmp_path, ["evidence.c"])
    root = Path(__file__).resolve().parents[3]
    seed = _seed()
    seed["rows"][0]["function_path"] = "/etc/passwd"
    seed["rows"][1]["pointer"] = "none"
    found = invariants._present(root, seed)
    assert "/etc/passwd" not in found
    assert "none" not in found
    assert seed["rows"][0]["test_path"] in found
    reasons = invariants.problems(seed, found)
    assert any("pointer" in reason for reason in reasons)


def test_proof_feasible_without_function_path_fails() -> None:
    seed = _seed()
    seed["rows"][0]["label"] = "proof-feasible"
    seed["rows"][0].pop("function_path", None)
    reasons = invariants.problems(seed, _present(seed))
    assert any("no function path" in reason for reason in reasons)


def test_changed_claim_fails() -> None:
    broken = copy.deepcopy(_seed())
    broken["rows"][0]["claim"] = "Altered."
    present = invariants._present(ROOT, broken)
    reasons = invariants.problems(broken, present)
    assert reasons == ["claim mismatch for lts-r018:1"]


def test_changed_test_path_fails() -> None:
    broken = copy.deepcopy(_seed())
    broken["rows"][0]["test_path"] = broken["rows"][1]["test_path"]
    present = invariants._present(ROOT, broken)
    reasons = invariants.problems(broken, present)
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


def test_repo_root_preserves_a_trailing_space(monkeypatch) -> None:
    class Result:
        returncode = 0
        stdout = "/checkout \n"
        stderr = ""

    monkeypatch.setattr(
        invariants.subprocess, "run", lambda *_args, **_kwargs: Result()
    )
    assert invariants._repo_root() == Path("/checkout ")


def test_label_value_is_not_pinned() -> None:
    seed = copy.deepcopy(_seed())
    for row in seed["rows"]:
        row["label"] = "proof-feasible"
        row["function_path"] = row["test_path"]
    found = invariants._present(ROOT, seed)
    assert invariants.problems(seed, found) == []


def test_unknown_label_is_rejected() -> None:
    seed = copy.deepcopy(_seed())
    seed["rows"][0]["label"] = "labeled-later"
    found = invariants._present(ROOT, seed)
    assert any("label" in r for r in invariants.problems(seed, found))


def test_absolute_path_is_rejected_even_inside_repo() -> None:
    seed = _seed()
    inside = str((ROOT / seed["rows"][0]["test_path"]).resolve())
    assert invariants._present(ROOT, {"rows": [{"test_path": inside}]}) == set()
