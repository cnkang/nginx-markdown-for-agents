#!/usr/bin/env bash
# Negative regression: HTML for a required Markdown request cannot pass.
#
# Reproduces the Debian 12 amd64 Week 3 false-green shape: the lifecycle
# script observed text/html for Accept: text/markdown and still exited zero.
# This test proves the shared assertion rejects that outcome.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../../.." && pwd)"
# shellcheck source=../lib/assert_representation.sh
source "${ROOT}/tools/release/lifecycle/lib/assert_representation.sh"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/md-assert-test.XXXXXX")"
trap 'rm -rf "${TMP}"' EXIT

install_fake_curl() {
    local content_type="$1"
    # Write the desired Content-Type into a sidecar the fake curl reads.
    printf '%s\n' "${content_type}" >"${TMP}/content-type"
    cat >"${TMP}/curl" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
ct_file="$(dirname "$0")/content-type"
ct="$(cat "${ct_file}")"
out="/dev/null"
dump=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -o)
      out="$2"
      shift 2
      ;;
    -D)
      dump="$2"
      shift 2
      ;;
    -H)
      shift 2
      ;;
    -sS|-s|-S)
      shift
      ;;
    *)
      shift
      ;;
  esac
done
headers="$(printf 'HTTP/1.1 200 OK\r\nServer: nginx/1.30.7\r\nContent-Type: %s\r\nContent-Length: 20\r\nConnection: keep-alive\r\n\r\n' "${ct}")"
if [[ "${dump}" == "-" ]]; then
  printf '%s' "${headers}"
elif [[ -n "${dump}" ]]; then
  printf '%s' "${headers}" >"${dump}"
fi
printf 'body' >"${out}"
exit 0
EOF
    chmod +x "${TMP}/curl"
    return 0
}

export CURL_BIN="${TMP}/curl"
failures=0

install_fake_curl "text/html"
if assert_markdown_representation "deb12-false-green" "http://127.0.0.1/"; then
    echo "FAIL: HTML response was accepted as Markdown" >&2
    failures=$((failures + 1))
else
    echo "PASS: HTML response rejected for required Markdown request"
fi

if markdown_must_not_be_html "deb12-false-green-helper" "http://127.0.0.1/"; then
    echo "FAIL: markdown_must_not_be_html accepted HTML" >&2
    failures=$((failures + 1))
else
    echo "PASS: markdown_must_not_be_html rejected HTML"
fi

install_fake_curl "text/markdown; charset=utf-8"
if assert_markdown_representation "positive-markdown" "http://127.0.0.1/"; then
    echo "PASS: Markdown response accepted"
else
    echo "FAIL: Markdown response was rejected" >&2
    failures=$((failures + 1))
fi

if [[ "${failures}" -ne 0 ]]; then
    echo "test_markdown_assertion_fail_closed: ${failures} failure(s)" >&2
    exit 1
fi
echo "test_markdown_assertion_fail_closed: all cases passed"
exit 0
