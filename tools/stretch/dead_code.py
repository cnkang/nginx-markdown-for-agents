#!/usr/bin/env python3
"""List production C and Rust symbols with no production caller.
This is a name-based heuristic, not a call graph. Any non-literal mention
of a name in another production line counts as a caller, and a caller does
not have to be reachable itself, so the share is only a lower bound on
dead code. It does not refute any larger deletion.
The symbol scan reads the working tree and the denominator comes from
census.py at HEAD, so run it on a clean tree.

A same-file caller outside the definition keeps the symbol. A test
file, a #[cfg(test)] region, a prototype, the compatibility contract,
the directive table, and an FFI export do not count as a caller.
production_lines comes from tools/stretch/census.py.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import census


KNOWN_LIVE = "ngx_http_markdown_header_filter"
C_SRC = "components/nginx-module/src"
RUST_SRC = "components/rust-converter/src"
CONTRACT_DIR = "tools/compatibility/contracts"
CENSUS_TIMEOUT_SECONDS = 120

_ID = r"[A-Za-z_]\w*"
_NAME_LINE = re.compile(r"^(" + _ID + r")\s*\(", re.ASCII)
_TYPE_LINE = re.compile(
    r"^(?:static\s+|extern\s+|inline\s+|ngx_inline\s+){0,3}"
    r"(?:unsigned\s+|signed\s+|struct\s+|enum\s+|const\s+){0,4}"
    r"[A-Za-z_]\w{0,64}"
    r"(?:\s+\*?\s*[A-Za-z_]\w{0,64})?\s*\**\s*$",
    re.ASCII,
)
_ONE_LINE = re.compile(
    r"^(?:static\s+|extern\s+|inline\s+)?"
    r"(?:const\s+|unsigned\s+|struct\s+|enum\s+)?"
    r"(?:[A-Za-z_]\w{0,64}\s+){1,6}"
    r"\*?\s*([A-Za-z_]\w{0,64})\s*\([^;]{0,400}\)\s*\{",
    re.ASCII,
)
_RUST_FN = re.compile(
    r"^(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+"
    r"(" + _ID + r")\s*(?:\(|<)",
    re.ASCII,
)
_PROTO_LINE = re.compile(
    r"^(?:static\s+|extern\s+|inline\s+|const\s+)*"
    r"(?:struct\s+|enum\s+|unsigned\s+|signed\s+)?"
    r"(?:void|int|char|long|short|float|double|size_t|ssize_t|"
    r"u_char|u_int|[A-Za-z_]\w*_t|ngx_\w+)"
    r"\s+\**\s*" + _ID + r"\s*\(",
    re.ASCII,
)
_CHAR_LITERAL = re.compile(r"'(?:\\.[^']{0,8}|[^\\'\n])'")
_RAW_OPEN = re.compile(r'b?r(#{0,255})"', re.ASCII)
_IDENT = re.compile(_ID, re.ASCII)
_DIRECTIVE = re.compile(r'"(markdown_[a-z0-9_]+)"')
_EXTERN = re.compile(r'extern\s+"C"\s+fn\s+(' + _ID + r')', re.ASCII)
_SKIP_NAMES = frozenset(
    {"if", "for", "while", "switch", "return", "sizeof", "defined"}
)


class DeadCodeError(Exception):
    """The dead-code census could not read its inputs."""


def dead_rows(root: Path, exclusions: set[str] | None = None) -> list[dict]:
    """Return dead production symbols. Each row has symbol, path, line, lines."""
    root = root.resolve()
    names = exclusions if exclusions is not None else _exclusions(root)
    symbols, uses = _scan(root)
    rows = []
    for symbol in symbols:
        if symbol["name"] in names:
            continue
        if _has_caller(symbol, uses):
            continue
        rows.append(
            {
                "symbol": symbol["name"],
                "path": symbol["path"],
                "line": symbol["line"],
                "lines": symbol["end"] - symbol["line"] + 1,
            }
        )
    rows.sort(key=lambda row: (-row["lines"], row["path"], row["symbol"], row["line"]))
    return rows


def build_report(root: Path, production_lines: int, rows: list[dict] | None = None) -> dict:
    """Attach the S0 denominator and the lower-bound share."""
    found = dead_rows(root) if rows is None else rows
    unreachable = sum(row["lines"] for row in found)
    if production_lines <= 0:
        raise DeadCodeError("production_lines must be positive")
    share = unreachable / production_lines
    return {
        "production_lines": production_lines,
        "unreachable_lines": unreachable,
        "lower_bound_share": share,
        "known_live_absent": all(row["symbol"] != KNOWN_LIVE for row in found),
        "rows": found,
    }


def _printable(text: str) -> str:
    """Escape control characters so a path cannot drive the terminal."""
    parts = []
    for char in text:
        if char.isprintable():
            parts.append(char)
            continue
        code = ord(char)
        parts.append(f"\\x{code:02x}" if code <= 0xFF else f"\\u{code:04x}")
    return "".join(parts)


def main(argv: list[str] | None = None) -> int:
    """Print the census. --check fails when the known-live symbol is listed."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail if the known-live symbol is listed as dead",
    )
    args = parser.parse_args(argv)
    try:
        root = _repo_root()
        production = _census_production(root)
        report = build_report(root, production)
    except DeadCodeError as exc:
        print(f"dead_code: {_printable(str(exc))}", file=sys.stderr)
        return 1
    if args.check and not report["known_live_absent"]:
        print(f"dead_code: {KNOWN_LIVE} is on the dead list", file=sys.stderr)
        return 1
    _print_report(report)
    return 0


def _print_report(report: dict) -> None:
    print(f"production_lines {report['production_lines']}")
    print(f"unreachable_lines {report['unreachable_lines']}")
    print(f"lower_bound_share {report['lower_bound_share']:.6f}")
    print(
        f"{KNOWN_LIVE} "
        + ("absent" if report["known_live_absent"] else "present")
    )
    print(f"rows {len(report['rows'])}")
    for row in report["rows"]:
        print(
            f"{row['lines']}\t{_printable(row['symbol'])}\t"
            f"{_printable(row['path'])}:{row['line']}"
        )


def _scan(root: Path) -> tuple[list[dict], dict[str, list[tuple[str, int]]]]:
    symbols: list[dict] = []
    uses: dict[str, list[tuple[str, int]]] = {}
    for path in _production_files(root):
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = path.relative_to(root).as_posix()
        code = _code_lines(text)
        symbols.extend(_definitions(rel, code, text.splitlines()))
        _collect_uses(rel, code, uses)
    return symbols, uses


def _definitions(rel: str, code: list[str], raw_lines: list[str]) -> list[dict]:
    found = []
    in_test = _test_regions(code) if rel.endswith(".rs") else set()
    trait_impl = _trait_impl_lines(code) if rel.endswith(".rs") else set()
    index = 0
    while index < len(code):
        if index in in_test or index in trait_impl:
            index += 1
            continue
        name, sig_start = _definition_at(rel, code, index)
        if name is None or name in _SKIP_NAMES:
            index += 1
            continue
        if _near_marker(raw_lines, index, ("no_mangle", "#[test]", "#[cfg(test)]")):
            index += 1
            continue
        end = _span_end(code, index)
        found.append(
            {
                "name": name,
                "path": rel,
                "line": sig_start + 1,
                "end": end + 1,
            }
        )
        index = end + 1
    return found


def _definition_at(rel: str, code: list[str], index: int) -> tuple[str | None, int]:
    """Return the name and the 0-based line where the signature starts."""
    line = code[index].strip()
    if rel.endswith(".rs"):
        if line.endswith(";"):
            return None, 0
        match = _RUST_FN.match(line)
        if match is None:
            return None, 0
        return match.group(1), index
    one = _ONE_LINE.match(line)
    if one is not None and not line.endswith(";"):
        return one.group(1), index
    name_match = _NAME_LINE.match(line)
    if name_match is None or line.endswith(";"):
        return None, 0
    prev = _previous_code(code, index)
    if prev is None or _TYPE_LINE.match(prev) is None:
        return None, 0
    return name_match.group(1), _previous_index(code, index)


def _previous_index(code: list[str], index: int) -> int:
    cursor = index - 1
    while cursor >= 0 and code[cursor].strip() == "":
        cursor -= 1
    return max(cursor, 0)


def _previous_code(code: list[str], index: int) -> str | None:
    cursor = _previous_index(code, index)
    if cursor >= index or code[cursor].strip() == "":
        return None
    return code[cursor].strip()


def _span_end(code: list[str], index: int) -> int:
    depth = 0
    seen_open = False
    for cursor in range(index, len(code)):
        depth += code[cursor].count("{") - code[cursor].count("}")
        if "{" in code[cursor]:
            seen_open = True
        if seen_open and depth <= 0:
            return cursor
    return index


def _collect_uses(
    rel: str,
    code: list[str],
    uses: dict[str, list[tuple[str, int]]],
) -> None:
    # Uses inside a definition are filtered per symbol. A call in another
    # function in this file has to stay visible, or every helper looks dead.
    test_lines = _test_regions(code) if rel.endswith(".rs") else set()
    test_lines |= _test_fn_regions(code) if rel.endswith(".rs") else set()
    for index, line in enumerate(code):
        stripped = line.strip()
        if stripped == "" or index in test_lines or _is_prototype(stripped):
            continue
        line_no = index + 1
        for name in set(_IDENT.findall(stripped)):
            uses.setdefault(name, []).append((rel, line_no))


def _has_caller(symbol: dict, uses: dict[str, list[tuple[str, int]]]) -> bool:
    for path, line_no in uses.get(symbol["name"], []):
        if path == symbol["path"] and symbol["line"] <= line_no <= symbol["end"]:
            continue
        return True
    return False


def _is_prototype(line: str) -> bool:
    # A bare call ngx_foo(r); starts with the callee. A prototype has a
    # type token before that name. Treating every ngx_ line as a prototype
    # hides the caller and marks the callee dead.
    if "=" in line or not line.endswith(";") or "(" not in line:
        return False
    return _PROTO_LINE.match(line) is not None


def _trait_impl_lines(code: list[str]) -> set[int]:
    """Lines inside `impl Trait for Type`. The trait is the caller."""
    return _braced_regions(code, _is_trait_impl)


def _is_trait_impl(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith("impl ") and " for " in stripped


def _test_regions(code: list[str]) -> set[int]:
    """Line indexes covered by a #[cfg(test)] block. Calls there are tests."""
    return _braced_regions(code, lambda line: "#[cfg(test)]" in line)


def _test_fn_regions(code: list[str]) -> set[int]:
    """Line indexes of standalone #[test] fn bodies, built only by --test."""
    return _braced_regions(code, lambda line: "#[test]" in line)


def _braced_regions(code: list[str], start_line) -> set[int]:
    pending = False
    stack: list[int] = []
    depth = 0
    parens = 0
    covered: set[int] = set()
    for index, line in enumerate(code):
        if start_line(line):
            pending = True
        depth, parens, pending = _region_step(
            index, line, depth, parens, pending, stack, covered
        )
    return covered


def _region_step(
    index: int,
    line: str,
    depth: int,
    parens: int,
    pending: bool,
    stack: list[int],
    covered: set[int],
) -> tuple[int, int, bool]:
    start_depth = depth
    depth += line.count("{") - line.count("}")
    start_parens = parens
    parens += line.count("(") - line.count(")")
    if pending:
        pending = _keep_pending(
            index, line, start_depth, depth, start_parens, stack, covered
        )
    if stack:
        covered.add(index)
    while stack and depth <= stack[-1]:
        stack.pop()
    return depth, parens, pending


def _keep_pending(
    index: int,
    line: str,
    start_depth: int,
    depth: int,
    start_parens: int,
    stack: list[int],
    covered: set[int],
) -> bool:
    if depth > start_depth:
        stack.append(start_depth)
        return False
    if "{" in line:
        # Braces balance on this line, so the item ends here.
        covered.add(index)
        return False
    if _attribute_ends(line, start_parens):
        return False
    return True


def _attribute_ends(line: str, start_parens: int) -> bool:
    stripped = line.rstrip()
    if stripped.endswith(";"):
        # A bodyless item such as `mod tests;` ends the attribute.
        return True
    # A field or variant ends the attribute without a body. A comma inside a
    # multi-line signature has start_parens > 0 and keeps it.
    return start_parens == 0 and stripped.endswith(",")


def _near_marker(raw_lines: list[str], index: int, markers: tuple[str, ...]) -> bool:
    # Attributes sit on the signature. Stop at the previous function so a
    # short #[test] above does not hide the next production function.
    chunks = [raw_lines[index]] if index < len(raw_lines) else []
    cursor = index - 1
    while cursor >= 0 and index - cursor <= 8:
        text = raw_lines[cursor].strip()
        if text != "" and not text.startswith("#") and not text.startswith("//"):
            break
        chunks.append(raw_lines[cursor])
        cursor -= 1
    window = "\n".join(chunks)
    return any(marker in window for marker in markers)


def _code_lines(text: str) -> list[str]:
    """Blank comments and string or char literal contents, keep line count."""
    out: list[str] = []
    pos = 0
    while pos < len(text):
        pos = _lex_step(text, pos, out)
    return [line.rstrip() for line in "".join(out).split("\n")]


def _lex_step(text: str, pos: int, out: list[str]) -> int:
    two = text[pos:pos + 2]
    if two == "//":
        end = text.find("\n", pos)
        return len(text) if end < 0 else end
    if two == "/*":
        end = text.find("*/", pos + 2)
        end = len(text) if end < 0 else end + 2
        out.append("\n" * text.count("\n", pos, end))
        return end
    raw = _RAW_OPEN.match(text, pos)
    if raw is not None and (pos == 0 or not _is_ident_char(text[pos - 1])):
        return _skip_raw(text, raw, out)
    if text[pos] == '"':
        return _skip_literal(text, pos, '"', out)
    match = _CHAR_LITERAL.match(text, pos) if text[pos] == "'" else None
    if match is not None:
        out.append("''")
        return match.end()
    out.append(text[pos])
    return pos + 1


def _is_ident_char(char: str) -> bool:
    return char == "_" or char.isalnum()


def _skip_raw(text: str, opening: re.Match, out: list[str]) -> int:
    closer = '"' + opening.group(1)
    end = text.find(closer, opening.end())
    end = len(text) if end < 0 else end + len(closer)
    out.append('""' + "\n" * text.count("\n", opening.start(), end))
    return end


def _skip_literal(text: str, pos: int, quote: str, out: list[str]) -> int:
    cursor = pos + 1
    newlines = ""
    while cursor < len(text) and text[cursor] != quote:
        if text[cursor] == "\\":
            cursor += 1
        if cursor < len(text) and text[cursor] == "\n":
            newlines += "\n"
        cursor += 1
    out.append(quote + quote + newlines)
    return cursor + 1


def _production_files(root: Path) -> list[Path]:
    found = []
    for base, suffix in ((C_SRC, ".c"), (C_SRC, ".h"), (RUST_SRC, ".rs")):
        found.extend(_source_paths(root, base, suffix))
    return sorted(found)


def _source_paths(root: Path, base: str, suffix: str) -> list[Path]:
    directory = root / base
    if directory.is_symlink() or not directory.is_dir():
        return []
    return [
        path
        for path in directory.rglob(f"*{suffix}")
        if _is_source_file(path, root)
    ]


def _is_source_file(path: Path, root: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    rel = path.relative_to(root).as_posix()
    if _is_test_path(rel):
        return False
    return _contained(path, root)


def _contained(path: Path, root: Path) -> bool:
    """True when path resolves inside the repository root."""
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def _is_test_path(rel: str) -> bool:
    parts = rel.split("/")
    return "tests" in parts or rel.endswith("/tests.rs") or rel.endswith("tests.rs")


def _exclusions(root: Path) -> set[str]:
    names: set[str] = set()
    directive_header = root / C_SRC / "ngx_http_markdown_directive_names.h"
    if directive_header.is_file():
        names.update(_DIRECTIVE.findall(directive_header.read_text(encoding="utf-8", errors="replace")))
    for path in _production_files(root):
        if path.suffix != ".rs":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        names.update(_EXTERN.findall(text))
    contract_dir = root / CONTRACT_DIR
    if contract_dir.is_dir():
        for path in sorted(contract_dir.glob("*.json")):
            names.update(_contract_names(_read_contract(path)))
    return names


def _read_contract(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DeadCodeError(f"cannot read contract {path}: {exc}") from exc


def _contract_names(node: object) -> set[str]:
    found: set[str] = set()
    if isinstance(node, dict):
        _contract_dict(node, found)
    elif isinstance(node, list):
        for item in node:
            found.update(_contract_names(item))
    return found


def _contract_dict(node: dict, found: set[str]) -> None:
    for key, value in node.items():
        if key in {"declared_names", "handshake_symbols"}:
            _add_contract_value(value, found)
        found.update(_contract_names(value))


def _add_contract_value(value: object, found: set[str]) -> None:
    if isinstance(value, str) and _IDENT.fullmatch(value):
        found.add(value)
        return
    if not isinstance(value, list):
        return
    for item in value:
        if isinstance(item, str) and _IDENT.fullmatch(item):
            found.add(item)


def _census_production(root: Path) -> int:
    script = root / "tools" / "stretch" / "census.py"
    try:
        result = subprocess.run(
            [sys.executable, str(script)],
            cwd=root,
            capture_output=True,
            check=False,
            text=True,
            timeout=CENSUS_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise DeadCodeError(
            f"census.py timed out after {CENSUS_TIMEOUT_SECONDS}s"
        ) from exc
    if result.returncode != 0:
        raise DeadCodeError(result.stderr.strip() or "census.py failed")
    try:
        payload = json.loads(result.stdout)
        value = int(payload["production_lines"])
    except (KeyError, TypeError, ValueError) as exc:
        raise DeadCodeError("census.py did not print production_lines") from exc
    return value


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
        raise DeadCodeError(
            f"git rev-parse timed out after {census.GIT_TIMEOUT_SECONDS}s"
        ) from exc
    if result.returncode != 0:
        raise DeadCodeError(result.stderr.strip() or "git rev-parse failed")
    return Path(result.stdout.removesuffix("\n"))


if __name__ == "__main__":
    sys.exit(main())
