"""Dead-code rows follow callers, tests, and the known-live symbol."""

from __future__ import annotations

import json
import os
import pytest
import subprocess
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import census
import dead_code


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_same_file_caller_stays_off_the_list(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "components/nginx-module/src/live.c",
        "static void\n"
        "helper(void)\n"
        "{\n"
        "}\n"
        "\n"
        "static void\n"
        "caller(void)\n"
        "{\n"
        "    helper();\n"
        "}\n",
    )
    names = {row["symbol"] for row in dead_code.dead_rows(tmp_path, set())}
    assert "helper" not in names


def test_bare_ngx_call_keeps_the_callee(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "components/nginx-module/src/call.c",
        "static void\n"
        "ngx_http_markdown_helper(void)\n"
        "{\n"
        "}\n"
        "\n"
        "static void\n"
        "ngx_http_markdown_caller(void)\n"
        "{\n"
        "    ngx_http_markdown_helper();\n"
        "}\n",
    )
    names = {row["symbol"] for row in dead_code.dead_rows(tmp_path, set())}
    assert "ngx_http_markdown_helper" not in names


def test_test_only_reference_is_on_the_list(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "components/nginx-module/src/dead.c",
        "static void\n"
        "only_tests(void)\n"
        "{\n"
        "}\n",
    )
    _write(
        tmp_path,
        "components/nginx-module/tests/unit/test_dead.c",
        "void test_only(void)\n"
        "{\n"
        "    only_tests();\n"
        "}\n",
    )
    rows = dead_code.dead_rows(tmp_path, set())
    assert [row["symbol"] for row in rows] == ["only_tests"]


def test_cfg_test_caller_does_not_keep_the_symbol(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "components/rust-converter/src/sample.rs",
        "fn only_from_tests() -> i32 {\n"
        "    1\n"
        "}\n"
        "\n"
        "#[cfg(test)]\n"
        "mod tests {\n"
        "    #[test]\n"
        "    fn calls_it() {\n"
        "        assert_eq!(super::only_from_tests(), 1);\n"
        "    }\n"
        "}\n",
    )
    names = {row["symbol"] for row in dead_code.dead_rows(tmp_path, set())}
    assert "only_from_tests" in names


def test_trait_method_stays_off_the_list(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "components/rust-converter/src/sink.rs",
        "trait Sink {\n"
        "    fn process_token(&self);\n"
        "}\n"
        "struct Adapter;\n"
        "impl Sink for Adapter {\n"
        "    fn process_token(&self) {}\n"
        "}\n",
    )
    names = {row["symbol"] for row in dead_code.dead_rows(tmp_path, set())}
    assert "process_token" not in names


def test_excluded_name_stays_off_the_list(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "components/nginx-module/src/kept.c",
        "static void\n"
        "markdown_filter(void)\n"
        "{\n"
        "}\n",
    )
    names = {
        row["symbol"]
        for row in dead_code.dead_rows(tmp_path, {"markdown_filter"})
    }
    assert "markdown_filter" not in names


def test_known_live_symbol_is_absent_and_denominator_matches_census() -> None:
    root = Path(__file__).resolve().parents[3]
    production = census.census_dict(census.head_commit(root))["production_lines"]
    report = dead_code.build_report(root, production)
    assert report["production_lines"] == production
    assert report["rows"]
    assert report["known_live_absent"] is True
    names = {row["symbol"] for row in report["rows"]}
    assert dead_code.KNOWN_LIVE not in names
    definitions, _uses = dead_code._scan(root)
    assert dead_code.KNOWN_LIVE in {row["name"] for row in definitions}
    script = subprocess.run(
        [sys.executable, str(root / "tools" / "stretch" / "census.py")],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    printed = json.loads(script.stdout)["production_lines"]
    assert report["production_lines"] == printed


def test_call_after_slash_slash_in_string_keeps_callee(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "components/nginx-module/src/a.c",
        "static void\n"
        "helper_one(void)\n"
        "{\n"
        "}\n"
        "static void\n"
        "caller_one(void)\n"
        "{\n"
        '    log("http://x"); helper_one();\n'
        "}\n",
    )
    names = {row["symbol"] for row in dead_code.dead_rows(tmp_path, set())}
    assert "helper_one" not in names


def test_name_in_string_literal_is_not_a_caller(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "components/nginx-module/src/b.c",
        "static void\n"
        "helper_two(void)\n"
        "{\n"
        "}\n"
        "static void\n"
        "other_two(void)\n"
        "{\n"
        '    log("helper_two");\n'
        "}\n",
    )
    names = {row["symbol"] for row in dead_code.dead_rows(tmp_path, set())}
    assert "helper_two" in names


def test_ngx_inline_pointer_return_is_scanned(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "components/nginx-module/src/c.c",
        "static ngx_inline const char *\n"
        "name_three(void)\n"
        "{\n"
        '    return "x";\n'
        "}\n",
    )
    names = {row["symbol"] for row in dead_code.dead_rows(tmp_path, set())}
    assert "name_three" in names


def test_schema_field_name_does_not_exclude_symbol() -> None:
    names = dead_code._contract_names(
        {"fields": [{"name": "build"}], "declared_names": ["markdown_x"]}
    )
    assert names == {"markdown_x"}


def _dead(root: Path) -> set[str]:
    return {row["symbol"] for row in dead_code.dead_rows(root, set())}


def test_standalone_test_fn_is_not_a_caller(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "components/rust-converter/src/lib.rs",
        "fn only_tests() {\n}\n\n#[test]\nfn checks() {\n    only_tests();\n}\n",
    )
    assert "only_tests" in _dead(tmp_path)


def test_bodyless_test_mod_does_not_hide_next_fn(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "components/rust-converter/src/lib.rs",
        "fn helper() {\n}\n\n#[cfg(test)]\nmod tests;\n\n"
        "pub fn caller() {\n    helper();\n}\n",
    )
    assert "helper" not in _dead(tmp_path)


def test_raw_string_with_quote_does_not_hide_call(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "components/rust-converter/src/lib.rs",
        "fn helper() {\n}\n\npub fn caller() {\n"
        '    let s = r#""//"#; helper();\n}\n',
    )
    assert "helper" not in _dead(tmp_path)


def test_malformed_contract_is_a_dead_code_error(tmp_path: Path) -> None:
    _write(tmp_path, "tools/compatibility/contracts/bad.json", "{not json")
    with pytest.raises(dead_code.DeadCodeError, match="bad.json"):
        dead_code.dead_rows(tmp_path)


def test_report_describes_candidate_line_share() -> None:
    report = dead_code.build_report(
        Path("."), 100, [{"symbol": "unused", "lines": 3}]
    )
    assert report["candidate_lines"] == 3
    assert report["candidate_line_share"] == 0.03


def test_symlinked_source_file_is_not_scanned(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    _write(outside, "leak.c", "static void\noutside_fn(void)\n{\n}\n")
    src = tmp_path / "components" / "nginx-module" / "src"
    src.mkdir(parents=True)
    os.symlink(outside / "leak.c", src / "linked.c")
    assert dead_code._production_files(tmp_path) == []


def test_symlinked_source_root_is_not_scanned(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    _write(outside, "leak.c", "static void\noutside_fn(void)\n{\n}\n")
    module = tmp_path / "components" / "nginx-module"
    module.mkdir(parents=True)
    os.symlink(outside, module / "src")
    assert dead_code._production_files(tmp_path) == []


def test_report_escapes_control_characters_in_paths(tmp_path: Path, capsys) -> None:
    _write(
        tmp_path,
        "components/nginx-module/src/evil\x1b[2J.c",
        "static void\nvictim(void)\n{\n}\n",
    )
    rows = dead_code.dead_rows(tmp_path, set())
    dead_code._print_report(dead_code.build_report(tmp_path, 100, rows))
    output = capsys.readouterr().out
    assert "\x1b" not in output
    assert "\\x1b" in output


@pytest.mark.parametrize("comma", ["", ","])
def test_cfg_test_field_does_not_hide_the_next_fn(
    tmp_path: Path, comma: str
) -> None:
    _write(
        tmp_path,
        "components/rust-converter/src/lib.rs",
        "struct S {\n"
        "    #[cfg(test)]\n"
        f"    probe: u32{comma}\n"
        "}\n\n"
        "impl S {\n"
        "    pub fn build() -> u32 { helper() }\n"
        "}\n\n"
        "fn helper() -> u32 { 1 }\n",
    )
    assert "helper" not in _dead(tmp_path)


@pytest.mark.parametrize("separator", [" ", "/* separator */", "/*\nseparator\n*/"])
def test_c_return_preserves_token_separation(
    tmp_path: Path, separator: str
) -> None:
    _write(
        tmp_path,
        "components/nginx-module/src/live.c",
        "static int helper(void) { return 1; }\n"
        "static int caller(void) {\n"
        f"    return{separator}helper();\n"
        "}\n",
    )
    assert "helper" not in _dead(tmp_path)


def test_nested_rust_comments_do_not_supply_candidate_references(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "components/rust-converter/src/lib.rs",
        "fn only_mentioned_in_comment() {}\n"
        "fn caller() {\n"
        "    /* outer /* inner */ only_mentioned_in_comment(); */\n"
        "}\n",
    )
    assert "only_mentioned_in_comment" in _dead(tmp_path)


def test_unrestricted_public_rust_fn_is_not_a_candidate(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "components/rust-converter/src/lib.rs",
        "pub fn external_api() {}\n"
        "pub(crate) fn internal_helper() {}\n",
    )
    assert _dead(tmp_path) == {"internal_helper"}


def test_c_callback_table_keeps_function_but_prototype_does_not(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "components/nginx-module/src/callback.c",
        "static void unused(void);\n"
        "static void unused(void) {}\n"
        "static void handler(void) {}\n"
        "static void (*const handlers[])(void) = { handler };\n",
    )
    assert _dead(tmp_path) == {"unused"}


def test_rust_char_literal_and_macro_reference(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "components/rust-converter/src/lib.rs",
        "fn helper() {}\n"
        "fn only_in_tests() {}\n"
        "#[cfg(test)]\n"
        "fn tests() {\n"
        "    let brace = '}';\n"
        "    only_in_tests();\n"
        "}\n"
        "pub fn caller() {\n"
        "    invoke!(helper);\n"
        "}\n",
    )
    assert _dead(tmp_path) == {"only_in_tests"}


def test_multiline_test_signature_stays_a_test_region(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "components/rust-converter/src/lib.rs",
        "fn helper() -> u32 { 1 }\n\n"
        "#[cfg(test)]\n"
        "fn checks(\n"
        "    unused: u32,\n"
        ") {\n"
        "    assert_eq!(helper(), 1);\n"
        "}\n",
    )
    assert "helper" in _dead(tmp_path)


@pytest.mark.parametrize(
    "path",
    [
        "components/nginx-module/src/probe.c",
        "components/rust-converter/src/probe.rs",
        "tools/compatibility/contracts/probe.json",
    ],
)
def test_source_snapshot_rejects_untracked_scan_inputs(
    tmp_path: Path, path: str
) -> None:
    census._git(tmp_path, "init", "--quiet")
    census._git(
        tmp_path, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.com",
        "commit", "--quiet", "--allow-empty", "--no-gpg-sign", "-m", "Initial commit",
    )
    commit = census.head_commit(tmp_path)
    _write(tmp_path, "unrelated.txt", "ignored by the scan\n")
    dead_code._check_source_snapshot(tmp_path, commit)
    _write(tmp_path, path, "untracked scan input\n")
    with pytest.raises(dead_code.DeadCodeError, match="must match HEAD"):
        dead_code._check_source_snapshot(tmp_path, commit)
