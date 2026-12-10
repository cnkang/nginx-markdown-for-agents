"""A closed registry class cannot keep an unclassified row or a gap."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bug_registry
import registry_lint


def _row(klass: str, disposition: str | None, row_id: str = "row") -> dict:
    return {
        "id": row_id,
        "class": klass,
        "disposition": disposition,
        "input": None,
        "observable": None,
    }


def _seed(status: dict, rows: list[dict], scope: str = "bounded") -> dict:
    return {"scope": scope, "class_status": status, "rows": rows}


@pytest.mark.parametrize(
    "disposition",
    ["property", "existing_test", "not_a_behavior", "counterexample"],
)
def test_allowed_disposition_on_a_closed_class_passes(disposition: str) -> None:
    seed = _seed({"behavior": "closed"}, [_row("behavior", disposition)])
    assert registry_lint.problems(seed) == []


def test_closed_class_with_unclassified_row_fails() -> None:
    seed = _seed(
        {"behavior": "closed"},
        [
            _row("behavior", "property", "covered"),
            _row("behavior", "unclassified", "open-row"),
        ],
    )
    reasons = registry_lint.problems(seed)
    assert any("open-row" in reason and "unclassified" in reason for reason in reasons)


def test_closed_class_with_gap_fails() -> None:
    seed = _seed({"behavior": "closed"}, [_row("behavior", "gap", "gapped")])
    reasons = registry_lint.problems(seed)
    assert any("gapped" in reason for reason in reasons)


def test_open_class_may_stay_unclassified() -> None:
    seed = _seed({"behavior": "open"}, [_row("behavior", "unclassified")])
    assert registry_lint.problems(seed) == []


def test_all_commits_scope_fails() -> None:
    seed = _seed({"behavior": "open"}, [_row("behavior", "unclassified")], scope="all-commits")
    assert any("bounded" in reason for reason in registry_lint.problems(seed))


def test_repo_seed_passes_with_no_closed_class() -> None:
    seed = json.loads(registry_lint._seed_path().read_text(encoding="utf-8"))
    assert registry_lint.problems(seed) == []
    assert registry_lint.closed_classes(seed) == []
    assert registry_lint.main(["--check"]) == 0


def test_row_class_missing_from_status_fails() -> None:
    seed = _seed({"behavior": "open"}, [_row("lifecycle", "unclassified", "extra")])
    reasons = registry_lint.problems(seed)
    assert any("extra" in reason and "class_status" in reason for reason in reasons)


def test_closed_classes_reports_a_closed_class() -> None:
    seed = _seed(
        {"behavior": "closed", "lifecycle": "open"},
        [_row("behavior", "property")],
    )
    assert registry_lint.closed_classes(seed) == ["behavior"]


def test_seed_that_drops_an_extracted_row_fails() -> None:
    seed = json.loads(registry_lint._seed_path().read_text(encoding="utf-8"))
    extracted = bug_registry._extract_repo(bug_registry._repo_root())
    assert registry_lint.corpus_problems(seed, extracted) == []
    shortened = dict(seed)
    shortened["rows"] = seed["rows"][:-1]
    reasons = registry_lint.corpus_problems(shortened, extracted)
    assert any("bounded extract" in reason for reason in reasons)


def test_malformed_seed_is_reported(tmp_path: Path, monkeypatch, capsys) -> None:
    seed = tmp_path / "registry_seed.json"
    seed.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(registry_lint, "_seed_path", lambda: seed)
    assert registry_lint.main(["--check"]) == 1
    assert "cannot read seed" in capsys.readouterr().err
