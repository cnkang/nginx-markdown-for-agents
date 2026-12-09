#!/usr/bin/env bash
# Negative regression: a required representation assertion cannot pass on a
# wrong transport result, status, media type, or body.
#
# Reproduces the Debian 12 amd64 Week 3 false-green shape: the lifecycle script
# observed text/html for Accept: text/markdown and still exited zero. This test
# drives the shared assertion through a fake curl so every failure mode is
# exercised without a running server.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../../.." && pwd)"
# shellcheck source=../lib/assert_representation.sh
source "${ROOT}/tools/release/lifecycle/lib/assert_representation.sh"
# shellcheck source=../lib/package_helpers.sh
source "${ROOT}/tools/release/lifecycle/lib/package_helpers.sh"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/md-assert-test.XXXXXX")"
trap 'rm -rf "${TMP}"' EXIT

cat >"${TMP}/curl" <<'EOF'
#!/usr/bin/env bash
# Minimal curl stand-in. Reads the scenario from files beside this script.
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
out=""
dump=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --dump-header) dump="$2"; shift 2 ;;
        --output) out="$2"; shift 2 ;;
        --connect-timeout|--max-time) shift 2 ;;
        -H) shift 2 ;;
        --silent|--show-error) shift ;;
        *) shift ;;
    esac
done
rc=0
[[ -f "${here}/exit" ]] && rc="$(cat "${here}/exit")"
[[ -f "${here}/stderr" ]] && cat "${here}/stderr" >&2
status="200 OK"
[[ -f "${here}/status" ]] && status="$(cat "${here}/status")"
content_type="text/markdown"
[[ -f "${here}/content-type" ]] && content_type="$(cat "${here}/content-type")"
if [[ -n "${dump}" ]]; then
    printf 'HTTP/1.1 %s\r\nServer: nginx/1.30.7\r\n' "${status}" >"${dump}"
    if [[ -n "${content_type}" ]]; then
        printf 'Content-Type: %s\r\n' "${content_type}" >>"${dump}"
    fi
    printf '\r\n' >>"${dump}"
fi
if [[ -n "${out}" ]]; then
    if [[ -f "${here}/body" ]]; then
        cp "${here}/body" "${out}"
    elif [[ "${rc}" -eq 0 ]]; then
        printf 'body' >"${out}"
    fi
fi
exit "${rc}"
EOF
chmod +x "${TMP}/curl"
export CURL_BIN="${TMP}/curl"

reset_scenario() {
    rm -f "${TMP}/status" "${TMP}/content-type" "${TMP}/body" "${TMP}/exit" "${TMP}/stderr"
    return 0
}

html_body() {
    printf '<!doctype html>\n<html><body><h1>Hello</h1></body></html>\n' >"${TMP}/body"
    return 0
}

failures=0
expect_fail() {
    local label="$1"
    shift
    if "$@"; then
        echo "FAIL: ${label} was accepted" >&2
        failures=$((failures + 1))
    else
        echo "PASS: ${label} rejected"
    fi
    return 0
}

expect_pass() {
    local label="$1"
    shift
    if "$@"; then
        echo "PASS: ${label} accepted"
    else
        echo "FAIL: ${label} was rejected" >&2
        failures=$((failures + 1))
    fi
    return 0
}

# 1. The historical false green: HTML served for a required Markdown request.
reset_scenario
printf 'text/html' >"${TMP}/content-type"
html_body
expect_fail "HTML representation for Markdown request" \
    assert_markdown_representation "deb12-false-green" "http://127.0.0.1/"
expect_fail "markdown_must_not_be_html on HTML response" \
    markdown_must_not_be_html "deb12-helper" "http://127.0.0.1/"

# 2. Markdown Content-Type carrying an HTML body.
reset_scenario
printf 'text/markdown' >"${TMP}/content-type"
html_body
expect_fail "Markdown Content-Type with HTML body" \
    assert_markdown_representation "html-body" "http://127.0.0.1/"

# 3. Empty body.
reset_scenario
printf 'text/markdown' >"${TMP}/content-type"
: >"${TMP}/body"
expect_fail "empty Markdown body" \
    assert_markdown_representation "empty-body" "http://127.0.0.1/"

# 4. Media type lookalikes.
for lookalike in "text/markdownx" "text/markdown-extra" "text/plain" "application/markdown"; do
    reset_scenario
    printf '%s' "${lookalike}" >"${TMP}/content-type"
    expect_fail "Content-Type ${lookalike}" \
        assert_markdown_representation "lookalike" "http://127.0.0.1/"
done

# 5. Transport failure.
reset_scenario
printf '7' >"${TMP}/exit"
printf 'curl: (7) Failed to connect\n' >"${TMP}/stderr"
expect_fail "transport failure" \
    assert_markdown_representation "transport" "http://127.0.0.1/"

# 6. Unexpected status.
reset_scenario
printf '503 Service Unavailable' >"${TMP}/status"
expect_fail "HTTP 503" \
    assert_markdown_representation "status" "http://127.0.0.1/"

# 7. Missing Content-Type.
reset_scenario
printf '' >"${TMP}/content-type"
expect_fail "missing Content-Type" \
    assert_markdown_representation "no-content-type" "http://127.0.0.1/"

# 8. Positive: Markdown with a valid parameter.
reset_scenario
printf 'text/markdown; charset=utf-8' >"${TMP}/content-type"
printf '# Title\n\nBody\n' >"${TMP}/body"
expect_pass "Markdown with charset parameter" \
    assert_markdown_representation "positive-markdown" "http://127.0.0.1/"

# 9. Positive: HTML with a valid parameter and an HTML body.
reset_scenario
printf 'text/html; charset=utf-8' >"${TMP}/content-type"
html_body
expect_pass "HTML with charset parameter" \
    assert_html_representation "positive-html" "http://127.0.0.1/"

# 10. HTML Content-Type with a non-HTML body.
reset_scenario
printf 'text/html' >"${TMP}/content-type"
printf 'not markup at all\n' >"${TMP}/body"
expect_fail "HTML Content-Type with plain body" \
    assert_html_representation "html-plain-body" "http://127.0.0.1/"

# 11. Scenario aggregation must fail the driver when a required check fails.
reset_scenario
printf 'text/markdown' >"${TMP}/content-type"
printf '# ok\n' >"${TMP}/body"
assert_markdown_representation "aggregate-clean" "http://127.0.0.1/" \
    || lifecycle_fail "should not happen"
if lifecycle_ok; then
    echo "PASS: clean scenario reports success"
else
    echo "FAIL: clean scenario reported failure" >&2
    failures=$((failures + 1))
fi

reset_scenario
printf 'text/html' >"${TMP}/content-type"
html_body
assert_markdown_representation "aggregate-fail" "http://127.0.0.1/" \
    || lifecycle_fail "required Markdown representation"
if lifecycle_ok; then
    echo "FAIL: failed scenario still reported success" >&2
    failures=$((failures + 1))
else
    echo "PASS: failed scenario reports failure"
fi
if [[ "${LIFECYCLE_FAILURES}" -ne 1 ]]; then
    echo "FAIL: expected exactly one recorded failure, got ${LIFECYCLE_FAILURES}" >&2
    failures=$((failures + 1))
fi

if [[ "${failures}" -ne 0 ]]; then
    echo "test_markdown_assertion_fail_closed: ${failures} failure(s)" >&2
    exit 1
fi
echo "test_markdown_assertion_fail_closed: all cases passed"
exit 0
