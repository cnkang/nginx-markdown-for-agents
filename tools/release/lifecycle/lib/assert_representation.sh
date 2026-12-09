#!/usr/bin/env bash
# Shared representation assertions for operator lifecycle qualification.
#
# A required Markdown request that returns HTML must fail the scenario. HTTP
# 200 alone is never a pass: the transport must complete, the status must be
# exactly 200, the media type must match exactly (parameters allowed), and the
# body must look like the representation the media type claims. Callers must
# treat a non-zero return as a failed qualification result.
#
# macOS bash 3.2 compatible: no mapfile, no associative arrays required.
# shellcheck shell=bash

# Bounded so a hung or half-open server fails the scenario instead of the run.
CURL_CONNECT_TIMEOUT="${CURL_CONNECT_TIMEOUT:-5}"
CURL_MAX_TIME="${CURL_MAX_TIME:-30}"

# Return the media type of the first Content-Type header: lowercase, no
# parameters, no optional whitespace. An empty value means the header is absent.
media_type_of_headers() {
    local headers="$1"
    local raw
    raw="$(printf '%s\n' "${headers}" | tr -d '\r' | awk '
        BEGIN { IGNORECASE = 1 }
        /^Content-Type:/ {
            sub(/^[^:]*:[[:space:]]*/, "")
            print
            exit
        }
    ')"
    raw="${raw%%;*}"
    printf '%s' "${raw}" | tr -d '[:space:]' | tr '[:upper:]' '[:lower:]'
    return 0
}

# True when the response body begins like an HTML document.
body_looks_like_html() {
    local body_file="$1"
    local head
    head="$(head -c 512 "${body_file}" 2>/dev/null | tr '[:upper:]' '[:lower:]' | tr -d '\r\n')"
    head="${head#$'\xef\xbb\xbf'}"
    head="${head#"${head%%[![:space:]]*}"}"
    case "${head}" in
        '<!doctype html'*|'<html'*) return 0 ;;
        *) return 1 ;;
    esac
}

# assert_representation LABEL URL ACCEPT WANT_TYPE BODY_KIND
#
# BODY_KIND is markdown, html, or any.  markdown rejects an HTML body; html
# requires an HTML body.  Every failure prints one ASSERT FAIL line and returns
# 1 so the caller records a failed qualification.
assert_representation() {
    local label="$1"
    local url="$2"
    local accept="$3"
    local want_type="$4"
    local body_kind="$5"
    local curl_bin="${CURL_BIN:-curl}"
    local body_file headers_file error_file rc status_code media problem=""

    body_file="$(mktemp "${TMPDIR:-/tmp}/md-assert.XXXXXX")" || {
        printf 'ASSERT FAIL: %s cannot create a temporary file\n' "${label}" >&2
        return 1
    }
    headers_file="${body_file}.headers"
    error_file="${body_file}.err"

    rc=0
    "${curl_bin}" --silent --show-error \
        --connect-timeout "${CURL_CONNECT_TIMEOUT}" \
        --max-time "${CURL_MAX_TIME}" \
        --dump-header "${headers_file}" --output "${body_file}" \
        -H "Accept: ${accept}" "${url}" 2>"${error_file}" || rc=$?

    status_code=""
    media=""
    if [[ "${rc}" -ne 0 ]]; then
        problem="transport failed (curl exit ${rc}): $(tr '\n' ' ' <"${error_file}" | cut -c1-200)"
    else
        status_code="$(head -n 1 "${headers_file}" | tr -d '\r' | awk '{print $2}')"
        media="$(media_type_of_headers "$(cat "${headers_file}")")"
        if [[ "${status_code}" != "200" ]]; then
            problem="expected HTTP 200, got ${status_code:-<none>}"
        elif [[ "${media}" != "${want_type}" ]]; then
            problem="expected Content-Type ${want_type}, got ${media:-<none>}"
        elif [[ ! -s "${body_file}" ]]; then
            problem="empty response body"
        elif [[ "${body_kind}" == "markdown" ]] && body_looks_like_html "${body_file}"; then
            problem="Markdown Content-Type carried an HTML body"
        elif [[ "${body_kind}" == "html" ]] && ! body_looks_like_html "${body_file}"; then
            problem="HTML Content-Type did not carry an HTML body"
        fi
    fi

    printf 'assert label=%s status=%s content_type=%s want=%s kind=%s\n' \
        "${label}" "${status_code}" "${media}" "${want_type}" "${body_kind}" >&2
    rm -f "${body_file}" "${headers_file}" "${error_file}"
    if [[ -n "${problem}" ]]; then
        printf 'ASSERT FAIL: %s %s\n' "${label}" "${problem}" >&2
        return 1
    fi
    return 0
}

assert_markdown_representation() {
    local label="$1"
    local url="$2"
    assert_representation "${label}" "${url}" "text/markdown" "text/markdown" "markdown"
    return $?
}

assert_html_representation() {
    local label="$1"
    local url="$2"
    assert_representation "${label}" "${url}" "text/html" "text/html" "html"
    return $?
}

# Fail closed when a required Markdown request does not return Markdown.
# Kept as the named helper the negative regression test drives directly.
markdown_must_not_be_html() {
    local label="$1"
    local url="$2"
    assert_markdown_representation "${label}" "${url}"
    return $?
}
