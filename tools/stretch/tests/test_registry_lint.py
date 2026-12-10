"""A closed registry class cannot keep an unclassified row or a gap."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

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
