#!/bin/bash
# Regression test: the embedded release-info resolver must carry release and
# dist-index metadata through files, not through the process environment.
#
# A GitHub release response grows with the asset count, and one environment
# variable is capped at MAX_ARG_STRLEN (128 KiB on Linux) while the total
# environment is capped at ARG_MAX (1 MiB on macOS).  The v1.0.0-rc.1 release
# metadata crossed the Linux cap and the installer failed with
# "Argument list too long".  This test drives resolve_download_info with a
# payload larger than both caps and checks the six-line contract, the resolved
# identity, and temporary-file cleanup.
#
# Usage: bash tools/tests/test_install_metadata_transport.sh
# Exit 0 if all tests pass, exit 1 if any fail.
# Compatible with bash 3.2+ on macOS and Linux.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
INSTALL_SCRIPT="$REPO_ROOT/tools/install.sh"

PASS_COUNT=0
FAIL_COUNT=0

MAIN_FLOW_MARKER='^# When --json is set, save original stdout'
PYTHON3_BIN="$(command -v python3)"
if [[ ! -x "$PYTHON3_BIN" ]]; then
    printf 'FAIL: python3 is required\n' >&2
    exit 2
fi

WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/install-metadata.XXXXXX")" || {
    printf 'FAIL: cannot create a scratch directory\n' >&2
    exit 1
}
TMP_ROOT="$WORK_DIR/tmp"
mkdir -p "$TMP_ROOT"
FUNCTIONS_FILE="$WORK_DIR/functions.sh"
FIXTURE_DIR="$WORK_DIR/fixtures"
mkdir -p "$FIXTURE_DIR"
trap 'rm -rf "$WORK_DIR"' EXIT

# pass records a passing assertion.
pass() {
    local msg="$1"
    PASS_COUNT=$((PASS_COUNT + 1))
    printf '  PASS: %s\n' "$msg"
    return 0
}

# fail records a failing assertion and prints the detail to stderr.
fail() {
    local msg="$1"
    local detail="${2:-}"
    FAIL_COUNT=$((FAIL_COUNT + 1))
    printf '  FAIL: %s\n' "$msg" >&2
    if [[ -n "$detail" ]]; then
        printf '        Detail: %s\n' "$detail" >&2
    fi
    return 0
}

# skip records an assertion that cannot run in this environment.
skip() {
    local msg="$1"
    printf '  SKIP: %s\n' "$msg"
    return 0
}

# build_functions materializes the installer function block without the main
# execution flow.
build_functions() {
    local marker_line
    marker_line="$(grep -n "$MAIN_FLOW_MARKER" "$INSTALL_SCRIPT" | head -1 | cut -d: -f1)"
    if [[ -z "$marker_line" ]]; then
        printf 'FAIL: main-flow marker not found in install.sh\n' >&2
        return 1
    fi
    head -n $((marker_line - 1)) "$INSTALL_SCRIPT" > "$FUNCTIONS_FILE"
    return 0
}

# write_fixtures generates the release and dist-index payloads.  The release
# payload is deliberately larger than the macOS ARG_MAX and the Linux
# MAX_ARG_STRLEN so the pre-fix environment transport cannot execute.
write_fixtures() {
    "$PYTHON3_BIN" - "$FIXTURE_DIR" <<'PY'
import json
import os
import sys

out = sys.argv[1]
tag = "v1.0.0-rc.2"
asset = "ngx_http_markdown_filter_module-1.30.7-glibc-x86_64.tar.gz"
digest = "1" * 64

assets = [
    {
        "name": asset,
        "browser_download_url": (
            "https://github.com/cnkang/nginx-markdown-for-agents/releases/"
            "download/%s/%s" % (tag, asset)
        ),
        "digest": "sha256:" + digest,
        "size": 1048576,
    },
    {
        "name": "SHA256SUMS",
        "browser_download_url": (
            "https://github.com/cnkang/nginx-markdown-for-agents/releases/"
            "download/%s/SHA256SUMS" % tag
        ),
    },
    {
        "name": "SHA256SUMS.asc",
        "browser_download_url": (
            "https://github.com/cnkang/nginx-markdown-for-agents/releases/"
            "download/%s/SHA256SUMS.asc" % tag
        ),
    },
]
# Filler assets model a release with many packages.  Each entry carries the
# same field shape as a real GitHub asset record.
for index in range(8000):
    name = "filler-artifact-%03d-glibc-x86_64.tar.gz" % index
    assets.append({
        "name": name,
        "browser_download_url": (
            "https://github.com/cnkang/nginx-markdown-for-agents/releases/"
            "download/%s/%s" % (tag, name)
        ),
        "digest": "sha256:" + ("%064x" % index),
        "size": 1048576 + index,
        "content_type": "application/gzip",
        "state": "uploaded",
        "label": "",
    })

release = {"tag_name": tag, "name": tag, "assets": assets}
release_path = os.path.join(out, "release-large.json")
with open(release_path, "w", encoding="utf-8") as handle:
    json.dump(release, handle)

dist = []
for index in range(2000):
    dist.append({
        "name": "filler-%04d" % index,
        "type": "dir",
        "path": "dist/filler-%04d" % index,
        "sha": "0" * 40,
    })
dist.append({"name": "1.29.9-glibc-x86_64", "type": "dir",
             "path": "dist/1.29.9-glibc-x86_64", "sha": "0" * 40})
dist.append({"name": "1.30.7-glibc-x86_64", "type": "dir",
             "path": "dist/1.30.7-glibc-x86_64", "sha": "0" * 40})
dist_path = os.path.join(out, "dist-large.json")
with open(dist_path, "w", encoding="utf-8") as handle:
    json.dump(dist, handle)

with open(os.path.join(out, "release-malformed.json"), "w", encoding="utf-8") as handle:
    handle.write("{not json")

small = {"tag_name": tag, "assets": [{
    "name": "ngx_http_markdown_filter_module-1.24.0-glibc-x86_64.tar.gz",
    "browser_download_url": "https://example.invalid/other.tar.gz",
    "digest": "sha256:" + ("2" * 64),
}]}
with open(os.path.join(out, "release-other-asset.json"), "w", encoding="utf-8") as handle:
    json.dump(small, handle)

for name in os.listdir(out):
    print("%s %d" % (name, os.path.getsize(os.path.join(out, name))))
PY
    return $?
}

# run_resolver drives the production resolve_download_info with fixture files.
# Output: the resolver's six lines followed by "rc=<code>".
run_resolver() {
    local release_file="$1"
    local dist_file="$2"
    local output
    output="$(bash -c '
        set -uo pipefail
        source "$1"
        set +e
        PYTHON3_BIN="$5"
        MKTEMP_BIN="${MKTEST_MKTEMP:-$(command -v mktemp)}"
        RM_BIN="$(command -v rm)"
        REPO="cnkang/nginx-markdown-for-agents"
        DOWNLOAD_URL_OVERRIDE=""
        DOWNLOAD_SHA256=""
        TMPDIR="$2"
        export TMPDIR
        release_json=""
        dist_json=""
        if [[ -n "$3" ]]; then release_json="$(cat "$3")"; fi
        if [[ -n "$4" ]]; then dist_json="$(cat "$4")"; fi
        resolve_download_info \
            "ngx_http_markdown_filter_module-1.30.7-glibc-x86_64.tar.gz" \
            "glibc" "x86_64" "1.30.7" "main" "$release_json" "$dist_json"
        rc=$?
        printf "rc=%s\n" "$rc"
        printf "category=%s\n" "${_json_error_category:-}"
        if env | grep -q "^RELEASE_JSON="; then
            printf "env_leak=1\n"
        else
            printf "env_leak=0\n"
        fi
    ' _ "$FUNCTIONS_FILE" "$TMP_ROOT" "$release_file" "$dist_file" "$PYTHON3_BIN")"
    printf '%s\n' "$output"
    return 0
}

printf '\n Integration Tests: install.sh metadata transport\n\n'

if ! build_functions; then
    printf 'FAIL: could not build installer function block\n' >&2
    exit 1
fi
pass "installer function block extracted"

if ! write_fixtures > "$WORK_DIR/fixtures.txt"; then
    printf 'FAIL: could not generate fixtures\n' >&2
    exit 1
fi
pass "fixtures generated"

RELEASE_LARGE="$FIXTURE_DIR/release-large.json"
RELEASE_MALFORMED="$FIXTURE_DIR/release-malformed.json"
RELEASE_OTHER="$FIXTURE_DIR/release-other-asset.json"
DIST_LARGE="$FIXTURE_DIR/dist-large.json"

large_size="$(wc -c < "$RELEASE_LARGE" | tr -d ' ')"
if [[ "$large_size" -gt 2097152 ]]; then
    pass "release fixture exceeds 2 MiB (${large_size} bytes)"
else
    fail "release fixture exceeds 2 MiB" "size=${large_size}"
fi

# -----------------------------------------------------------------------
# Test 1: the legacy environment transport cannot carry this payload.
# This is the precondition that made the published installer fail.
# -----------------------------------------------------------------------
printf 'Test 1: environment transport of the large payload is impossible\n'
legacy_rc=0
if LEGACY_PAYLOAD="$(cat "$RELEASE_LARGE")" bash -c 'true' 2>"$WORK_DIR/legacy.err"; then
    legacy_rc=0
else
    legacy_rc=$?
fi
if [[ "$legacy_rc" -ne 0 ]]; then
    pass "exporting the payload exceeds the platform argument limit (rc=${legacy_rc})"
    if grep -qi "argument list too long" "$WORK_DIR/legacy.err"; then
        pass "the limit reports as 'Argument list too long'"
    else
        skip "platform reported a different limit message"
    fi
else
    skip "platform accepts a 2 MiB environment value; legacy failure not reproducible here"
fi

# -----------------------------------------------------------------------
# Test 2: the fixed resolver resolves identity from the large payload.
# -----------------------------------------------------------------------
printf 'Test 2: large payload resolves the release identity\n'
result="$(run_resolver "$RELEASE_LARGE" "$DIST_LARGE")"
line_count="$(printf '%s\n' "$result" | wc -l | tr -d ' ')"
# Six contract lines plus rc, category, and env_leak.
if [[ "$line_count" -eq 9 ]]; then
    pass "resolver printed six contract lines"
else
    fail "resolver printed six contract lines" "lines=${line_count}"
fi
if printf '%s\n' "$result" | sed -n '7p' | grep -qx 'rc=0'; then
    pass "resolver exited 0"
else
    fail "resolver exited 0" "$(printf '%s\n' "$result" | sed -n '1,10p' | tr '\n' ' ')"
fi
if [[ "$(printf '%s\n' "$result" | sed -n '9p')" == "env_leak=0" ]]; then
    pass "the payload never enters the child environment"
else
    fail "the payload never enters the child environment" "$(printf '%s\n' "$result" | sed -n '9p')"
fi
expected_url="https://github.com/cnkang/nginx-markdown-for-agents/releases/download/v1.0.0-rc.2/ngx_http_markdown_filter_module-1.30.7-glibc-x86_64.tar.gz"
if [[ "$(printf '%s\n' "$result" | sed -n '1p')" == "$expected_url" ]]; then
    pass "download URL comes from the matching asset"
else
    fail "download URL comes from the matching asset" "$(printf '%s\n' "$result" | sed -n '1p')"
fi
if [[ "$(printf '%s\n' "$result" | sed -n '2p')" == "1111111111111111111111111111111111111111111111111111111111111111" ]]; then
    pass "digest prefix is stripped"
else
    fail "digest prefix is stripped" "$(printf '%s\n' "$result" | sed -n '2p')"
fi
versions="$(printf '%s\n' "$result" | sed -n '3p')"
if [[ "$versions" == *"1.30.7"* && "$versions" == *"1.29.9"* ]]; then
    pass "versions merge release assets and the dist index"
else
    fail "versions merge release assets and the dist index" "$versions"
fi
if [[ "$(printf '%s\n' "$result" | sed -n '6p')" == "v1.0.0-rc.2" ]]; then
    pass "release tag is reported"
else
    fail "release tag is reported" "$(printf '%s\n' "$result" | sed -n '6p')"
fi

# -----------------------------------------------------------------------
# Test 3: temporary payload files are removed on the success path.
# -----------------------------------------------------------------------
printf 'Test 3: temporary payload files are cleaned up\n'
leftovers="$(find "$TMP_ROOT" -mindepth 1 -maxdepth 1 | wc -l | tr -d ' ')"
if [[ "$leftovers" -eq 0 ]]; then
    pass "no temporary payload directory remains"
else
    fail "no temporary payload directory remains" "leftovers=${leftovers}"
fi

# -----------------------------------------------------------------------
# Test 4: malformed metadata keeps the six-line contract.
# -----------------------------------------------------------------------
printf 'Test 4: malformed metadata keeps the six-line contract\n'
result="$(run_resolver "$RELEASE_MALFORMED" "")"
line_count="$(printf '%s\n' "$result" | wc -l | tr -d ' ')"
if [[ "$line_count" -eq 9 ]]; then
    pass "malformed metadata still prints six lines"
else
    fail "malformed metadata still prints six lines" "lines=${line_count}"
fi
if [[ "$(printf '%s\n' "$result" | sed -n '1p')" == "" ]]; then
    pass "malformed metadata yields an empty URL"
else
    fail "malformed metadata yields an empty URL" "$(printf '%s\n' "$result" | sed -n '1p')"
fi

# -----------------------------------------------------------------------
# Test 5: an unrelated asset set resolves no download URL.
# -----------------------------------------------------------------------
printf 'Test 5: unrelated asset set resolves no download URL\n'
result="$(run_resolver "$RELEASE_OTHER" "")"
if [[ "$(printf '%s\n' "$result" | sed -n '1p')" == "" ]]; then
    pass "missing asset yields an empty URL"
else
    fail "missing asset yields an empty URL" "$(printf '%s\n' "$result" | sed -n '1p')"
fi
if [[ "$(printf '%s\n' "$result" | sed -n '3p')" == "1.24.0" ]]; then
    pass "available versions report the release's own versions"
else
    fail "available versions report the release's own versions" "$(printf '%s\n' "$result" | sed -n '3p')"
fi

# -----------------------------------------------------------------------
# Test 6: the resolver no longer exports the payload itself.
# -----------------------------------------------------------------------
printf 'Test 6: static wiring\n'
if grep -q 'RELEASE_JSON_FILE=' "$INSTALL_SCRIPT" && \
   grep -q 'DIST_INDEX_JSON_FILE=' "$INSTALL_SCRIPT"; then
    pass "resolver passes payload file paths"
else
    fail "resolver passes payload file paths"
fi
if grep -qE '^[[:space:]]+RELEASE_JSON="\$release_json" \\$' "$INSTALL_SCRIPT"; then
    fail "resolver still exports the raw release payload"
else
    pass "resolver does not export the raw release payload"
fi

# -----------------------------------------------------------------------
# Test 7: a temporary-directory failure reports a filesystem error.
# -----------------------------------------------------------------------
printf 'Test 7: temporary-directory failure is a filesystem error\n'
result="$(MKTEST_MKTEMP=/nonexistent-mktemp run_resolver "$RELEASE_OTHER" "")"
line_count="$(printf '%s\n' "$result" | wc -l | tr -d ' ')"
if [[ "$line_count" -eq 9 ]]; then
    pass "mktemp failure still prints six lines"
else
    fail "mktemp failure still prints six lines" "lines=${line_count}"
fi
if [[ "$(printf '%s\n' "$result" | sed -n '7p')" == "rc=1" ]]; then
    pass "mktemp failure returns non-zero"
else
    fail "mktemp failure returns non-zero" "$(printf '%s\n' "$result" | sed -n '7p')"
fi
if [[ "$(printf '%s\n' "$result" | sed -n '8p')" == "category=filesystem" ]]; then
    pass "mktemp failure reports the filesystem category"
else
    fail "mktemp failure reports the filesystem category" "$(printf '%s\n' "$result" | sed -n '8p')"
fi

# -----------------------------------------------------------------------
# Test 8: an unreadable payload file fails closed inside the parser.
# -----------------------------------------------------------------------
printf 'Test 8: unreadable payload fails closed\n'
RESOLVER_PY="$WORK_DIR/resolver.py"
function_line="$(grep -n '^resolve_download_info()' "$INSTALL_SCRIPT" | head -1 | cut -d: -f1)"
start_line="$(awk -v start="$function_line" 'NR > start && /<<.PY./ { print NR; exit }' "$INSTALL_SCRIPT")"
awk -v start="$((start_line + 1))" 'NR >= start && $0 == "PY" { exit } NR >= start { print }' \
    "$INSTALL_SCRIPT" > "$RESOLVER_PY"
if [[ -s "$RESOLVER_PY" ]] && grep -q '_read_payload' "$RESOLVER_PY" \
    && grep -q 'RELEASE_JSON_FILE' "$RESOLVER_PY"; then
    pass "resolver program extracted from resolve_download_info"
else
    fail "resolver program extracted from resolve_download_info"
fi
read_fail_rc=0
RELEASE_JSON_FILE="$WORK_DIR/absent-release.json" \
    ASSET_NAME="ngx_http_markdown_filter_module-1.30.7-glibc-x86_64.tar.gz" \
    OS_TYPE="glibc" ARCH="x86_64" NGINX_VERSION="1.30.7" \
    REPO_NAME="cnkang/nginx-markdown-for-agents" REF_NAME="main" \
    "$PYTHON3_BIN" "$RESOLVER_PY" >/dev/null 2>"$WORK_DIR/read-fail.err" || read_fail_rc=$?
if [[ "$read_fail_rc" -eq 3 ]]; then
    pass "unreadable payload exits 3 for the filesystem branch"
else
    fail "unreadable payload exits 3 for the filesystem branch" "rc=${read_fail_rc}"
fi
if grep -q "cannot read" "$WORK_DIR/read-fail.err"; then
    pass "unreadable payload names the read failure"
else
    fail "unreadable payload names the read failure" "$(cat "$WORK_DIR/read-fail.err")"
fi

# -----------------------------------------------------------------------
# Test 9: a damaged payload fails closed inside the parser.
# -----------------------------------------------------------------------
printf 'Test 9: damaged payload fails closed\n'
printf '\377\376not-utf8' > "$WORK_DIR/damaged-release.json"
damaged_rc=0
RELEASE_JSON_FILE="$WORK_DIR/damaged-release.json" \
    ASSET_NAME="ngx_http_markdown_filter_module-1.30.7-glibc-x86_64.tar.gz" \
    OS_TYPE="glibc" ARCH="x86_64" NGINX_VERSION="1.30.7" \
    REPO_NAME="cnkang/nginx-markdown-for-agents" REF_NAME="main" \
    "$PYTHON3_BIN" "$RESOLVER_PY" >/dev/null 2>"$WORK_DIR/damaged.err" || damaged_rc=$?
if [[ "$damaged_rc" -eq 3 ]]; then
    pass "damaged payload exits 3 for the filesystem branch"
else
    fail "damaged payload exits 3 for the filesystem branch" "rc=${damaged_rc}"
fi
if grep -q "cannot decode" "$WORK_DIR/damaged.err"; then
    pass "damaged payload names the decode failure"
else
    fail "damaged payload names the decode failure" "$(cat "$WORK_DIR/damaged.err")"
fi

printf '\nSummary: %d passed, %d failed\n' "$PASS_COUNT" "$FAIL_COUNT"
if [[ "$FAIL_COUNT" -gt 0 ]]; then
    exit 1
fi
printf 'PASS: %d test(s) passed.\n' "$PASS_COUNT"
exit 0
