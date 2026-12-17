"""Exercise rule ownership checks independently of detector coverage."""

from pathlib import Path
from shutil import copytree

import pytest

from tools.harness import check_harness_sync as sync
from tools.harness.rule_catalog import _expand, validate_rule_catalog


@pytest.fixture
def rules(tmp_path, monkeypatch):
    """Mutate a disposable copy of the real catalog, including unmapped rules."""
    relative = Path(sync.RULE_INDEX).parent
    directory = copytree(sync.REPO_ROOT / relative, tmp_path / relative)
    monkeypatch.setattr(sync, "REPO_ROOT", tmp_path)
    assert sync._check_rule_catalog().status == sync.PASS
    return directory


@pytest.mark.parametrize("rule", ["8b", "25", "37", "66", "72", "73", "FUZZ-001..007"])
def test_missing_index_row_fails(rules, rule):
    """The absence of a detector must never hide an omitted rule."""
    index = rules / Path(sync.RULE_INDEX).name
    lines = index.read_text(encoding="utf-8").splitlines()
    kept = [line for line in lines if not line.startswith(f"| {rule} |")]
    assert len(kept) == len(lines) - 1
    index.write_text("\n".join(kept), encoding="utf-8")
    result = sync._check_rule_catalog()
    assert result.status == sync.FAIL
    assert rule.split("..")[0] in result.detail


@pytest.mark.parametrize(
    ("file", "original", "replacement", "diagnostic"),
    [
        ("rule-index.md", "| 25 | testing-coverage", "| 25 | memory-budget", "rule 25"),
        ("rule-index.md", "| 25 |", "| 24 |", "duplicate rule 24"),
        ("rule-index.md", "FUZZ-001..007", "FUZZ-007..001", "invalid rule ID"),
        ("README.md", "8b, 8c", "8b, 8b", "duplicate rule 8b"),
        ("README.md", "8b, 8c", "8b", "rule 8c"),
        ("README.md", "(memory-budget.md)", "(c-safety.md)", "rule 3"),
        ("README.md", "(memory-budget.md)", "(../outside.md)", "invalid domain link"),
        ("README.md", "FUZZ-001..007", "FUZZ-001..006", "FUZZ-007"),
        ("memory-budget.md", "domain: memory-budget", "domain: other", "domain must match"),
        ("memory-budget.md", "rules: [3, 43]", "rules: [3, 3, 43]", "headings"),
        ("memory-budget.md", "rules: [3, 43]", "rules: []", "nonempty"),
        ("memory-budget.md", "rules: [3, 43]", "rules: [", "while parsing"),
        ("memory-budget.md", "### Rule 43", "### Rule 44", "headings"),
    ],
)
def test_catalog_drift_fails(rules, file, original, replacement, diagnostic):
    """Exercise malformed inputs and inconsistent rule owners on every surface."""
    path = rules / file
    text = path.read_text(encoding="utf-8")
    assert original in text
    path.write_text(text.replace(original, replacement, 1), encoding="utf-8")
    result = sync._check_rule_catalog()
    assert result.status == sync.FAIL
    assert diagnostic in result.detail


def test_rule_ids_reject_unicode_digits():
    """Keep rule IDs on ASCII digits when the pattern uses \\d."""
    assert _expand("8b") == ["8b"]
    assert _expand("FUZZ-001..003") == ["FUZZ-001", "FUZZ-002", "FUZZ-003"]
    for value in ("2\u0665", "FUZZ-\uff10\uff10\uff11..\uff10\uff10\uff13"):
        with pytest.raises(ValueError, match="invalid rule ID"):
            _expand(value)


def test_escaped_rules_directory_fails_catalog_and_detectors(tmp_path, monkeypatch):
    """An ancestor symlink must not let an external catalog pass either check."""
    relative = Path(sync.RULE_INDEX).parent
    external = tmp_path / "external"
    checkout = tmp_path / "checkout"
    copytree(sync.REPO_ROOT / relative, external / relative.name)
    (checkout / relative.parent).mkdir(parents=True)
    (checkout / relative).symlink_to(external / relative.name, target_is_directory=True)
    monkeypatch.setattr(sync, "REPO_ROOT", checkout)

    catalog = sync._check_rule_catalog()
    assert catalog.status == sync.FAIL
    assert "outside" in catalog.detail
    assert sync._read_rule_index() == ""
    manifest = {"rule_checks": [{"rule": "1"}]}
    for check in (sync._check_rule_checks, sync._check_agents_rule_coverage):
        result = check(manifest)
        assert result.status == sync.FAIL
        assert sync.RULE_INDEX in result.detail


def test_literal_backslash_directory_stays_inside_the_checkout(tmp_path):
    """A POSIX directory named with backslashes is not a traversal component."""
    relative = Path(sync.RULE_INDEX).parent
    root = tmp_path / "\\..\\" / "repo"
    copytree(sync.REPO_ROOT / relative, root / relative)
    assert validate_rule_catalog(root / sync.RULE_INDEX) > 0


def test_unlisted_domain_fails(rules):
    """Discover new files even when both lookup tables omit them."""
    (rules / "extra.md").write_text(
        "---\ndomain: extra\nrules: [999]\n---\n### 999. Example\n", encoding="utf-8"
    )
    result = sync._check_rule_catalog()
    assert result.status == sync.FAIL
    assert "rule 999" in result.detail
