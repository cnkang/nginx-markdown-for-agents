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

import census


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
    """Fields a later evidence or disposition edit must not change."""
    kept = []
    for row in rows:
        kept.append(
            {
                key: row.get(key)
                for key in _ROW_KEYS
                if key not in ("disposition", "input", "observable")
            }
        )
    return kept


def histogram(rows: list[dict]) -> dict[str, int]:
    """Count rows by class."""
    counts = Counter(row["class"] for row in rows)
    return dict(sorted(counts.items()))


def p1_result(rows: list[dict]) -> str:
    """The property step. INCONCLUSIVE when the largest open class has no input."""
    open_rows = [row for row in rows if row.get("disposition") == "unclassified"]
    if not open_rows:
        return "INCONCLUSIVE"
    counts = Counter(row["class"] for row in open_rows)
    top = sorted(counts, key=lambda name: (-counts[name], name))[0]
    chosen = [row for row in open_rows if row["class"] == top]
    missing = any(row.get("input") is None or row.get("observable") is None for row in chosen)
    if missing:
        return "INCONCLUSIVE"
    return top


def seed_problems(seed: dict) -> list[str]:
    """Return why the seed shape is wrong. Empty means the keys are present."""
    reasons = []
    if seed.get("scope") != SCOPE:
        reasons.append("scope is not bounded")
    rows = seed.get("rows")
    if not isinstance(rows, list):
        return reasons + ["seed rows are missing"]
    seen: set[str] = set()
    for row in rows:
        reasons.extend(_seed_row_problems(row, seen))
    return reasons


def _seed_row_problems(row: object, seen: set[str]) -> list[str]:
    if not isinstance(row, dict):
        return ["seed row is not an object"]
    reasons = []
    missing = [key for key in _ROW_KEYS if key not in row]
    if missing:
        reasons.append(f"{row.get('id')} missing {', '.join(missing)}")
    row_id = row.get("id")
    if isinstance(row_id, str) and row_id in seen:
        reasons.append(f"duplicate row id {row_id}")
    if isinstance(row_id, str):
        seen.add(row_id)
    return reasons


def _with_seed_state(rows: list[dict], seed_rows: list[dict]) -> list[dict]:
    """Show the disposition and evidence saved in the seed."""
    saved = {
        row.get("id"): row
        for row in seed_rows
        if isinstance(row, dict)
    }
    merged = []
    for row in rows:
        copy = dict(row)
        seed = saved.get(copy["id"])
        if seed is not None:
            for key in ("disposition", "input", "observable"):
                if key in seed:
                    copy[key] = seed[key]
        merged.append(copy)
    return merged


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
    try:
        seed = _load_seed() if args.check else None
    except RegistryError as exc:
        print(f"bug_registry: {exc}", file=sys.stderr)
        return 1
    if seed is not None:
        shape = seed_problems(seed)
        if shape:
            print("\n".join(shape), file=sys.stderr)
            return 1
        if identity(rows) != identity(seed["rows"]):
            print("bug_registry: seed ids differ from the extract", file=sys.stderr)
            return 1
        if not _lts_paths_exist(root, rows):
            print("bug_registry: an LTS-R018 test path is missing", file=sys.stderr)
            return 1
        if seed.get("p1") != p1_result(seed["rows"]):
            print("bug_registry: p1 result does not match the rows", file=sys.stderr)
            return 1
        rows = _with_seed_state(rows, seed["rows"])
    _print_report(rows, p1_result(rows))
    return 0


def _extract_repo(root: Path) -> list[dict]:
    try:
        changelog = (root / CHANGELOG).read_text(encoding="utf-8")
        mapping_path = root / MAPPING
        mapping = mapping_path.read_text(encoding="utf-8")
        mapping_dir = mapping_path.parent.relative_to(root).as_posix()
    except (OSError, ValueError) as exc:
        raise RegistryError(f"cannot read registry sources: {exc}") from exc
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
    ids = [row["id"] for row in rows]
    if len(ids) != len(set(ids)):
        raise RegistryError("duplicate LTS-R018 row id")
    return rows


def _first_test_path(line: str, mapping_dir: str) -> str | None:
    for link in _LINK.findall(line):
        if "://" in link or link.startswith("/"):
            continue
        path = posixpath.normpath(posixpath.join(mapping_dir, link))
        if path.startswith("/") or path.startswith(".."):
            continue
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
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RegistryError(f"cannot read seed {path}: {exc}") from exc


def _lts_paths_exist(root: Path, rows: list[dict]) -> bool:
    lts = [row for row in rows if row["id"].startswith("lts-r018:")]
    if len(lts) != 8:
        return False
    for row in lts:
        path = row.get("test_path")
        if not _inside_repo(root, path):
            return False
    return True


def _inside_repo(root: Path, raw: object) -> bool:
    """True when raw is a file whose resolved path stays inside root."""
    if not isinstance(raw, str) or "\0" in raw:
        return False
    text = raw.strip()
    if not text or text.startswith("/") or text.startswith(".."):
        return False
    root_real = root.resolve()
    try:
        candidate = (root_real / text).resolve()
        candidate.relative_to(root_real)
    except (OSError, ValueError):
        return False
    return candidate.is_file()


def _print_report(rows: list[dict], result: str) -> None:
    print(f"scope {SCOPE}")
    print(f"p1 {result}")
    print(f"rows {len(rows)}")
    for name, count in histogram(rows).items():
        print(f"class {name} {count}")
    for row in rows:
        print(f"{row['id']}\t{row['class']}\t{row['disposition']}")


def _repo_root() -> Path:
    start = Path(__file__).resolve().parent
    try:
        result = subprocess.run(
            ["git", "-C", str(start), "rev-parse", "--show-toplevel"],
            capture_output=True,
            check=False,
            text=True,
            env=census.git_env(),
            timeout=census.GIT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise RegistryError(
            f"git rev-parse timed out after {census.GIT_TIMEOUT_SECONDS}s"
        ) from exc
    if result.returncode != 0:
        raise RegistryError(result.stderr.strip() or "git rev-parse failed")
    return Path(result.stdout.removesuffix("\n"))


if __name__ == "__main__":
    sys.exit(main())
