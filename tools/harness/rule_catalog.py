"""Cross-check the rule index, domain map and domain documents."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

# The index path is always <checkout>/docs/harness/rules/rule-index.md.
_INDEX_SUFFIX = ("docs", "harness", "rules", "rule-index.md")

# (?a:\d) keeps the ASCII digit class. Bare \d also matches Unicode digits.
RULE_ID = r"(?:[1-9](?a:\d)*[a-z]?|FUZZ-(?a:\d){3})"
RULE_HEADING = re.compile(
    rf"^(?:#{{2,3}} (?:Rule )?|\*\*Rule )({RULE_ID})(?:[.: ]|\*\*:)", re.MULTILINE
)
DOMAIN_LINK = re.compile(r"\[[^\]]+\]\(([a-z0-9-]+)\.md\)")


def _expand(value: str) -> list[str]:
    """Expand the bounded three-digit fuzz range used in both tables."""
    if re.fullmatch(RULE_ID, value):
        return [value]
    match = re.fullmatch(r"FUZZ-((?a:\d){3})\.\.((?a:\d){3})", value)
    if match and match[1] <= match[2]:
        return [f"FUZZ-{n:03d}" for n in range(int(match[1]), int(match[2]) + 1)]
    raise ValueError(f"invalid rule ID or range {value!r}")


def _register(owners: dict[str, str], rule: str, domain: str, source: str) -> None:
    """Reject repeated declarations even when they name the same owner."""
    if rule in owners:
        raise ValueError(f"{source}: duplicate rule {rule} in {owners[rule]} and {domain}")
    owners[rule] = domain


def _row(line: str, source: str, domain_map: bool) -> tuple[list[str], str]:
    """Extract the rule IDs and the owning document from a table row."""
    cells = [cell.strip() for cell in line.strip("|").split("|")]
    if len(cells) < (4 if domain_map else 3) or not all(cells):
        raise ValueError(f"{source}: incomplete row {line[:60]}")
    if not domain_map:
        return _expand(cells[0]), cells[1]
    link = DOMAIN_LINK.fullmatch(cells[2])
    if not link:
        raise ValueError(f"{source}: invalid domain link {cells[2]}")
    rules = [rule for value in cells[0].split(",") for rule in _expand(value.strip())]
    return rules, link[1]


def _checkout_root(index: Path) -> Path:
    """Return the checkout that owns this rule-index path."""
    if tuple(index.parts[-len(_INDEX_SUFFIX):]) != _INDEX_SUFFIX:
        raise ValueError(f"{index.name}: rule index is outside docs/harness/rules")
    return index.parents[len(_INDEX_SUFFIX) - 1]


def contained_path(path: Path, root: Path) -> Path:
    """Resolve *path* and require the result to stay inside *root*.

    Backslashes stay literal. On POSIX they are filename characters, so a
    directory named ``\\..\\`` is not a traversal component.
    """
    resolved_root = root.resolve()
    resolved = path.resolve()
    try:
        resolved.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError(f"{path.name}: resolves outside the checkout") from exc
    return resolved


def read_contained_text(path: Path, root: Path) -> str:
    """Read a catalog file after its resolved path is inside the checkout."""
    return contained_path(path, root).read_text(encoding="utf-8")


def _table(
    path: Path, root: Path, *, domain_map: bool, text: str | None = None
) -> dict[str, str]:
    """Read one maintained table without treating link targets as paths."""
    owners: dict[str, str] = {}
    if text is None:
        text = read_contained_text(path, root)
    else:
        contained_path(path, root)
    for line in text.splitlines():
        if not line.startswith("|") or line.startswith(("| Rule ", "|-")):
            continue
        values, domain = _row(line, path.name, domain_map)
        for rule in values:
            _register(owners, rule, domain, path.name)
    if not owners:
        raise ValueError(f"{path.name}: missing rule table")
    return owners


def _domain_rules(path: Path, root: Path) -> list[str]:
    """Check each document against its own declared domain and numbered headings."""
    text = read_contained_text(path, root)
    header, separator, body = text.partition("\n---\n")
    if not separator or not header.startswith("---\n"):
        raise ValueError(f"{path.name}: missing YAML frontmatter")
    data = yaml.safe_load(header)
    if not isinstance(data, dict) or data.get("domain") != path.stem:
        raise ValueError(f"{path.name}: domain must match filename")
    rules = data.get("rules")
    if not isinstance(rules, list) or not rules:
        raise ValueError(f"{path.name}: expected a nonempty rules list")
    declared = sorted(str(rule) for rule in rules)
    headings = sorted(RULE_HEADING.findall(body))
    if declared != headings:
        raise ValueError(f"{path.name}: frontmatter {declared} differs from headings {headings}")
    return declared


def validate_rule_catalog(index: Path, index_text: str | None = None) -> int:
    """Return the number of uniquely owned rules or raise on the first mismatch.

    *index_text* is the already validated index snapshot. When it is omitted
    the index is read after the same containment check.
    """
    root = _checkout_root(index)
    directory = contained_path(index.parent, root)
    domain_map = directory / "README.md"
    owners: dict[str, str] = {}
    for path in sorted(directory.glob("*.md")):
        if path.is_symlink():
            raise ValueError(f"{path.name}: expected a local rule document")
        if path.name in {index.name, domain_map.name, "checklist.md"}:
            continue
        for rule in _domain_rules(path, root):
            _register(owners, rule, path.stem, path.name)
    index_path = directory / index.name
    if index_text is None:
        index_text = read_contained_text(index_path, root)
    for path, text, is_map in (
        (index_path, index_text, False),
        (domain_map, None, True),
    ):
        table = _table(path, root, domain_map=is_map, text=text)
        for rule in sorted(owners.keys() | table.keys()):
            if owners.get(rule) != table.get(rule):
                raise ValueError(
                    f"rule {rule}: {path.name} lists {table.get(rule, 'no owner')}, "
                    f"domain files list {owners.get(rule, 'no owner')}"
                )
    return len(owners)
