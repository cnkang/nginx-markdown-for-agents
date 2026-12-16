"""A closed registry class cannot keep an unclassified row or a gap."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bug_registry
import registry_lint


def _row(klass: str, disposition: str, row_id: str = "row") -> dict:
    return {
        "id": row_id,
        "source": "CHANGELOG.md",
        "source_commit": "a" * 40,
        "source_sha256": "b" * 64,
        "class": klass,
        "disposition": disposition,
        "input": None,
        "observable": None,
        "test_path": None,
    }


def _seed(status: dict, rows: list[dict], **overrides: object) -> dict:
    return {
        "scope": "bounded",
        "class_status": status,
        "p1": "INCONCLUSIVE",
        "rows": rows,
        **overrides,
    }


@pytest.mark.parametrize(
    "disposition", ["property", "existing_test", "not_a_behavior", "counterexample"],
)
def test_renaming_status_and_disposition_cannot_fake_closure(
    tmp_path: Path, disposition: str
) -> None:
    seed = _seed({"behavior": "closed"}, [_row("behavior", disposition)])
    assert "requires" in registry_lint.problems(seed, tmp_path)[0]


def test_closed_class_with_unclassified_row_fails(tmp_path: Path) -> None:
    seed = _seed(
        {"behavior": "closed"},
        [
            _row("behavior", "property", "covered"),
            _row("behavior", "unclassified", "open-row"),
        ],
    )
    reasons = registry_lint.problems(seed, tmp_path)
    assert any("open-row" in reason and "unclassified" in reason for reason in reasons)


def test_closed_class_with_gap_fails(tmp_path: Path) -> None:
    seed = _seed({"behavior": "closed"}, [_row("behavior", "gap", "gapped")])
    reasons = registry_lint.problems(seed, tmp_path)
    assert any("gapped" in reason for reason in reasons)


def test_open_class_may_stay_unclassified(tmp_path: Path) -> None:
    seed = _seed({"behavior": "open"}, [_row("behavior", "unclassified")])
    assert registry_lint.problems(seed, tmp_path) == []
    seed["p1"] = "COMPLETE"
    assert registry_lint.problems(seed, tmp_path) == ["p1 COMPLETE requires exactly one closed class"]


def test_all_commits_scope_fails(tmp_path: Path) -> None:
    seed = _seed({"behavior": "open"}, [_row("behavior", "unclassified")], scope="all-commits")
    assert any("bounded" in reason for reason in registry_lint.problems(seed, tmp_path))


def test_repo_seed_reports_its_recorded_status(capsys) -> None:
    seed = bug_registry._load_seed()
    assert registry_lint.problems(seed, bug_registry._repo_root()) == []
    assert registry_lint.main(["--check"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "registry_integrity PASS" in lines
    assert f"stretch_completion {seed['p1']}" in lines
    closed = sorted(name for name, state in seed["class_status"].items() if state == "closed")
    assert f"closed {len(closed)}" in lines
    assert [line for line in lines if line.startswith("class ")] == [
        f"class {name} closed" for name in closed
    ]


def test_row_class_missing_from_status_fails(tmp_path: Path) -> None:
    seed = _seed({"behavior": "open"}, [_row("lifecycle", "unclassified", "extra")])
    reasons = registry_lint.problems(seed, tmp_path)
    assert any("extra" in reason and "class_status" in reason for reason in reasons)


@pytest.mark.parametrize("state", ["pending", [], {}])
def test_invalid_class_status_fails(tmp_path: Path, state: object) -> None:
    seed = _seed({"behavior": state}, [_row("behavior", "unclassified")])
    assert registry_lint.problems(seed, tmp_path) == ["class behavior status must be open or closed"]


@pytest.mark.parametrize("disposition", ["supported", [], {}])
def test_unknown_disposition_fails_in_an_open_class(
    tmp_path: Path, disposition: object
) -> None:
    seed = _seed({"behavior": "open"}, [_row("behavior", disposition)])
    assert registry_lint.problems(seed, tmp_path) == ["row has unknown disposition"]


@pytest.mark.parametrize("mutation", ["missing row", "unexpected row", "duplicate row", "source identity differs"])
def test_cli_rejects_corpus_identity_changes(monkeypatch, capsys, mutation: str) -> None:
    seed = copy.deepcopy(bug_registry._load_seed())
    rows = seed["rows"]
    if mutation == "missing row":
        rows.pop()
    elif mutation == "unexpected row":
        extra = {**rows[0], "id": "extra", "disposition": "unclassified"}
        extra.pop("evidence", None)
        rows.append(extra)
        seed["class_status"][extra["class"]] = "open"
        seed["p1"] = "PARTIAL"
    elif mutation == "duplicate row":
        rows.append(rows[0])
    else:
        rows[0]["source_sha256"] = "f" * 64
    monkeypatch.setattr(bug_registry, "_load_seed", lambda: seed)
    assert registry_lint.main(["--check"]) == 1
    assert mutation in capsys.readouterr().err


def _test_evidence_row(tmp_path: Path, disposition: str = "existing_test") -> dict:
    (tmp_path / "test_behavior.py").write_text(
        "def test_behavior():\n    assert True\n", encoding="utf-8",
    )
    return {
        **_row("behavior", disposition),
        "input": "The generated input.",
        "observable": "The verified result.",
        "test_path": "test_behavior.py",
        "evidence": {
            "kind": disposition,
            "rationale": "The assertion verifies the described result for the row input.",
            "test_selector": "test_behavior",
        },
    }


def test_complete_with_one_valid_class_and_open_remainder(tmp_path: Path) -> None:
    row = _test_evidence_row(tmp_path)
    other = _row("lifecycle", "unclassified", "other")
    seed = _seed({"behavior": "closed", "lifecycle": "open"}, [row, other], p1="COMPLETE")
    assert registry_lint.problems(seed, tmp_path) == []
    assert registry_lint.closed_classes(seed) == ["behavior"]
    other.update({**row, "id": "other", "class": "lifecycle"})
    seed["class_status"]["lifecycle"] = "closed"
    assert registry_lint.problems(seed, tmp_path) == ["p1 COMPLETE requires exactly one closed class"]


@pytest.mark.parametrize("path", ["../escape.py", "/outside.py"])
def test_invalid_test_evidence_path(tmp_path: Path, path: str) -> None:
    row = _test_evidence_row(tmp_path)
    row["test_path"] = path
    seed = _seed({"behavior": "closed"}, [row])
    assert "valid local test path" in registry_lint.problems(seed, tmp_path)[0]


def test_valid_path_requires_a_real_test_selector(tmp_path: Path) -> None:
    row = _test_evidence_row(tmp_path)
    row["evidence"]["test_selector"] = "test_absent"
    seed = _seed({"behavior": "closed"}, [row])
    assert "existing test selector" in registry_lint.problems(seed, tmp_path)[0]


def test_symlinked_test_evidence_cannot_leave_the_repo(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    row = _test_evidence_row(tmp_path)
    (root / row["test_path"]).symlink_to(tmp_path / row["test_path"])
    seed = _seed({"behavior": "closed"}, [row])
    assert "valid local test path" in registry_lint.problems(seed, root)[0]


def test_rust_function_requires_test_attribute(tmp_path: Path) -> None:
    path = tmp_path / "tests.rs"
    path.write_text("fn test_behavior() {}\n", encoding="utf-8")
    assert not registry_lint._has_test(tmp_path, path.name, "test_behavior", "existing_test")

    path.write_text('#[test]\n#[ignore = "fixture"]\nfn test_behavior() {}\n', encoding="utf-8")
    assert registry_lint._has_test(tmp_path, path.name, "test_behavior", "existing_test")


def test_existing_test_cannot_be_relabelled_property(tmp_path: Path) -> None:
    row = _test_evidence_row(tmp_path, "property")
    seed = _seed({"behavior": "closed"}, [row])
    assert "existing test selector" in registry_lint.problems(seed, tmp_path)[0]
    (tmp_path / row["test_path"]).write_text(
        "from hypothesis import given\nfrom hypothesis.strategies import integers\n"
        "@given(integers())\ndef test_behavior(value):\n    assert value == value\n",
        encoding="utf-8",
    )
    assert registry_lint.problems(seed, tmp_path) == []


def test_nested_python_helper_is_not_a_test() -> None:
    source = "def helper():\n    def test_behavior():\n        pass\n"
    assert not registry_lint._has_python_test(source, "test_behavior", "existing_test")


@pytest.mark.parametrize("prelude", [
    "from elsewhere import given",
    "from hypothesis import given\ngiven = helper",
    "from hypothesis import given\nif enabled:\n    from elsewhere import given",
])
def test_unrelated_or_shadowed_given_is_not_property_evidence(prelude: str) -> None:
    source = f"{prelude}\n@given(integers())\ndef test_behavior(value):\n    pass\n"
    assert not registry_lint._has_python_test(source, "test_behavior", "property")


@pytest.mark.parametrize("rebind", [
    "def test_behavior(): pass",
    "test_behavior = ordinary_test",
    "from elsewhere import test_behavior",
])
def test_property_selector_rejects_replaced_definition(rebind: str) -> None:
    source = (
        "from hypothesis import given\n"
        "@given(integers())\ndef test_behavior(value): pass\n"
        f"{rebind}\n"
    )
    assert not registry_lint._has_python_test(source, "test_behavior", "property")


@pytest.mark.parametrize(("suffix", "inert", "live"), [
    (".c", "/*\nvoid test_behavior(void) {}\n*/\n", "void test_behavior(void) {}\n"),
    (".sh", "cat <<'FIXTURE'\ntest_behavior() { :; }\nFIXTURE\n", "test_behavior() { :; }\n"),
    (".sh", "text='\ntest_behavior() { :; }\n'\n", "test_behavior() { :; }\n"),
    (".sh", "cat <<-FIXTURE\n\ttest_behavior() { :; }\n\tFIXTURE\n", "test_behavior() { :; }\n"),
])
def test_existing_test_selector_requires_live_source(suffix: str, inert: str, live: str) -> None:
    assert not registry_lint._has_source_test(suffix, inert, "test_behavior", "existing_test")
    assert registry_lint._has_source_test(suffix, inert + live, "test_behavior", "existing_test")


def test_shell_selector_rejects_incomplete_heredoc() -> None:
    source = "test_behavior() { :; }\ncat <<FIXTURE"
    assert not registry_lint._has_source_test(".sh", source, "test_behavior", "existing_test")


@pytest.mark.parametrize("template", [
    "/* proptest! {{\n{signature}\n}} */",
    "proptest! {{\n}}\n{signature}",
    "proptest! {{\n{{\n{signature}\n}}\n}}",
    "proptest! {{\n{signature}",
])
def test_rust_property_requires_live_signature_in_macro(template: str) -> None:
    source = template.format(signature="#[test]\nfn prop_behavior(value in any::<bool>()) {}")
    assert not registry_lint._has_source_test(".rs", source, "prop_behavior", "property")


def test_actual_rust_property_selector_is_recognized() -> None:
    assert registry_lint._has_test(
        bug_registry._repo_root(), "components/rust-converter/tests/ffi_test.rs",
        "prop_header_plan_content_type_and_release", "property",
    )


def test_counterexample_requires_bound_observation(tmp_path: Path) -> None:
    row = {
        **_row("behavior", "counterexample"),
        "input": "The input.",
        "observable": "The expected result.",
        "evidence": {
            "kind": "counterexample",
            "rationale": "The recorded result differs from the expected result.",
            "artifact_path": "counterexample.json",
        },
    }
    seed = _seed({"behavior": "closed"}, [row])
    artifact = tmp_path / "counterexample.json"
    payload = {
        "row_id": "another-row", "source_sha256": row["source_sha256"],
        "input": "The input.", "observation": "The observed result.",
    }
    artifact.write_text(json.dumps(payload), encoding="utf-8")
    assert "bound to the source row" in registry_lint.problems(seed, tmp_path)[0]
    payload["row_id"] = row["id"]
    artifact.write_text(json.dumps(payload), encoding="utf-8")
    assert registry_lint.problems(seed, tmp_path) == []
    row["evidence"]["artifact_path"] = "../counterexample.json"
    assert "valid local counterexample artifact" in registry_lint.problems(seed, tmp_path)[0]


def test_behavior_row_cannot_be_closed_as_non_behavior(tmp_path: Path) -> None:
    row = _row("behavior", "not_a_behavior")
    row["evidence"] = {"kind": "not_a_behavior", "rationale": "Claim about the source."}
    seed = _seed({"behavior": "closed"}, [row])
    assert "requires a non-behavioral source classification" in registry_lint.problems(seed, tmp_path)[0]


def test_malformed_seed_is_reported(tmp_path: Path, monkeypatch, capsys) -> None:
    seed = tmp_path / "registry_seed.json"
    seed.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(bug_registry, "SEED_NAME", str(seed))
    assert registry_lint.main(["--check"]) == 1
    assert "cannot read seed" in capsys.readouterr().err


def test_recursion_errors_at_parsing_boundaries(tmp_path: Path, monkeypatch, capsys) -> None:
    seed = tmp_path / "registry_seed.json"
    seed.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(bug_registry, "SEED_NAME", str(seed))

    def exceeds_nesting(*args, **kwargs):
        raise RecursionError("parser nesting limit")

    monkeypatch.setattr(registry_lint.json, "loads", exceeds_nesting)
    assert registry_lint.main(["--check"]) == 1
    assert "cannot read seed" in capsys.readouterr().err
    assert not registry_lint._has_counterexample(tmp_path, {}, seed.name)
    path = tmp_path / "test_behavior.py"
    path.write_text("def test_behavior(): pass\n", encoding="utf-8")
    monkeypatch.setattr(registry_lint.ast, "parse", exceeds_nesting)
    assert not registry_lint._has_test(tmp_path, path.name, "test_behavior", "existing_test")


def test_seed_must_be_an_object(tmp_path: Path) -> None:
    assert registry_lint.problems([], tmp_path) == ["seed is not an object"]


def test_selector_rejects_non_ascii_identifiers(tmp_path: Path) -> None:
    row = _test_evidence_row(tmp_path)
    (tmp_path / "test_behavior.py").write_text(
        "def test_café():\n    assert True\n", encoding="utf-8",
    )
    row["evidence"]["test_selector"] = "test_café"
    seed = _seed({"behavior": "closed"}, [row])
    assert any("test selector" in reason for reason in registry_lint.problems(seed, tmp_path))


def test_non_object_seed_is_rejected_before_row_access(tmp_path: Path) -> None:
    assert registry_lint.problems([], tmp_path) == ["seed is not an object"]
    assert bug_registry.corpus_problems([], [], tmp_path) == ["seed is not an object"]
