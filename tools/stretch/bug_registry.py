#!/usr/bin/env python3
"""Extract a bounded bug registry from two changelog sections and LTS-R018.

Each row has an id, a source, a class, an optional input, an optional
observable, and a disposition. The seed dispositions are unclassified.
This extractor does not invent an input the bullet does not state.
Scope stays the two changelog sections plus the eight lifecycle rows.
"""

from __future__ import annotations

import argparse
import json
import posixpath
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path


VERSIONS = ("1.0.0-rc.1", "0.9.4")
CHANGELOG = "CHANGELOG.md"
MAPPING = "docs/architecture/pre-lts-lifecycle-ffi-invariant-mapping.md"
SEED_NAME = "registry_seed.json"
SCOPE = "bounded"
_NOT_BEHAVIOR = (
    "docs",
    "documentation",
    "changelog",
    "release",
    "packaging",
    "package",
    "harness",
    "workflow",
    "schema",
    "checksum",
    "sha-256",
    "validator",
    "benchmark",
    "nginx.org",
    "ubuntu",
    "semver",
    "fixture",
    "debian",
    "rpm",
)
_ROW_KEYS = ("id", "source", "class", "input", "observable", "disposition", "test_path")
_LTS_LINE = re.compile(r"^\| (\d+)\. ")
_LINK = re.compile(r"\]\(([^)]+)\)")


class RegistryError(Exception):
    """The bounded registry could not be extracted."""


def extract(changelog: str, mapping: str, mapping_dir: str) -> list[dict]:
    """Return registry rows for the bounded corpus. Input stays null."""
    rows = []
    for version in VERSIONS:
        rows.extend(_changelog_rows(changelog, version))
    rows.extend(_lts_rows(mapping, mapping_dir))
    return rows


def identity(rows: list[dict]) -> list[dict]:
    """Fields a later disposition edit must not change."""
    kept = []
    for row in rows:
        kept.append({key: row.get(key) for key in _ROW_KEYS if key != "disposition"})
    return kept


def histogram(rows: list[dict]) -> dict[str, int]:
    """Count rows by class."""
    counts = Counter(row["class"] for row in rows)
    return dict(sorted(counts.items()))


def main(argv: list[str] | None = None) -> int:
    """Print the registry. --check compares extracted ids with the seed."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail if a second extract changes ids or the seed disagrees",
    )
    args = parser.parse_args(argv)
    try:
        root = _repo_root()
        rows = _extract_repo(root)
        again = _extract_repo(root)
    except RegistryError as exc:
        print(f"bug_registry: {exc}", file=sys.stderr)
        return 1
    if identity(rows) != identity(again):
        print("bug_registry: a second extract changed row ids", file=sys.stderr)
        return 1
    if args.check and identity(rows) != identity(_load_seed()["rows"]):
        print("bug_registry: seed ids differ from the extract", file=sys.stderr)
        return 1
    if args.check and not _lts_paths_exist(root, rows):
        print("bug_registry: an LTS-R018 test path is missing", file=sys.stderr)
        return 1
    _print_report(rows)
    return 0


def _extract_repo(root: Path) -> list[dict]:
    changelog = (root / CHANGELOG).read_text(encoding="utf-8")
    mapping_path = root / MAPPING
    mapping = mapping_path.read_text(encoding="utf-8")
    mapping_dir = mapping_path.parent.relative_to(root).as_posix()
    return extract(changelog, mapping, mapping_dir)


def _changelog_rows(changelog: str, version: str) -> list[dict]:
    body = _section(changelog, version)
    rows = []
    for index, text in enumerate(_bullets(body), start=1):
        rows.append(_row(
            row_id=f"changelog:{version}:{index:03d}",
            source=CHANGELOG,
            klass=_classify(text),
        ))
    return rows


def _section(changelog: str, version: str) -> str:
    marker = f"## [{version}]"
    start = changelog.find(marker)
    if start < 0:
        raise RegistryError(f"missing changelog section {version}")
    rest = changelog[start + len(marker):]
    nxt = rest.find("\n## [")
    return rest if nxt < 0 else rest[:nxt]


def _bullets(body: str) -> list[str]:
    items: list[str] = []
    current: list[str] = []
    for line in body.splitlines():
        if line.startswith("- "):
            _flush(items, current)
            current = [line[2:].strip()]
            continue
        if current and line.startswith((" ", "\t")) and line.strip():
            current.append(line.strip())
            continue
        if current and line.strip() == "":
            _flush(items, current)
            current = []
    _flush(items, current)
    return items


def _flush(items: list[str], current: list[str]) -> None:
    if current:
        items.append(" ".join(current))


def _classify(text: str) -> str:
    lowered = text.lower()
    for token in _NOT_BEHAVIOR:
        if token in lowered:
            return "not_a_behavior"
    return "behavior"


def _lts_rows(mapping: str, mapping_dir: str) -> list[dict]:
    rows = []
    for line in mapping.splitlines():
        match = _LTS_LINE.match(line)
        if match is None:
            continue
        number = int(match.group(1))
        rows.append(_row(
            row_id=f"lts-r018:{number}",
            source=MAPPING,
            klass="lifecycle",
            test_path=_first_test_path(line, mapping_dir),
        ))
    if len(rows) != 8:
        raise RegistryError(f"expected 8 LTS-R018 rows, found {len(rows)}")
    return rows


def _first_test_path(line: str, mapping_dir: str) -> str | None:
    for link in _LINK.findall(line):
        if "://" in link:
            continue
        path = posixpath.normpath(posixpath.join(mapping_dir, link))
        if "/tests/" in f"/{path}/" or path.endswith(("_test.c", "_test.rs")):
            return path
    return None


def _row(row_id: str, source: str, klass: str, test_path: str | None = None) -> dict:
    return {
        "id": row_id,
        "source": source,
        "class": klass,
        "input": None,
        "observable": None,
        "disposition": "unclassified",
        "test_path": test_path,
    }


def _load_seed() -> dict:
    path = Path(__file__).resolve().parent / SEED_NAME
    if not path.is_file():
        raise RegistryError(f"missing seed {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _lts_paths_exist(root: Path, rows: list[dict]) -> bool:
    lts = [row for row in rows if row["id"].startswith("lts-r018:")]
    if len(lts) != 8:
        return False
    for row in lts:
        path = row.get("test_path")
        if not path or not (root / path).is_file():
            return False
    return True


def _print_report(rows: list[dict]) -> None:
    print(f"scope {SCOPE}")
    print(f"rows {len(rows)}")
    for name, count in histogram(rows).items():
        print(f"class {name} {count}")
    for row in rows:
        print(f"{row['id']}\t{row['class']}\t{row['disposition']}")


def _repo_root() -> Path:
    start = Path(__file__).resolve().parent
    result = subprocess.run(
        ["git", "-C", str(start), "rev-parse", "--show-toplevel"],
        capture_output=True,
        check=False,
        text=True,
    )
    if result.returncode != 0:
        raise RegistryError(result.stderr.strip() or "git rev-parse failed")
    return Path(result.stdout.strip())


if __name__ == "__main__":
    sys.exit(main())
