#!/bin/bash
# Integration tests for install.sh structured error message format.
# Validates: Requirements 12.4
#
# Property 9: Install script error message format consistency
# — All error exit paths SHALL produce [ERROR] <category>: <description>
#   followed by at least one [SUGGEST] <suggestion> on stderr.
#
# Usage: bash tools/tests/test_install_error_format.sh
# Exit 0 if all tests pass, exit 1 if any fail.
# Compatible with bash 3.2+ on macOS and Linux.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
INSTALL_SCRIPT="$REPO_ROOT/tools/install.sh"

PASS_COUNT=0
FAIL_COUNT=0
SKIP_COUNT=0
_PYTHON3_HIDDEN_SKIPPED=0

# Track temporary shim directories for cleanup on interruption
_SHIM_DIRS=()
# _cleanup_shim_dirs removes temporary shim directories recorded in _SHIM_DIRS, ignoring any removal errors.
_cleanup_shim_dirs() {
  for d in "${_SHIM_DIRS[@]+"${_SHIM_DIRS[@]}"}"; do
    rm -rf "$d" 2>/dev/null || true
  done
  return 0
}
trap _cleanup_shim_dirs EXIT INT TERM

# Repeated separator line
SEPARATOR_LINE="========================================================================"

# Colors (if terminal supports them)
if [[ -t 1 ]]; then
  GREEN='\033[0;32m'
  RED='\033[0;31m'
  YELLOW='\033[0;33m'
  NC='\033[0m'
else
  GREEN=''
  RED=''
  YELLOW=''
  NC=''
fi

# pass increments PASS_COUNT and prints a green "PASS" line with the provided message.
pass() {
  local msg="$1"
  PASS_COUNT=$((PASS_COUNT + 1))
  echo -e "  ${GREEN}PASS${NC}: ${msg}"
  return 0
}

# fail increments FAIL_COUNT, prints a red "FAIL" line with the provided message to stderr, and, if a detail is supplied, prints an indented "Detail: <detail>" line.
fail() {
  local msg="$1"
  local detail="${2:-}"
  FAIL_COUNT=$((FAIL_COUNT + 1))
  echo -e "  ${RED}FAIL${NC}: ${msg}" >&2
  if [[ -n "${detail}" ]]; then
    echo "        Detail: ${detail}" >&2
  fi
  return 0
}

# skip increments SKIP_COUNT, prints a yellow "SKIP" line with the provided message, and returns 0.
skip() {
  local msg="$1"
  SKIP_COUNT=$((SKIP_COUNT + 1))
  echo -e "  ${YELLOW}SKIP${NC}: ${msg}"
  return 0
}

# Verify stderr contains at least one [ERROR] <category>: <message> line.
# assert_has_error_format checks stderr for a line matching "[ERROR] <category>: <message>" and returns 0 if such a line is present, 1 otherwise.
# assert_has_error_format checks whether the given stderr text contains a line that matches "[ERROR] <category>: <message>" where <category> is lowercase letters and underscores and <message> is non-empty.
assert_has_error_format() {
  local stderr_output="$1"
  echo "$stderr_output" | grep -qE '^\[ERROR\] [a-z_]+: .+'
  return $?
}

# Verify stderr contains at least one [SUGGEST] <suggestion> line.
# assert_has_suggest_format checks whether the given stderr output contains a line beginning with "[SUGGEST] ".
# assert_has_suggest_format checks whether the given stderr text contains at least one line starting with "[SUGGEST]" followed by a suggestion.
assert_has_suggest_format() {
  local stderr_output="$1"
  echo "$stderr_output" | grep -qE '^\[SUGGEST\] .+'
  return $?
}

# Build a PATH that contains all current PATH directories but hides a
# specific binary by placing a shim directory first.
# Usage: build_path_hiding <binary_name>
# build_path_hiding creates a temporary shim directory that hides the specified binary from PATH, echoes the modified PATH with the shim directory placed first to stdout, prints the shim directory path to stderr, and records the shim in _SHIM_DIRS for later cleanup.
build_path_hiding() {
  local binary_name="$1"
  local shim_dir
  shim_dir="$(mktemp -d)"
  _SHIM_DIRS+=("$shim_dir")

  # Create shim scripts for common utilities so they remain accessible,
  # but do NOT create one for the binary we want to hide.
  # The approach: put an empty shim dir at the front and rely on the
  # real PATH for everything except the hidden binary.
  # We simply remove directories containing the target binary.
  local new_path=""
  local dir
  while IFS= read -r -d ':' dir || [[ -n "$dir" ]]; do
    if [[ -x "$dir/$binary_name" ]]; then
      # Skip this directory only if it contains the binary to hide
      # But we need the other binaries from this dir, so symlink them
      if [[ -d "$dir" ]]; then
        for bin in "$dir"/*; do
          local bname
          bname="$(basename "$bin")"
          if [[ "$bname" != "$binary_name" && -x "$bin" && ! -e "$shim_dir/$bname" ]]; then
            ln -sf "$bin" "$shim_dir/$bname" 2>/dev/null || true
          fi
        done
      fi
    else
      if [[ -n "$new_path" ]]; then
        new_path="${new_path}:${dir}"
      else
        new_path="$dir"
      fi
    fi
  done <<< "$PATH"

  # Put shim dir first so its symlinks take priority
  echo "${shim_dir}:${new_path}"
  # Caller is responsible for cleaning up shim_dir
  echo "$shim_dir" >&2
  return 0
}

# Run install.sh with nginx absent from PATH, capture its structured error
# output, and store the captured streams in `_LAST_STDOUT` and `_LAST_STDERR`.
# Usage: run_hiding_nginx <test_name> [extra_args...]
run_hiding_nginx() {
  local test_name="$1"
  shift

  local stderr_file stdout_file shim_info
  stderr_file="$(mktemp)"
  stdout_file="$(mktemp)"
  shim_info="$(mktemp)"

  # Build restricted PATH (hide nginx); shim dir path comes on stderr
  local restricted_path
  restricted_path="$(build_path_hiding nginx 2>"$shim_info")"
  local shim_dir
  shim_dir="$(cat "$shim_info")"
  rm -f "$shim_info"

  # install.sh resolves commands through TRUSTED_COMMAND_PATH, so hiding
  # nginx on PATH does not hide a host install and can reach the network.
  # A missing absolute NGINX_BIN fails before discovery, download, or install.
  SKIP_ROOT_CHECK=1 \
    NGINX_BIN="/usr/bin/nginx-markdown-for-agents-test-absent" \
    PATH="$restricted_path" \
    bash "$INSTALL_SCRIPT" "$@" >"$stdout_file" 2>"$stderr_file" || true

  local stderr_content stdout_content
  stderr_content="$(cat "$stderr_file")"
  stdout_content="$(cat "$stdout_file")"
  rm -f "$stderr_file" "$stdout_file"
  rm -rf "$shim_dir"

  if [[ -z "$stderr_content" ]]; then
    fail "$test_name — no stderr output captured"
    echo ""
    return 1
  fi

  if assert_has_error_format "$stderr_content"; then
    pass "$test_name — [ERROR] format present"
  else
    fail "$test_name — missing [ERROR] <category>: <message>" \
         "stderr: $(echo "$stderr_content" | head -5)"
  fi

  if assert_has_suggest_format "$stderr_content"; then
    pass "$test_name — [SUGGEST] format present"
  else
    fail "$test_name — missing [SUGGEST] <suggestion>" \
         "stderr: $(echo "$stderr_content" | head -5)"
  fi

  # Return stdout via a global variable for callers that need it
  _LAST_STDOUT="$stdout_content"
  _LAST_STDERR="$stderr_content"
  return 0
}

# Verify that hostile PATH wrappers are not executed by the privileged
# installer path.  The explicit nginx path is a writable-directory symlink
# target, so resolution must fail before any network or archive command runs.
run_hostile_path_guard() {
  local stderr_file stdout_file shim_dir marker utility
  shim_dir="$(mktemp -d)"
  _SHIM_DIRS+=("$shim_dir")
  marker="$shim_dir/invoked"

  for utility in curl python3 tar grep; do
    cat > "$shim_dir/$utility" <<EOF
#!/bin/sh
: > "$marker"
exit 99
EOF
    chmod +x "$shim_dir/$utility"
  done

  ln -s /bin/true "$shim_dir/nginx"
  stderr_file="$(mktemp)"
  stdout_file="$(mktemp)"
  SKIP_ROOT_CHECK=1 NGINX_BIN="$shim_dir/nginx" PATH="$shim_dir:$PATH" \
    bash "$INSTALL_SCRIPT" >"$stdout_file" 2>"$stderr_file" || true

  if [[ -e "$marker" ]]; then
    fail "hostile PATH guard — a wrapper was executed"
  else
    pass "hostile PATH guard — wrappers were not executed"
  fi

  if grep -q "trusted nginx" "$stderr_file"; then
    pass "hostile PATH guard — writable symlink was rejected"
  else
    fail "hostile PATH guard — writable symlink was not rejected" \
      "stderr: $(head -5 "$stderr_file")"
  fi

  rm -f "$stderr_file" "$stdout_file"
  rm -rf "$shim_dir"
  return 0
}

run_hiding_python3_with_fake_nginx() {
  shift
  _PYTHON3_HIDDEN_SKIPPED=0

  local stderr_file stdout_file shim_info trusted_nginx candidate
  stderr_file="$(mktemp)"
  stdout_file="$(mktemp)"
  shim_info="$(mktemp)"

  local restricted_path
  restricted_path="$(build_path_hiding python3 2>"$shim_info")"
  local shim_dir
  shim_dir="$(cat "$shim_info")"
  rm -f "$shim_info"

  # Reuse install.sh's own trust rules for the candidate path instead of
  # assuming any executable under a "system" root will be accepted: the
  # installer additionally resolves the path (canonicalize_path +
  # is_trusted_nginx_path) and, when running as root, requires every
  # component to be root-owned and non-writable by group/other
  # (is_secure_trusted_path).  A candidate that would fail those checks
  # produces a NGINX_BIN trust error instead of the missing-python3 error
  # this test asserts, so such a candidate is skipped rather than used.
  # The same applies to the resolution itself: install.sh rejects a symlink
  # whose target escapes the trusted roots, so this probe must follow the
  # final component too.  Resolving only the directory (as "cd dir && pwd
  # -P" does) would test the symlink's own path instead of the real file
  # install.sh ends up validating.
  canonicalize_candidate() {
    # Mirrors install.sh canonicalize_path (same shape, including the
    # 40-hop symlink budget): resolve the parent directory physically, then
    # follow a final-component symlink until the path names a real file.
    local path="$1"
    local dir="" file="" target="" i=0
    if [[ -z "$path" ]]; then
      return 1
    fi
    if [[ "$path" != /* ]]; then
      path="$(pwd)/$path"
    fi
    if ! dir="$(cd "$(dirname "$path")" 2>/dev/null && pwd -P)"; then
      return 1
    fi
    file="$(basename "$path")"
    while [[ -L "$dir/$file" ]]; do
      if [[ $i -ge 40 ]]; then
        return 1
      fi
      if ! target="$(readlink "$dir/$file" 2>/dev/null)"; then
        return 1
      fi
      [[ -n "$target" ]] || return 1
      if [[ "$target" != /* ]]; then
        target="$dir/$target"
      fi
      if ! dir="$(cd "$(dirname "$target")" 2>/dev/null && pwd -P)"; then
        return 1
      fi
      file="$(basename "$target")"
      i=$((i + 1))
    done
    printf '%s/%s\n' "$dir" "$file"
    return 0
  }

  candidate_is_usable() {
    local candidate="$1"
    local resolved
    resolved="$(canonicalize_candidate "$candidate")" || return 1
    [[ -f "$resolved" && -x "$resolved" ]] || return 1
    # Same root allowlist as install.sh TRUSTED_NGINX_ROOTS (subset that a
    # test host can plausibly provide).
    case "$resolved" in
      /usr/sbin/*|/usr/bin/*|/sbin/*|/bin/*|/usr/local/sbin/*|/usr/local/bin/*|\
      /opt/homebrew/sbin/*|/opt/homebrew/bin/*|\
      /usr/local/nginx/sbin/*|/opt/nginx/sbin/*|/usr/share/nginx/sbin/*) ;;
      *) return 1 ;;
    esac
    if [[ "${EUID}" -eq 0 ]]; then
      # is_secure_trusted_path equivalent: every component root-owned and
      # not group/other-writable.
      local component=""
      local current="/"
      local owner="" mode=""
      local remainder="${resolved#/}"
      while [[ -n "$remainder" ]]; do
        if [[ "$remainder" == */* ]]; then
          component="${remainder%%/*}"
          remainder="${remainder#*/}"
        else
          component="$remainder"
          remainder=""
        fi
        [[ -n "$component" ]] || continue
        current="${current%/}/${component}"
        # Ask GNU stat (-c) first: on Linux `stat -f` means "filesystem
        # status" and succeeds with an unrelated value, so a BSD-first probe
        # would read garbage there instead of falling through.  macOS rejects
        # -c and falls through to the BSD form.
        owner="$(stat -c '%u' "$current" 2>/dev/null || stat -f '%u' "$current" 2>/dev/null)" || return 1
        [[ "$owner" == "0" ]] || return 1
        mode="$(stat -c '%a' "$current" 2>/dev/null || stat -f '%Lp' "$current" 2>/dev/null)" || return 1
        [[ "$mode" =~ ^[0-7]{3,4}$ ]] || return 1
        if (( (8#$mode & 8#22) == 0 )); then
          continue
        fi
        return 1
      done
    fi
    return 0
  }

  trusted_nginx=""
  for candidate in /usr/sbin/nginx /usr/bin/nginx /sbin/nginx /bin/nginx \
    /usr/local/sbin/nginx /usr/local/bin/nginx /opt/homebrew/sbin/nginx \
    /opt/homebrew/bin/nginx; do
    if [[ -x "$candidate" ]] && candidate_is_usable "$candidate"; then
      trusted_nginx="$candidate"
      break
    fi
  done
  if [[ -z "$trusted_nginx" ]]; then
    rm -f "$stderr_file" "$stdout_file"
    rm -rf "$shim_dir"
    _PYTHON3_HIDDEN_SKIPPED=1
    skip "python3 hidden — no nginx candidate passes install.sh's trust checks"
    return 0
  fi

  SKIP_ROOT_CHECK=1 NGINX_BIN="$trusted_nginx" PATH="$restricted_path" \
    bash "$INSTALL_SCRIPT" "$@" >"$stdout_file" 2>"$stderr_file" || true

  _LAST_STDOUT="$(cat "$stdout_file")"
  _LAST_STDERR="$(cat "$stderr_file")"
  rm -f "$stderr_file" "$stdout_file"
  rm -rf "$shim_dir"
  return 0
}

echo "$SEPARATOR_LINE" >&2
echo " Integration Tests: install.sh error message format (Property 9)" >&2
echo " Validates: Requirements 12.4" >&2
echo "$SEPARATOR_LINE" >&2
echo ""

# -----------------------------------------------------------------------
# Test 1: nginx not found (hide nginx from PATH)
# -----------------------------------------------------------------------
echo "Test 1: nginx not found"
run_hiding_nginx "nginx not found"
echo ""

# -----------------------------------------------------------------------
# Test 1b: hostile PATH and writable symlink are rejected before execution
# -----------------------------------------------------------------------
echo "Test 1b: hostile PATH and writable nginx symlink"
run_hostile_path_guard
echo ""

# -----------------------------------------------------------------------
# Test 2: Root check failure (non-root without SKIP_ROOT_CHECK)
# -----------------------------------------------------------------------
echo "Test 2: Root check failure"
if [[ "$EUID" -ne 0 ]]; then
  # We are not root, so unsetting SKIP_ROOT_CHECK should trigger the error
  STDERR_FILE="$(mktemp)"
  SKIP_ROOT_CHECK=0 bash "$INSTALL_SCRIPT" 2>"$STDERR_FILE" >/dev/null || true
  STDERR_CONTENT="$(cat "$STDERR_FILE")"
  rm -f "$STDERR_FILE"

  if [[ -z "$STDERR_CONTENT" ]]; then
    fail "root check — no stderr output"
  else
    if assert_has_error_format "$STDERR_CONTENT"; then
      pass "root check — [ERROR] format present"
    else
      fail "root check — missing [ERROR] format"
    fi
    if assert_has_suggest_format "$STDERR_CONTENT"; then
      pass "root check — [SUGGEST] format present"
    else
      fail "root check — missing [SUGGEST] format"
    fi
  fi
else
  skip "root check — running as root, cannot trigger this error"
fi
echo ""

# -----------------------------------------------------------------------
# Test 3: --json flag produces valid JSON on error (nginx not found)
# -----------------------------------------------------------------------
echo "Test 3: --json flag produces valid JSON on error" >&2
run_hiding_nginx "--json error" --json

JSON_OUT="$_LAST_STDOUT"

# The install script prints a banner to stdout before the JSON line.
# Extract only the JSON line (starts with '{').
JSON_LINE=""
if [[ -n "$JSON_OUT" ]]; then
  JSON_LINE="$(echo "$JSON_OUT" | grep '^{' | tail -1)"
fi

# stdout should contain valid JSON with success=false
if [[ -n "$JSON_LINE" ]]; then
  # Validate JSON structure using python3 if available, otherwise basic check
  if command -v python3 >/dev/null 2>&1; then
    if echo "$JSON_LINE" | python3 -c "
import json, sys
data = json.load(sys.stdin)
assert data.get('success') is False, 'success should be false'
assert 'error' in data, 'error field missing'
assert data['error'] is not None, 'error should not be null'
assert 'category' in data['error'], 'error.category missing'
assert 'message' in data['error'], 'error.message missing'
assert isinstance(data.get('suggestions', []), list), 'suggestions should be a list'
" 2>/dev/null; then
      pass "--json error: stdout is valid JSON with expected schema"
    else
      fail "--json error: stdout JSON validation failed" \
           "json line: $(echo "$JSON_LINE" | head -1)"
    fi
  else
    # Fallback: basic string checks
    if echo "$JSON_LINE" | grep -q '"success":false'; then
      pass "--json error: stdout contains success:false (basic check)"
    else
      fail "--json error: stdout missing success:false" \
           "json line: $(echo "$JSON_LINE" | head -1)"
    fi
  fi
else
  fail "--json error: no JSON line found in stdout (expected line starting with '{')"
fi
echo ""

# -----------------------------------------------------------------------
# Test 4: hiding python3 still produces exactly one JSON error document
# -----------------------------------------------------------------------
echo "Test 4: --json with python3 hidden produces one config error" >&2

# install.sh resolves tools from a fixed trusted path, so a PATH-only hide
# cannot remove a python3 that lives in /usr/bin.  When a trusted path holds
# python3, test the resolver's missing-python branch directly; otherwise keep
# the full-installer assertion.
trusted_path="$(sed -n 's/^readonly TRUSTED_COMMAND_PATH="\(.*\)"$/\1/p' "$INSTALL_SCRIPT" | head -1)"
trusted_python_present=0
_old_ifs="$IFS"
IFS=':'
for _dir in $trusted_path; do
  if [[ -x "$_dir/python3" ]]; then
    trusted_python_present=1
  fi
done
IFS="$_old_ifs"

if [[ "$trusted_python_present" -eq 1 ]]; then
  functions_file="$(mktemp)"
  marker_line="$(grep -n '^# When --json is set, save original stdout' "$INSTALL_SCRIPT" | head -1 | cut -d: -f1)"
  head -n $((marker_line - 1)) "$INSTALL_SCRIPT" > "$functions_file"
  direct_out="$(bash -c '
    set -uo pipefail
    source "$1"
    set +e
    PYTHON3_BIN=""
    DOWNLOAD_URL_OVERRIDE=""
    resolve_download_info "asset" "glibc" "x86_64" "1.30.7" "main" "" ""
    rc=$?
    printf "%s\n" "$rc" "${_json_error_category:-}" "${_json_error_message:-}"
  ' _ "$functions_file")"
  rm -f "$functions_file"
  direct_rc="$(printf '%s\n' "$direct_out" | sed -n '7p')"
  direct_cat="$(printf '%s\n' "$direct_out" | sed -n '8p')"
  direct_msg="$(printf '%s\n' "$direct_out" | sed -n '9p')"
  if [[ "$direct_rc" = "1" && "$direct_cat" = "config" \
        && "$direct_msg" = "python3 is required by the installer but was not found." ]]; then
    pass "python3 missing branch returns config with the stable message (tested directly: a trusted path holds python3)"
  else
    fail "python3 missing branch returns config with the stable message" \
         "rc=$direct_rc category=$direct_cat message=$direct_msg"
  fi
else
  run_hiding_python3_with_fake_nginx "python3 hidden" --json

  if [[ "$_PYTHON3_HIDDEN_SKIPPED" -ne 1 ]]; then
    JSON_OUT="$_LAST_STDOUT"
    JSON_LINES="$(printf '%s\n' "$JSON_OUT" | grep '^{' || true)"
    JSON_LINE_COUNT="$(printf '%s\n' "$JSON_LINES" | sed '/^$/d' | wc -l | tr -d ' ')"

    if [[ "$JSON_LINE_COUNT" = "1" ]]; then
      pass "python3 hidden — stdout contains exactly one JSON document"
    else
      fail "python3 hidden — expected exactly one JSON document" \
           "stdout: $(printf '%s' "$JSON_OUT" | tr '\n' ' ' | head -c 240)"
    fi

    JSON_LINE="$(printf '%s\n' "$JSON_LINES" | tail -1)"
    if [[ -z "$JSON_LINE" ]]; then
      fail "python3 hidden — no JSON line found in stdout"
    elif ! command -v python3 >/dev/null 2>&1; then
      skip "python3 hidden — JSON schema validation skipped (python3 unavailable)"
    elif echo "$JSON_LINE" | python3 -c "
import json, sys
data = json.load(sys.stdin)
assert data.get('success') is False, 'success should be false'
assert (data.get('error') or {}).get('category') == 'config', 'error.category should be config'
assert (data.get('error') or {}).get('message') == 'python3 is required by the installer but was not found.', 'error.message should identify missing python3'
" 2>/dev/null; then
        pass "python3 hidden — JSON error category and exact message remain stable"
    else
      fail "python3 hidden — JSON error category validation failed" \
           "json line: $(echo "$JSON_LINE" | head -1)"
    fi
  fi
fi
echo ""

# -----------------------------------------------------------------------
# Test 5: Static analysis — every exit 1 preceded by emit_error/die_with_error
# -----------------------------------------------------------------------
echo "Test 5: Static analysis — exit 1 paths use structured error helpers" >&2

# Strategy: find all lines with 'exit 1' in install.sh, excluding:
#   - Lines inside awk/sed/python heredocs (between <<'...' and the delimiter)
#   - The die_with_error function definition itself
#   - Function definitions of helpers (emit_error, emit_suggest, etc.)
# For each remaining exit 1, verify the surrounding context includes
# emit_error or die_with_error.

STATIC_PASS=0
STATIC_FAIL=0

# We use a python3 script for reliable multi-line analysis if available,
# otherwise fall back to a simpler grep-based approach.
if command -v python3 > /dev/null 2>&1; then
  ANALYZE_SCRIPT="$(dirname "${BASH_SOURCE[0]}")/analyze_exit1_paths.py"
  STATIC_RESULT="$(python3 "$ANALYZE_SCRIPT" "$INSTALL_SCRIPT")"

  while IFS= read -r result_line; do
    if [[ "$result_line" == PASS:* ]]; then
      pass "${result_line#PASS: }"
      STATIC_PASS=$((STATIC_PASS + 1))
    elif [[ "$result_line" == FAIL:* ]]; then
      fail "${result_line#FAIL: }"
      STATIC_FAIL=$((STATIC_FAIL + 1))
    fi
  done <<< "$STATIC_RESULT"

  if [[ "$STATIC_FAIL" -eq 0 && "$STATIC_PASS" -eq 0 ]]; then
    # No output means no issues found
    pass "static analysis — all exit 1 paths use structured error helpers"
  fi
else
  # Fallback: simple grep-based check
  # Find exit 1 lines and check if nearby lines have emit_error or die_with_error
  EXIT_LINES="$(grep -n 'exit 1' "$INSTALL_SCRIPT" | grep -Ev '^[0-9]+:[[:space:]]*#' || true)"
  ALL_OK=1
  while IFS= read -r eline; do
    [[ -z "$eline" ]] && continue
    EXIT_LINE_NUM="$(echo "$eline" | cut -d: -f1)"
    # Check 10 lines before for emit_error or die_with_error
    START=$((EXIT_LINE_NUM - 10))
    [[ "$START" -lt 1 ]] && START=1
    CONTEXT="$(sed -n "${START},${EXIT_LINE_NUM}p" "$INSTALL_SCRIPT")"
    if echo "$CONTEXT" | grep -qE '(emit_error|die_with_error)'; then
      continue
    fi
    # Check if inside awk block or function definition
    if echo "$CONTEXT" | grep -qE "(awk |die_with_error\s*\(\)|emit_error\s*\(\)|semver_lt\s*\(\)|sha256_file\s*\(\))"; then
      continue
    fi
    fail "static analysis — line $EXIT_LINE_NUM: exit 1 without structured error"
    ALL_OK=0
  done <<< "$EXIT_LINES"

  if [[ "$ALL_OK" -eq 1 ]]; then
    pass "static analysis — all exit 1 paths use structured error helpers (grep fallback)"
  fi
fi
echo ""

# -----------------------------------------------------------------------
# Summary
# -----------------------------------------------------------------------
echo "$SEPARATOR_LINE"
echo " Results: $PASS_COUNT passed, $FAIL_COUNT failed, $SKIP_COUNT skipped"
echo "$SEPARATOR_LINE"

if [[ "$FAIL_COUNT" -gt 0 ]]; then
  exit 1
fi

exit 0
