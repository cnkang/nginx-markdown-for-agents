#!/usr/bin/env bash
# Negative and positive fixtures for tools/ci/verify_nginx_signing_key.sh.
#
# The trust check exists to fail closed, so every case here drives the real
# helper with a generated key bundle.  Keys are generated in an isolated
# GNUPGHOME; the repository and the caller's keyring are never touched.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
VERIFIER="${REPO_ROOT}/tools/ci/verify_nginx_signing_key.sh"

PASS_COUNT=0
FAIL_COUNT=0
WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/nvk.XXXXXX")"
trap 'rm -rf "${WORK_DIR}"' EXIT

pass() {
    PASS_COUNT=$((PASS_COUNT + 1))
    printf 'PASS: %s\n' "$1"
    return 0
}

fail() {
    FAIL_COUNT=$((FAIL_COUNT + 1))
    printf 'FAIL: %s\n' "$1" >&2
    if [[ -n "${2:-}" ]]; then
        printf '      Detail: %s\n' "$2" >&2
    fi
    return 0
}

# Generate one signing key in a dedicated home and export its public half.
# Usage: create_key <label> <output>
create_key() {
    local label="$1"
    local output="$2"
    local home="${WORK_DIR}/home-${label}"
    mkdir -m 700 "${home}" || return 1
    if ! GNUPGHOME="${home}" gpg --batch --quiet --passphrase '' \
        --quick-generate-key "fixture-${label} <${label}@example.test>" \
        ed25519 sign 1d >/dev/null 2>&1; then
        return 1
    fi
    GNUPGHOME="${home}" gpg --batch --quiet --armor --export \
        "${label}@example.test" > "${output}" || return 1
    GNUPGHOME="${home}" gpg --batch --with-colons --list-keys 2>/dev/null \
        | awk -F: '$1 == "fpr" { print $10; exit }'
    return 0
}

run_verifier() {
    local expected_status="$1"
    local name="$2"
    local expected_pattern="$3"
    shift 3
    local output="${WORK_DIR}/output.txt"

    if bash "${VERIFIER}" "$@" > "${output}" 2>&1; then
        if [[ "${expected_status}" == "pass" ]]; then
            if grep -Fq -- "${expected_pattern}" "${output}"; then
                pass "${name}"
            else
                fail "${name}" "success without expected message: $(cat "${output}")"
            fi
        else
            fail "${name}" "expected failure, got success: $(cat "${output}")"
        fi
    else
        if [[ "${expected_status}" == "fail" ]]; then
            if grep -Fq -- "${expected_pattern}" "${output}"; then
                pass "${name}"
            else
                fail "${name}" "failed without expected message: $(cat "${output}")"
            fi
        else
            fail "${name}" "expected success, got failure: $(cat "${output}")"
        fi
    fi
    return 0
}

if [[ ! -f "${VERIFIER}" ]]; then
    fail "verifier script not found" "${VERIFIER}"
    printf 'Failures: %s\n' "${FAIL_COUNT}" >&2
    exit 1
fi

fp_one="$(create_key one "${WORK_DIR}/one.asc")" || {
    fail "could not generate fixture key one"
    exit 1
}
fp_two="$(create_key two "${WORK_DIR}/two.asc")" || {
    fail "could not generate fixture key two"
    exit 1
}
fp_three="$(create_key three "${WORK_DIR}/three.asc")" || {
    fail "could not generate fixture key three"
    exit 1
}
fp_four="$(create_key four "${WORK_DIR}/four.asc")" || {
    fail "could not generate fixture key four"
    exit 1
}

printf '%s\n%s\n%s\n' "${fp_one}" "${fp_two}" "${fp_three}" \
    > "${WORK_DIR}/allowlist-three.txt"
printf '%s\n%s\n%s\n%s\n' "${fp_one}" "${fp_two}" "${fp_three}" "${fp_four}" \
    > "${WORK_DIR}/allowlist-four.txt"
cat "${WORK_DIR}/one.asc" "${WORK_DIR}/two.asc" "${WORK_DIR}/three.asc" \
    > "${WORK_DIR}/bundle-three.asc"
cat "${WORK_DIR}/one.asc" "${WORK_DIR}/two.asc" \
    > "${WORK_DIR}/bundle-two.asc"
cat "${WORK_DIR}/one.asc" "${WORK_DIR}/two.asc" "${WORK_DIR}/three.asc" \
    "${WORK_DIR}/four.asc" > "${WORK_DIR}/bundle-four.asc"

run_verifier pass "approved bundle passes" "verification passed" \
    --key-file "${WORK_DIR}/bundle-three.asc" \
    --allowlist "${WORK_DIR}/allowlist-three.txt" \
    --require-anchor "${fp_two}"

run_verifier fail "unexpected extra key is rejected" \
    "unexpected signing key is present" \
    --key-file "${WORK_DIR}/bundle-four.asc" \
    --allowlist "${WORK_DIR}/allowlist-three.txt" \
    --require-anchor "${fp_two}"

run_verifier fail "missing approved key is rejected" \
    "approved signing key is missing" \
    --key-file "${WORK_DIR}/bundle-two.asc" \
    --allowlist "${WORK_DIR}/allowlist-three.txt" \
    --require-anchor "${fp_two}"

run_verifier fail "absent anchor is rejected" \
    "anchor fingerprint is absent" \
    --key-file "${WORK_DIR}/bundle-three.asc" \
    --allowlist "${WORK_DIR}/allowlist-three.txt" \
    --require-anchor "0000000000000000000000000000000000000000"

printf 'not a key\n' > "${WORK_DIR}/not-a-key.asc"
run_verifier fail "malformed bundle is rejected" \
    "not a readable OpenPGP key" \
    --key-file "${WORK_DIR}/not-a-key.asc" \
    --allowlist "${WORK_DIR}/allowlist-three.txt" \
    --require-anchor "${fp_two}"

: > "${WORK_DIR}/empty.asc"
run_verifier fail "empty bundle is rejected" \
    "empty or missing" \
    --key-file "${WORK_DIR}/empty.asc" \
    --allowlist "${WORK_DIR}/allowlist-three.txt" \
    --require-anchor "${fp_two}"

fp_revoked="$(create_key revoked "${WORK_DIR}/revoked.asc")" || {
    fail "could not generate fixture key revoked"
    exit 1
}
revocation_file="$(find "${WORK_DIR}/home-revoked/openpgp-revocs.d" \
    -name '*.rev' -type f | head -n 1)"
if [[ -n "${revocation_file}" ]] && [[ -f "${revocation_file}" ]]; then
    # GnuPG prefixes the armor lines with ':' so the certificate cannot be
    # imported by accident.  Strip the prefix, then apply it deliberately.
    sed 's/^://' "${revocation_file}" > "${WORK_DIR}/revocation-clean.asc"
    GNUPGHOME="${WORK_DIR}/home-revoked" gpg --batch --yes --quiet --import \
        "${WORK_DIR}/revocation-clean.asc" >/dev/null 2>&1
    GNUPGHOME="${WORK_DIR}/home-revoked" gpg --batch --quiet --armor --export \
        "revoked@example.test" > "${WORK_DIR}/revoked.asc"
    printf '%s\n' "${fp_revoked}" > "${WORK_DIR}/allowlist-revoked.txt"
    run_verifier fail "revoked key is rejected" \
        "signing key is revoked" \
        --key-file "${WORK_DIR}/revoked.asc" \
        --allowlist "${WORK_DIR}/allowlist-revoked.txt" \
        --require-anchor "${fp_revoked}"
else
    fail "revocation certificate fixture was not produced"
fi

expired_home="${WORK_DIR}/home-expired"
mkdir -m 700 "${expired_home}"
fp_expired=""
if GNUPGHOME="${expired_home}" gpg --batch --quiet --passphrase '' \
    --faked-system-time '20200101T000000!' \
    --quick-generate-key 'fixture-expired <expired@example.test>' \
    ed25519 sign 1d >/dev/null 2>&1; then
    fp_expired="$(GNUPGHOME="${expired_home}" gpg --batch --with-colons \
        --list-keys 2>/dev/null | awk -F: '$1 == "fpr" { print $10; exit }')"
    GNUPGHOME="${expired_home}" gpg --batch --quiet --armor --export \
        'expired@example.test' > "${WORK_DIR}/expired.asc"
fi
if [[ -n "${fp_expired}" ]] && [[ -s "${WORK_DIR}/expired.asc" ]]; then
    # The expired key must not be the anchor: the anchor is allowed to be
    # expired for identity continuity, every other key must be current.
    printf '%s\n%s\n' "${fp_one}" "${fp_expired}" \
        > "${WORK_DIR}/allowlist-expired.txt"
    cat "${WORK_DIR}/one.asc" "${WORK_DIR}/expired.asc" \
        > "${WORK_DIR}/bundle-expired.asc"
    run_verifier fail "expired non-anchor key is rejected" \
        "signing key is expired" \
        --key-file "${WORK_DIR}/bundle-expired.asc" \
        --allowlist "${WORK_DIR}/allowlist-expired.txt" \
        --require-anchor "${fp_one}"

    printf '%s\n' "${fp_expired}" > "${WORK_DIR}/allowlist-expired-anchor.txt"
    run_verifier pass "expired anchor is tolerated" \
        "verification passed" \
        --key-file "${WORK_DIR}/expired.asc" \
        --allowlist "${WORK_DIR}/allowlist-expired-anchor.txt" \
        --require-anchor "${fp_expired}"
else
    fail "expired key fixture was not produced"
fi

policy_file="${REPO_ROOT}/tools/ci/nginx-signing-key-fingerprints.txt"
if [[ -f "${policy_file}" ]]; then
    policy_fingerprints="$(awk '
        /^[[:space:]]*#/ { next }
        /^[[:space:]]*$/ { next }
        { gsub(/[[:space:]]/, ""); print toupper($0) }
    ' "${policy_file}")"
    policy_count="$(printf '%s\n' "${policy_fingerprints}" | wc -l | tr -d ' ')"
    policy_unique="$(printf '%s\n' "${policy_fingerprints}" | sort -u | wc -l | tr -d ' ')"
    if [[ "${policy_count}" -ne 3 ]] || [[ "${policy_unique}" -ne 3 ]]; then
        fail "checked-in allowlist must contain exactly three unique fingerprints" \
            "count=${policy_count} unique=${policy_unique}"
    elif ! printf '%s\n' "${policy_fingerprints}" \
        | grep -Fqx '573BFD6B3D8FBC641079A6ABABF5BD827BD9BF62'; then
        fail "checked-in allowlist is missing the documented anchor"
    elif ! printf '%s\n' "${policy_fingerprints}" \
        | awk '!/^[0-9A-F]{40}$/ { exit 1 }'; then
        fail "checked-in allowlist contains a malformed fingerprint"
    else
        pass "checked-in allowlist shape is valid"
    fi

    if bash "${VERIFIER}" --help >/dev/null 2>&1; then
        pass "helper usage exits successfully"
    else
        fail "helper --help failed"
    fi
else
    fail "checked-in allowlist is missing"
fi

printf '\nPassed: %s\nFailed: %s\n' "${PASS_COUNT}" "${FAIL_COUNT}"
if [[ "${FAIL_COUNT}" -ne 0 ]]; then
    exit 1
fi
exit 0
