#!/usr/bin/env python3
"""Extract a bounded bug registry from two changelog sections and LTS-R018.

The row ID helps readers find the source. The full SHA-256 of the normalized
changelog bullet or the exact mapping line binds evidence to that source.
The seed adds reviewed evidence for the two sections and eight lifecycle rows.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import posixpath
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import census


RC_VERSION = "1.0.0-rc.1"
VERSIONS = (RC_VERSION, "0.9.4")
SOURCE_COMMITS = {
    RC_VERSION: "3c1238516cb18f5f94544e9b56c6c85f3f6f5d5f",
    "0.9.4": "3df390f831e94719a5f0399e0bd486c6489f5ec4",
    "lts-r018": "4d9f023897c464cbfc6959f875e6fdfff4a67a45",
}
CHANGELOG = "CHANGELOG.md"
MAPPING = "docs/architecture/pre-lts-lifecycle-ffi-invariant-mapping.md"
SEED_NAME = "registry_seed.json"
SCOPE = "bounded"
# Reviewed in source order. The digest check catches changes at these positions.
_CHANGELOG_CLASSES = {
    RC_VERSION: (
        "compatibility", "compatibility", "compatibility", "release_tooling",
        "behavior", "release_tooling", "compatibility",
    ),
    "0.9.4": (
        "compatibility", "release_tooling", "release_tooling", "release_tooling",
        "release_tooling",
    ),
}
_IDENTITY_KEYS = ("id", "source", "source_commit", "source_sha256", "class")
_EVIDENCE_KEYS = ("input", "observable", "disposition", "test_path")
_ROW_KEYS = _IDENTITY_KEYS + _EVIDENCE_KEYS
_DISPOSITIONS = {
    "unclassified", "gap", "existing_test", "property", "counterexample",
    "not_a_behavior",
}
_DIGEST = re.compile(r"[0-9a-f]{64}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_LTS_LINE = re.compile(r"^\| (\d+)\. ")
_LINK = re.compile(r"\]\(([^)]+)\)")


class RegistryError(Exception):
    """The bounded registry could not be extracted."""


def extract(changelog: str, mapping: str, mapping_dir: str) -> list[dict]:
    """Return source identities and the test paths from the lifecycle mapping."""
    rows = []
    for version in VERSIONS:
        rows.extend(_changelog_rows(changelog, version))
    rows.extend(_lts_rows(mapping, mapping_dir))
    return rows


def identity(rows: list[dict]) -> list[dict]:
    """Return the fields that must stay the same when reviewing evidence."""
    return [{key: row.get(key) for key in _IDENTITY_KEYS} for row in rows]


def histogram(rows: list[dict]) -> dict[str, int]:
    """Count rows by class."""
    counts = Counter(row["class"] for row in rows)
    return dict(sorted(counts.items()))


def seed_problems(seed: object) -> list[str]:
    """Check field types and ensure row IDs are unique."""
    if not isinstance(seed, dict):
        return ["seed is not an object"]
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
    if _nonempty_text(row_id):
        if row_id in seen:
            reasons.append(f"duplicate row id {row_id}")
        seen.add(row_id)
    else:
        reasons.append("row id is missing or invalid")
    reasons.extend(_row_value_problems(row, row_id))
    return reasons


def _row_value_problems(row: dict, row_id: object) -> list[str]:
    reasons = []
    for key in ("source", "class"):
        if not _nonempty_text(row.get(key)):
            reasons.append(f"{row_id} has invalid {key}")
    for key, pattern in (("source_sha256", _DIGEST), ("source_commit", _COMMIT)):
        value = row.get(key)
        if not isinstance(value, str) or pattern.fullmatch(value) is None:
            reasons.append(f"{row_id} has invalid {key}")
    for key in ("input", "observable", "test_path"):
        value = row.get(key)
        if value is not None and not _nonempty_text(value):
            reasons.append(f"{row_id} has invalid {key}")
    disposition = row.get("disposition")
    if not isinstance(disposition, str) or disposition not in _DISPOSITIONS:
        reasons.append(f"{row_id} has unknown disposition")
    return reasons


def _nonempty_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and "\0" not in value


def corpus_problems(seed: object, extracted: list[dict], root: Path) -> list[str]:
    """Validate the reviewed rows against the current source and local paths."""
    reasons = seed_problems(seed)
    if reasons or not isinstance(seed, dict):
        return reasons
    rows = seed["rows"]
    reasons.extend(_identity_problems(rows, extracted))
    if not reasons:
        reasons.extend(_anchor_problems(root, extracted))
    for row in rows:
        path = row["test_path"]
        if path is not None and not _inside_repo(root, path):
            reasons.append(f"{row['id']} has invalid test_path")
    if not _lts_paths_exist(root, extracted):
        reasons.append("an LTS-R018 mapping test path is missing or invalid")
    return reasons


def _anchor_problems(root: Path, extracted: list[dict]) -> list[str]:
    anchors = []
    mapping_commit = SOURCE_COMMITS["lts-r018"]
    try:
        for version in VERSIONS:
            text = census._git(root, "show", f"{SOURCE_COMMITS[version]}:{CHANGELOG}")
            anchors.extend(_changelog_rows(text.decode("utf-8"), version))
        text = census._git(root, "show", f"{mapping_commit}:{MAPPING}")
        anchors.extend(_lts_rows(text.decode("utf-8"), posixpath.dirname(MAPPING)))
    except (OSError, ValueError, census.CensusError, RegistryError) as exc:
        return [f"cannot verify immutable registry sources: {exc}"]
    if identity(extracted) != identity(anchors):
        return ["current source identities differ from the immutable registry sources"]
    return []


def _identity_problems(rows: list[dict], extracted: list[dict]) -> list[str]:
    saved = {row["id"]: row for row in identity(rows)}
    current = {row["id"]: row for row in identity(extracted)}
    reasons = [f"missing row {row_id}" for row_id in sorted(current.keys() - saved.keys())]
    reasons.extend(f"unexpected row {row_id}" for row_id in sorted(saved.keys() - current.keys()))
    for row_id in sorted(current.keys() & saved.keys()):
        if current[row_id] != saved[row_id]:
            reasons.append(f"{row_id} source identity differs from the extract")
    if not reasons and list(current) != list(saved):
        reasons.append("seed rows are out of source order")
    return reasons


def main(argv: list[str] | None = None) -> int:
    """Print the registry. --check compares source identities with the seed."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate source identities and reviewed evidence against the bounded seed",
    )
    args = parser.parse_args(argv)
    try:
        root = _repo_root()
        rows = _extract_repo(root)
        seed = _load_seed() if args.check else None
    except RegistryError as exc:
        print(f"bug_registry: {exc}", file=sys.stderr)
        return 1
    if args.check:
        problems = corpus_problems(seed, rows, root)
        if problems or not isinstance(seed, dict):
            print("\n".join(problems), file=sys.stderr)
            return 1
        rows = seed["rows"]
        if seed.get("p1") == "INCONCLUSIVE":
            print("p1 INCONCLUSIVE")
    _print_report(rows)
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
            klass=_changelog_class(version, index),
            source_text=text,
            commit=SOURCE_COMMITS[version],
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
    after_blank = False
    for line in body.splitlines():
        if line.startswith("- "):
            _flush(items, current)
            current = [line[2:].strip()]
            after_blank = False
            continue
        if not current:
            continue
        text = line.strip()
        if not text:
            after_blank = True
            continue
        if after_blank and not line.startswith((" ", "\t")):
            _flush(items, current)
            current = []
            continue
        if after_blank:
            current.append("")
        # Include lazy paragraph continuations that have no leading spaces.
        current.append(text)
        after_blank = False
    _flush(items, current)
    return items


def _flush(items: list[str], current: list[str]) -> None:
    if current:
        items.append(" ".join(current))


def _changelog_class(version: str, index: int) -> str:
    classes = _CHANGELOG_CLASSES[version]
    return classes[index - 1] if index <= len(classes) else "unclassified"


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
            source_text=line,
            commit=SOURCE_COMMITS["lts-r018"],
            test_path=_first_test_path(line, mapping_dir),
        ))
    if len(rows) != 8:
        raise RegistryError(f"expected 8 LTS-R018 rows, found {len(rows)}")
    ids = [row["id"] for row in rows]
    if len(ids) != len(set(ids)):
        raise RegistryError("duplicate LTS-R018 row id")
    if set(ids) != {f"lts-r018:{number}" for number in range(1, 9)}:
        raise RegistryError("expected LTS-R018 row ids 1 through 8")
    return rows


def _first_test_path(line: str, mapping_dir: str) -> str | None:
    for link in _LINK.findall(line):
        if "://" in link or link.startswith("/"):
            continue
        path = posixpath.normpath(posixpath.join(mapping_dir, link))
        if path.startswith(("/", "..")):
            continue
        if "/tests/" in f"/{path}/" or path.endswith(("_test.c", "_test.rs")):
            return path
    return None


def _row(
    row_id: str, source: str, klass: str, source_text: str, commit: str,
    test_path: str | None = None,
) -> dict:
    return {
        "id": row_id,
        "source": source,
        "source_commit": commit,
        "source_sha256": hashlib.sha256(source_text.encode("utf-8")).hexdigest(),
        "class": klass,
        "input": None,
        "observable": None,
        "disposition": "unclassified",
        "test_path": test_path,
    }


def _load_seed() -> object:
    path = Path(__file__).resolve().parent / SEED_NAME
    if not path.is_file():
        raise RegistryError(f"missing seed {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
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
    if not _nonempty_text(raw):
        return False
    path = Path(raw)
    if path.is_absolute() or ".." in path.parts or raw != path.as_posix():
        return False
    root_real = root.resolve()
    try:
        candidate = (root_real / path).resolve()
        candidate.relative_to(root_real)
    except (OSError, RuntimeError, ValueError):
        return False
    return candidate.is_file()


def _print_report(rows: list[dict]) -> None:
    print(f"scope {SCOPE}")
    print(f"rows {len(rows)}")
    for name, count in histogram(rows).items():
        print(f"class {name} {count}")
    for row in rows:
        print(f"{row['id']}\t{row['class']}\t{row['disposition']}")
        for key in ("input", "observable", "test_path"):
            if row[key] is not None:
                print(f"  {key}: {row[key]}")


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
