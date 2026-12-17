"""Cross-check the rule index, domain map and domain documents."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

# The release gate also imports this file by absolute path outside the checkout.
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.lib.path_validation import validate_read_path  # noqa: E402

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


def _table(path: Path, *, domain_map: bool) -> dict[str, str]:
    """Read the single maintained table without treating link targets as paths."""
    owners: dict[str, str] = {}
    path = validate_read_path(path, purpose="rule table")
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|") or line.startswith(("| Rule ", "|-")):
            continue
        values, domain = _row(line, path.name, domain_map)
        for rule in values:
            _register(owners, rule, domain, path.name)
    if not owners:
        raise ValueError(f"{path.name}: missing rule table")
    return owners


def _domain_rules(path: Path) -> list[str]:
    """Check each document against its own declared domain and numbered headings."""
    path = validate_read_path(path, purpose="domain rules")
    text = path.read_text(encoding="utf-8")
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


def validate_rule_catalog(index: Path) -> int:
    """Return the number of uniquely owned rules or raise on the first mismatch."""
    directory = index.parent
    domain_map = directory / "README.md"
    owners: dict[str, str] = {}
    for path in sorted(directory.glob("*.md")):
        if path.is_symlink():
            raise ValueError(f"{path.name}: expected a local rule document")
        if path.name in {index.name, domain_map.name, "checklist.md"}:
            continue
        for rule in _domain_rules(path):
            _register(owners, rule, path.stem, path.name)
    for path in (index, domain_map):
        table = _table(path, domain_map=path == domain_map)
        for rule in sorted(owners.keys() | table.keys()):
            if owners.get(rule) != table.get(rule):
                raise ValueError(
                    f"rule {rule}: {path.name} lists {table.get(rule, 'no owner')}, "
                    f"domain files list {owners.get(rule, 'no owner')}"
                )
    return len(owners)
