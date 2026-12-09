#!/usr/bin/env bash
# Shared representation assertions for operator lifecycle qualification.
#
# A required Markdown request that returns HTML must fail the scenario. HTTP
# 200 alone is never a pass. Callers must treat a non-zero return as a failed
# qualification result.
#
# macOS bash 3.2 compatible: no mapfile, no associative arrays required.
# shellcheck shell=bash

assert_content_type() {
    local label="$1"
    local url="$2"
    local accept="$3"
    local want_ct="$4"
    local headers body_file status_line content_type
    local curl_bin="${CURL_BIN:-curl}"

    body_file="$(mktemp "${TMPDIR:-/tmp}/md-assert.XXXXXX")"
    headers="$("${curl_bin}" -sS -D - -o "${body_file}" -H "Accept: ${accept}" "${url}" || true)"
    status_line="$(printf '%s\n' "${headers}" | tr -d '\r' | head -n 1)"
    content_type="$(printf '%s\n' "${headers}" | tr -d '\r' | awk 'BEGIN{IGNORECASE=1} /^Content-Type:/{sub(/^Content-Type:[[:space:]]*/,""); print; exit}')"

    printf 'assert_content_type label=%s status=%s content_type=%s want=%s\n' \
        "${label}" "${status_line}" "${content_type}" "${want_ct}" >&2

    case "${status_line}" in
        HTTP/*" 200"*)
            ;;
        *)
            rm -f "${body_file}"
            printf 'ASSERT FAIL: %s expected HTTP 200, got %s\n' "${label}" "${status_line}" >&2
            return 1
            ;;
    esac

    case "$(printf '%s' "${content_type}" | tr '[:upper:]' '[:lower:]')" in
        ${want_ct}*)
            rm -f "${body_file}"
            return 0
            ;;
        *)
            rm -f "${body_file}"
            printf 'ASSERT FAIL: %s expected Content-Type starting with %s, got %s\n' \
                "${label}" "${want_ct}" "${content_type}" >&2
            return 1
            ;;
    esac
}

assert_markdown_representation() {
    local label="$1"
    local url="$2"
    assert_content_type "${label}" "${url}" "text/markdown" "text/markdown"
    return $?
}

assert_html_representation() {
    local label="$1"
    local url="$2"
    assert_content_type "${label}" "${url}" "text/html" "text/html"
    return $?
}

# Fail closed when a required Markdown request receives HTML.
# Used by the negative regression test and by lifecycle runners.
markdown_must_not_be_html() {
    local label="$1"
    local url="$2"
    local headers content_type
    local curl_bin="${CURL_BIN:-curl}"

    headers="$("${curl_bin}" -sS -D - -o /dev/null -H "Accept: text/markdown" "${url}" || true)"
    content_type="$(printf '%s\n' "${headers}" | tr -d '\r' | awk 'BEGIN{IGNORECASE=1} /^Content-Type:/{sub(/^Content-Type:[[:space:]]*/,""); print; exit}')"
    case "$(printf '%s' "${content_type}" | tr '[:upper:]' '[:lower:]')" in
        text/html*)
            printf 'ASSERT FAIL: %s required Markdown request returned HTML (%s)\n' \
                "${label}" "${content_type}" >&2
            return 1
            ;;
        text/markdown*)
            return 0
            ;;
        *)
            printf 'ASSERT FAIL: %s unexpected Content-Type %s\n' \
                "${label}" "${content_type}" >&2
            return 1
            ;;
    esac
}
