#!/usr/bin/env python3
"""Verify bounded registry integrity and report Stretch completion.

The seed must match the immutable source corpus. An open class can have
unclassified rows or gaps. Every closed disposition requires evidence.
A COMPLETE property-step claim requires exactly one closed class.

Closure evidence carries the disposition as its kind and a rationale that
connects it to the row. A test selector names the relevant function in the
row's test_path. A counterexample artifact is JSON with the row ID, source
SHA-256, input, and actual observation. Selector checks recognize the
repository's common unit-test forms, including module-level Python tests.
Rust E2E scenario callbacks require a runner-aware selector and are outside
this check. A non-behavior disposition
requires a matching classification in the immutable source corpus.
Reviewers must assess the claimed coverage.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import symtable
import sys
from pathlib import Path

import bug_registry
import dead_code


CLOSED = {
    "property": {"test_selector"},
    "existing_test": {"test_selector"},
    "not_a_behavior": set(),
    "counterexample": {"artifact_path"},
}
OPEN_ROW = {"unclassified", "gap"}
P1_STATUSES = {"INCONCLUSIVE", "PARTIAL", "COMPLETE"}
_SELECTOR = re.compile(r"[A-Za-z_]\w*", re.ASCII)
_FUNCTION_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)
_SHELL_TOKEN = re.compile(
    r"""(?P<heredoc>(?<!<)<<(?P<tabs>-)?[ \t]*(?P<quote>['"]?)"""
    r"""(?P<delimiter>[\w.-]+)(?P=quote)(?=[ \t\n;|&<>]))"""
    r"""|\$'(?:[^'\\]|\\[\s\S])*'|'[^']*'|"(?:[^"\\]|\\[\s\S])*"|`(?:[^`\\]|\\[\s\S])*`"""
    r"""|(?P<invalid>(?<!<)<<(?!<)|['"`])"""
    r"""|\\[\s\S]|(?<![^ \t\n;|&()<>])\#[^\n]*|\n""",
)


def problems(seed: object, root: Path) -> list[str]:
    """Check class declarations, row dispositions, and evidence."""
    reasons = bug_registry.seed_problems(seed)
    if reasons or not isinstance(seed, dict):
        return reasons
    status = seed.get("class_status")
    if not isinstance(status, dict):
        return ["class_status is missing or is not an object"]
    rows = seed["rows"]
    reasons.extend(_class_problems(status, rows))
    for row in rows:
        reasons.extend(_row_problems(row, status, root))
    p1 = seed.get("p1")
    if not isinstance(p1, str) or p1 not in P1_STATUSES:
        reasons.append("p1 status is missing or invalid")
    elif p1 == "COMPLETE" and len(closed_classes(seed)) != 1:
        reasons.append("p1 COMPLETE requires exactly one closed class")
    return reasons


def closed_classes(seed: dict) -> list[str]:
    """Class names the seed marks closed, in sorted order."""
    status = seed.get("class_status") or {}
    return sorted(name for name, state in status.items() if state == "closed")


def main(argv: list[str] | None = None) -> int:
    """Check the registry seed."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 0 when the seed passes")
    args = parser.parse_args(argv)
    if not args.check:
        print("registry_lint: pass --check", file=sys.stderr)
        return 2
    try:
        seed = bug_registry._load_seed()
        root = bug_registry._repo_root()
        reasons = problems(seed, root)
        if not reasons:
            extracted = bug_registry._extract_repo(root)
            reasons = bug_registry.corpus_problems(seed, extracted, root)
    except bug_registry.RegistryError as exc:
        print(f"registry_lint: {exc}", file=sys.stderr)
        return 1
    if reasons:
        print("\n".join(reasons), file=sys.stderr)
        return 1
    closed = closed_classes(seed)
    print(f"scope {seed['scope']}")
    print("registry_integrity PASS")
    print(f"stretch_completion {seed['p1']}")
    print(f"closed {len(closed)}")
    for name in closed:
        print(f"class {name} closed")
    return 0


def _class_problems(status: dict, rows: list[dict]) -> list[str]:
    reasons = []
    classes = {row["class"] for row in rows}
    for name, state in status.items():
        if name not in classes:
            reasons.append(f"class_status contains unknown class {name}")
        if state not in ("open", "closed"):
            reasons.append(f"class {name} status must be open or closed")
    return reasons


def _row_problems(row: dict, status: dict, root: Path) -> list[str]:
    row_id = row["id"]
    klass = row["class"]
    if klass not in status:
        return [f"{row_id} class {klass} is not in class_status"]
    disposition = row["disposition"]
    if disposition in OPEN_ROW:
        if status[klass] == "closed":
            return [f"{row_id} is {disposition} in closed class {klass}"]
        if "evidence" in row:
            return [f"{row_id} has closure evidence with disposition {disposition}"]
        return []
    reason = _evidence_problem(row, root)
    return [f"{row_id} {reason}"] if reason else []


def _evidence_problem(row: dict, root: Path) -> str | None:
    disposition = row["disposition"]
    evidence = row.get("evidence")
    if disposition not in CLOSED:
        return "has an unsupported closure disposition"
    required = CLOSED[disposition] | {"kind", "rationale"}
    if not isinstance(evidence, dict) or set(evidence) != required:
        return f"requires {disposition} evidence with {', '.join(sorted(required))}"
    if evidence["kind"] != disposition or not bug_registry._nonempty_text(evidence["rationale"]):
        return f"requires a matching evidence kind and a rationale for {disposition}"
    if disposition == "not_a_behavior":
        if row["class"] != "not_a_behavior":
            return "not_a_behavior requires a non-behavioral source classification"
        return None
    if not row["input"] or not row["observable"]:
        return "requires a reproducible input and observable"
    if disposition == "counterexample":
        if not _has_counterexample(root, row, evidence["artifact_path"]):
            return "requires a valid local counterexample artifact bound to the source row"
    elif not _has_test(root, row["test_path"], evidence["test_selector"], disposition):
        return "requires a valid local test path and an existing test selector"
    return None


def _has_counterexample(root: Path, row: dict, raw: object) -> bool:
    if not bug_registry._inside_repo(root, raw):
        return False
    try:
        artifact = json.loads((root / raw).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return False
    return (
        isinstance(artifact, dict)
        and artifact.get("row_id") == row["id"]
        and artifact.get("source_sha256") == row["source_sha256"]
        and bug_registry._nonempty_text(artifact.get("input"))
        and bug_registry._nonempty_text(artifact.get("observation"))
    )


def _has_test(root: Path, raw: object, selector: object, disposition: str) -> bool:
    if not bug_registry._inside_repo(root, raw):
        return False
    if not isinstance(selector, str) or _SELECTOR.fullmatch(selector) is None:
        return False
    path = root / raw
    try:
        source = path.read_text(encoding="utf-8")
        if path.suffix == ".py":
            return _has_python_test(source, selector, disposition)
    except (OSError, ValueError, SyntaxError, RecursionError):
        return False
    return _has_source_test(path.suffix, source, selector, disposition)


def _has_python_test(source: str, selector: str, disposition: str) -> bool:
    if not selector.startswith("test_"):
        return False
    module = ast.parse(source)
    bindings = [node for node in ast.walk(module) if _binds_python_name(node, selector)]
    if len(bindings) != 1:
        return False
    node = bindings[0]
    if node not in module.body or not isinstance(node, _FUNCTION_DEFS):
        return False
    if disposition == "existing_test":
        return True
    given = any(_is_given(decorator) for decorator in node.decorator_list)
    return given and _imports_given(source, module, node.lineno)


def _binds_python_name(node: ast.AST, name: str) -> bool:
    if isinstance(node, (*_FUNCTION_DEFS, ast.ClassDef, ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
        return node.name == name
    if isinstance(node, ast.MatchMapping):
        return node.rest == name
    if isinstance(node, ast.Name):
        return node.id == name and isinstance(node.ctx, (ast.Store, ast.Del))
    return _may_import_name(node, name)


def _is_given(decorator: ast.expr) -> bool:
    callee = decorator.func if isinstance(decorator, ast.Call) else decorator
    return isinstance(callee, ast.Name) and callee.id == "given"


def _imports_given(source: str, module: ast.Module, before: int) -> bool:
    """Recognize an unaliased, unshadowed module-level Hypothesis import."""
    symbols = symtable.symtable(source, "<test evidence>", "exec")
    if "given" not in symbols.get_identifiers() or symbols.lookup("given").is_assigned():
        return False
    imports = [node for node in ast.walk(module) if _may_import_name(node, "given")]
    if len(imports) != 1:
        return False
    entry = imports[0]
    return (
        entry in module.body and isinstance(entry, ast.ImportFrom) and entry.level == 0
        and entry.module == "hypothesis" and entry.lineno < before
        and any(alias.name == "given" and alias.asname is None for alias in entry.names)
    )


def _may_import_name(node: ast.AST, name: str) -> bool:
    return isinstance(node, (ast.Import, ast.ImportFrom)) and any(
        (alias.asname or alias.name.partition(".")[0]) in {name, "*"}
        for alias in node.names
    )


def _has_source_test(suffix: str, source: str, selector: str, disposition: str) -> bool:
    name = re.escape(selector)
    if suffix == ".c":
        source = source.replace("\\\n", "")
    if suffix in {".c", ".rs"}:
        source = "\n".join(dead_code._code_lines(source, rust=suffix == ".rs"))
    if disposition == "property":
        return suffix == ".rs" and _has_proptest(source, name)
    if suffix == ".sh":
        source = _shell_code(source)
    patterns = {
        ".rs": (
            rf"(?m)^[ \t]*#\[test\][ \t]*\n"
            rf"(?:^[ \t]*#\[[^\n]+\][ \t]*\n)*"
            rf"^[ \t]*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn {name}\s*\("
        ),
        ".c": rf"(?m)^[ \t]*(?:[A-Za-z_]\w*[ \t]+)*{name}\s*\([^;)]{{0,400}}\)\s*\{{",
        ".sh": rf"(?m)^[ \t]*(?:function[ \t]+)?{name}[ \t]*\(\s*\)\s*\{{",
    }
    return suffix in patterns and re.search(patterns[suffix], source) is not None


def _shell_code(source: str) -> str:
    """Keep shell code and reject ambiguous redirections.

    Evidence accepts one standard heredoc delimiter per command line.
    """
    result = []
    offset = 0
    heredoc = None
    while offset is not None and (token := _SHELL_TOKEN.search(source, offset)):
        result.append(source[offset:token.start()])
        offset = token.end()
        if _invalid_shell_token(token, heredoc):
            return ""
        if token.group("heredoc"):
            heredoc = token
        if token[0] == "\n" and heredoc is not None:
            offset = _shell_heredoc_end(source, offset, heredoc)
            heredoc = None
        result.append("\n" if token[0] == "\n" else " ")
    if offset is None or heredoc is not None:
        return ""
    result.append(source[offset:])
    return "".join(result)


def _invalid_shell_token(token: re.Match[str], heredoc: re.Match[str] | None) -> bool:
    return bool(token.group("invalid") or (token.group("heredoc") and heredoc is not None))


def _shell_heredoc_end(source: str, start: int, opener: re.Match[str]) -> int | None:
    delimiter = opener.group("delimiter")
    strip_tabs = bool(opener.group("tabs"))
    while start <= len(source):
        newline = source.find("\n", start)
        end = len(source) if newline < 0 else newline
        line = source[start:end]
        if (line.lstrip("\t") if strip_tabs else line) == delimiter:
            return end
        start = end + 1
    return None


def _has_proptest(source: str, name: str) -> bool:
    signature = re.compile(
        rf"(?m)^[ \t]*#\[test\]\s*\n[ \t]*fn {name}\s*\(\s*[A-Za-z_]\w*\s+in\b"
    )
    macros = re.finditer(r"(?m)^[ \t]*proptest!\s*\{", source)
    return any(_proptest_contains(source, macro.end(), signature) for macro in macros)


def _proptest_contains(source: str, start: int, signature: re.Pattern[str]) -> bool:
    depth = 1
    found = False
    for token in re.compile(r"[{}]").finditer(source, start):
        if depth == 1 and signature.search(source, start, token.start()):
            found = True
        depth += 1 if token.group() == "{" else -1
        if depth == 0:
            return found
        start = token.end()
    return False


if __name__ == "__main__":
    sys.exit(main())
