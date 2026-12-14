#!/usr/bin/env bash
# Machine-readable lifecycle result recording.
#
# A qualification driver must never end with only a log line.  Every required
# check is recorded as PASS or FAIL against a stable identifier, and the driver
# emits one JSON result object.  The states are explicit:
#
#   PASS     every required check passed
#   FAIL     at least one required check failed, or the driver aborted
#   BLOCKED  a prerequisite prevented an honest execution (missing artifact,
#            unsupported host architecture, unavailable package revision)
#   NOT_RUN  the target was deliberately not executed
#
# An unexpected shell exit is recorded as FAIL, never as PASS: the EXIT trap
# finalizes whatever was recorded and fails closed.
#
# shellcheck shell=bash

RESULT_SCHEMA_VERSION=1
RESULT_TARGET_ID=""
RESULT_FAMILY=""
RESULT_IMAGE=""
RESULT_ARCH=""
RESULT_EXECUTION_CLASS=""
RESULT_NGINX_ORIGIN=""
RESULT_NGINX_VERSION=""
RESULT_ARTIFACT_FAMILY=""
RESULT_REPRODUCTION_COMMAND=""
RESULT_LOG_PATH=""
RESULT_JSON_PATH=""
RESULT_ASSERT_TSV=""
RESULT_BLOCKED_REASON=""
RESULT_STATE=""
RESULT_FINALIZED=0
RESULT_PASS_COUNT=0
RESULT_FAIL_COUNT=0
RESULT_STARTED_AT=""

_result_sanitize_limit() {
    local value="${1:-}"
    local limit="${2:-500}"
    # A TSV/JSON record is one line.  Tabs, carriage returns, and newlines are
    # replaced rather than escaped so an injected newline cannot forge a record.
    printf '%s' "${value}" | tr '\n\r\t' '   ' | cut -c1-"${limit}"
    return 0
}

_result_sanitize() {
    _result_sanitize_limit "${1:-}" 500
    return 0
}

_result_now_utc() {
    date -u +%Y-%m-%dT%H:%M:%SZ
    return 0
}

# result_init TARGET_ID FAMILY ARCH EXECUTION_CLASS RESULT_JSON
result_init() {
    if [[ $# -ne 5 ]]; then
        printf 'result_init: expected 5 arguments, got %s\n' "$#" >&2
        return 1
    fi
    RESULT_TARGET_ID="$1"
    RESULT_FAMILY="$2"
    RESULT_ARCH="$3"
    RESULT_EXECUTION_CLASS="$4"
    RESULT_JSON_PATH="$5"
    RESULT_STARTED_AT="$(_result_now_utc)"
    RESULT_ASSERT_TSV="${RESULT_JSON_PATH%.json}.assertions.tsv"
    mkdir -p "$(dirname "${RESULT_JSON_PATH}")" || return 1
    : >"${RESULT_ASSERT_TSV}" || return 1
    trap 'result_on_exit' EXIT
    return 0
}

# result_meta KEY VALUE.  Unknown keys are rejected so a typo cannot silently
# drop provenance from the JSON result.
result_meta() {
    case "${1:-}" in
        image) RESULT_IMAGE="$(_result_sanitize "${2:-}")" ;;
        nginx_origin) RESULT_NGINX_ORIGIN="$(_result_sanitize "${2:-}")" ;;
        nginx_version) RESULT_NGINX_VERSION="$(_result_sanitize "${2:-}")" ;;
        artifact_family) RESULT_ARTIFACT_FAMILY="$(_result_sanitize "${2:-}")" ;;
        reproduction_command) RESULT_REPRODUCTION_COMMAND="$(_result_sanitize_limit "${2:-}" 4000)" ;;
        log_path) RESULT_LOG_PATH="$(_result_sanitize "${2:-}")" ;;
        *)
            printf 'result_meta: unknown key: %s\n' "${1:-}" >&2
            return 1
            ;;
    esac
    return 0
}

_result_assertion_path() {
    printf '%s' "${RESULT_ASSERT_TSV}"
    return 0
}

# result_assert ID PASS|FAIL [DETAIL]
result_assert() {
    local id="${1:-}"
    local status="${2:-}"
    local detail
    if [[ -z "${id}" ]]; then
        printf 'result_assert: empty assertion id\n' >&2
        return 1
    fi
    # Legacy invocations (no --result-json) do not need machine-readable
    # records.  They still fail through the scenario aggregation.
    if [[ -z "${RESULT_JSON_PATH}" ]]; then
        return 0
    fi
    case "${status}" in
        PASS)
            RESULT_PASS_COUNT=$((RESULT_PASS_COUNT + 1))
            ;;
        FAIL)
            RESULT_FAIL_COUNT=$((RESULT_FAIL_COUNT + 1))
            ;;
        *)
            printf 'result_assert: unsupported status for %s: %s\n' \
                "${id}" "${status}" >&2
            return 1
            ;;
    esac
    if [[ -z "${RESULT_ASSERT_TSV}" ]]; then
        printf 'result_assert: result_init has not run\n' >&2
        return 1
    fi
    detail="$(_result_sanitize "${3:-}")"
    printf '%s\t%s\t%s\n' "${id}" "${status}" "${detail}" >>"${RESULT_ASSERT_TSV}"
    printf 'assert %s=%s%s\n' "${id}" "${status}" \
        "${detail:+ (${detail})}" >&2
    return 0
}

# result_assert_equal ID ACTUAL EXPECTED
result_assert_equal() {
    local id="${1:-}"
    local actual="${2:-}"
    local expected="${3:-}"
    if [[ "${actual}" == "${expected}" ]]; then
        result_assert "${id}" PASS "actual=${actual}"
    else
        result_assert "${id}" FAIL "actual=${actual} expected=${expected}"
    fi
    return 0
}

# result_assert_command ID DESCRIPTION COMMAND...
# Captures the command's combined output as the failure detail.  A command
# that exits nonzero is a failed required assertion, never a silent skip.
result_assert_command() {
    local id="${1:-}"
    local description="${2:-}"
    shift 2
    local output=""
    if output="$("$@" 2>&1)"; then
        result_assert "${id}" PASS "${description}"
    else
        result_assert "${id}" FAIL "${description}: ${output}"
    fi
    return 0
}

# result_step NAME prints one human-readable section heading.  Steps are not
# assertions; they only orient a reader of the captured log.
result_step() {
    printf '\n=== %s ===\n' "$*" >&2
    return 0
}

result_block() {
    RESULT_STATE="BLOCKED"
    RESULT_BLOCKED_REASON="$(_result_sanitize "$*")"
    printf 'BLOCKED: %s\n' "${RESULT_BLOCKED_REASON}" >&2
    return 0
}

result_not_run() {
    RESULT_STATE="NOT_RUN"
    RESULT_BLOCKED_REASON="$(_result_sanitize "$*")"
    printf 'NOT_RUN: %s\n' "${RESULT_BLOCKED_REASON}" >&2
    return 0
}

# result_state EXIT_CODE prints the final state implied by the recorded
# assertions and the driver exit status.
result_state() {
    local exit_code="${1:-0}"
    if [[ -n "${RESULT_STATE}" ]]; then
        printf '%s' "${RESULT_STATE}"
        return 0
    fi
    if [[ "${RESULT_FAIL_COUNT}" -ne 0 ]]; then
        printf 'FAIL'
        return 0
    fi
    if [[ "${RESULT_PASS_COUNT}" -eq 0 ]]; then
        # A driver that recorded nothing did not prove anything.  Fail closed
        # rather than treating an empty run as a pass.
        printf 'FAIL'
        return 0
    fi
    if [[ "${exit_code}" -ne 0 ]]; then
        printf 'FAIL'
        return 0
    fi
    printf 'PASS'
    return 0
}

_result_exit_code_for_state() {
    case "${1:-FAIL}" in
        PASS) printf '0' ;;
        FAIL) printf '1' ;;
        BLOCKED) printf '2' ;;
        NOT_RUN) printf '3' ;;
        *) printf '1' ;;
    esac
    return 0
}

# _result_write_json STATE EXIT_CODE
_result_write_json() {
    local state="$1"
    local exit_code="$2"
    local finished_at
    finished_at="$(_result_now_utc)"

    # Metadata travels through the environment, not awk -v: -v interprets
    # backslash escapes, which can corrupt a path or detail containing a
    # backslash and produce invalid JSON.
    LIFECYCLE_JSON_SCHEMA="${RESULT_SCHEMA_VERSION}" \
    LIFECYCLE_JSON_TARGET_ID="${RESULT_TARGET_ID}" \
    LIFECYCLE_JSON_FAMILY="${RESULT_FAMILY}" \
    LIFECYCLE_JSON_IMAGE="${RESULT_IMAGE}" \
    LIFECYCLE_JSON_ARCH="${RESULT_ARCH}" \
    LIFECYCLE_JSON_EXECUTION_CLASS="${RESULT_EXECUTION_CLASS}" \
    LIFECYCLE_JSON_NGINX_ORIGIN="${RESULT_NGINX_ORIGIN}" \
    LIFECYCLE_JSON_NGINX_VERSION="${RESULT_NGINX_VERSION}" \
    LIFECYCLE_JSON_ARTIFACT_FAMILY="${RESULT_ARTIFACT_FAMILY}" \
    LIFECYCLE_JSON_STATE="${state}" \
    LIFECYCLE_JSON_EXIT_CODE="${exit_code}" \
    LIFECYCLE_JSON_BLOCKED_REASON="${RESULT_BLOCKED_REASON}" \
    LIFECYCLE_JSON_LOG_PATH="${RESULT_LOG_PATH}" \
    LIFECYCLE_JSON_ASSERTIONS_TSV="${RESULT_ASSERT_TSV}" \
    LIFECYCLE_JSON_REPRODUCTION="${RESULT_REPRODUCTION_COMMAND}" \
    LIFECYCLE_JSON_STARTED_AT="${RESULT_STARTED_AT}" \
    LIFECYCLE_JSON_FINISHED_AT="${finished_at}" \
    awk -F '\t' -v schema="${RESULT_SCHEMA_VERSION}" \
        -v state="${state}" -v exit_code="${exit_code}" '
        function json_escape(s,    out, i, c) {
            out = ""
            for (i = 1; i <= length(s); i++) {
                c = substr(s, i, 1)
                if (c == "\\") {
                    out = out "\\\\"
                } else if (c == "\"") {
                    out = out "\\\""
                } else if (c == "\t") {
                    out = out "\\t"
                } else if (c == "\r") {
                    out = out "\\r"
                } else {
                    out = out c
                }
            }
            return out
        }
        function q(s) {
            return "\"" json_escape(s) "\""
        }
        BEGIN {
            total = 0
            passed = 0
            failed = 0
            blocked_reason = "null"
            log_path = "null"
            if (ENVIRON["LIFECYCLE_JSON_BLOCKED_REASON"] != "") {
                blocked_reason = q(ENVIRON["LIFECYCLE_JSON_BLOCKED_REASON"])
            }
            if (ENVIRON["LIFECYCLE_JSON_LOG_PATH"] != "") {
                log_path = q(ENVIRON["LIFECYCLE_JSON_LOG_PATH"])
            }
            printf "{\n"
            printf "  \"schema_version\": %d,\n", ENVIRON["LIFECYCLE_JSON_SCHEMA"]
            printf "  \"target_id\": %s,\n", q(ENVIRON["LIFECYCLE_JSON_TARGET_ID"])
            printf "  \"family\": %s,\n", q(ENVIRON["LIFECYCLE_JSON_FAMILY"])
            printf "  \"image\": %s,\n", q(ENVIRON["LIFECYCLE_JSON_IMAGE"])
            printf "  \"arch\": %s,\n", q(ENVIRON["LIFECYCLE_JSON_ARCH"])
            printf "  \"execution_class\": %s,\n", q(ENVIRON["LIFECYCLE_JSON_EXECUTION_CLASS"])
            printf "  \"nginx_origin\": %s,\n", q(ENVIRON["LIFECYCLE_JSON_NGINX_ORIGIN"])
            printf "  \"nginx_version\": %s,\n", q(ENVIRON["LIFECYCLE_JSON_NGINX_VERSION"])
            printf "  \"artifact_family\": %s,\n", q(ENVIRON["LIFECYCLE_JSON_ARTIFACT_FAMILY"])
            printf "  \"state\": %s,\n", q(ENVIRON["LIFECYCLE_JSON_STATE"])
            printf "  \"exit_code\": %d,\n", ENVIRON["LIFECYCLE_JSON_EXIT_CODE"]
            printf "  \"blocked_reason\": %s,\n", blocked_reason
            printf "  \"started_at_utc\": %s,\n", q(ENVIRON["LIFECYCLE_JSON_STARTED_AT"])
            printf "  \"finished_at_utc\": %s,\n", q(ENVIRON["LIFECYCLE_JSON_FINISHED_AT"])
            printf "  \"reproduction_command\": %s,\n", q(ENVIRON["LIFECYCLE_JSON_REPRODUCTION"])
            printf "  \"logs\": {\"stdout\": %s, \"assertions_tsv\": %s},\n", \
                log_path, q(ENVIRON["LIFECYCLE_JSON_ASSERTIONS_TSV"])
            printf "  \"assertions\": ["
        }
        {
            total++
            if ($2 == "PASS") {
                passed++
            } else if ($2 == "FAIL") {
                failed++
            }
            if (total > 1) {
                printf ","
            }
            printf "\n    {\"id\": %s, \"status\": %s, \"detail\": %s}", \
                q($1), q($2), q($3)
        }
        END {
            if (total > 0) {
                printf "\n  "
            }
            printf "],\n"
            printf "  \"counts\": {\"total\": %d, \"passed\": %d, \"failed\": %d}\n", \
                total, passed, failed
            printf "}\n"
        }
    ' "${RESULT_ASSERT_TSV}" >"${RESULT_JSON_PATH}"
    return 0
}

# result_finalize [EXIT_CODE]
# Writes the JSON object once and returns the state-derived exit code.  A
# second call is a no-op so an explicit finalize followed by the EXIT trap
# cannot corrupt the result.
result_finalize() {
    local exit_code="${1:-0}"
    local state
    local desired
    if [[ "${RESULT_FINALIZED}" -eq 1 ]]; then
        state="$(result_state "${exit_code}")"
        desired="$(_result_exit_code_for_state "${state}")"
        return "${desired}"
    fi
    RESULT_FINALIZED=1
    trap - EXIT
    if [[ -z "${RESULT_JSON_PATH}" ]]; then
        printf 'result_finalize: result_init has not run\n' >&2
        return 1
    fi
    state="$(result_state "${exit_code}")"
    desired="$(_result_exit_code_for_state "${state}")"
    _result_write_json "${state}" "${desired}" || return 1
    printf '\nlifecycle target %s state=%s assertions_pass=%s assertions_fail=%s result=%s\n' \
        "${RESULT_TARGET_ID}" "${state}" "${RESULT_PASS_COUNT}" \
        "${RESULT_FAIL_COUNT}" "${RESULT_JSON_PATH}" >&2
    if [[ "${state}" != "PASS" && -n "${RESULT_BLOCKED_REASON}" ]]; then
        printf 'lifecycle reason: %s\n' "${RESULT_BLOCKED_REASON}" >&2
    fi
    return "${desired}"
}

result_on_exit() {
    local code=$?
    local desired
    result_finalize "${code}"
    desired=$?
    # The EXIT trap owns the final status; an aborted run must not leave a zero
    # status behind just because the last recorded assertion passed.
    exit "${desired}"
    # Unreachable: exit ends the shell.  Kept so every function in this file ends
    # with an explicit return, which the shell hygiene gate requires.
    return "${desired}"
}
