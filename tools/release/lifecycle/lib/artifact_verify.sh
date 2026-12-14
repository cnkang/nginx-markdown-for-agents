#!/usr/bin/env bash
# Signed-release verification for lifecycle qualification.
#
# Two independent facts must hold before an artifact is installed:
#   1. gpg accepts the detached signature over SHA256SUMS (cryptographic
#      verification); a VALIDSIG status line alone is not sufficient because
#      GnuPG prints VALIDSIG for a cryptographically valid but rejected
#      signature (for example an expired key).
#   2. the signing fingerprint in the VALIDSIG record equals the expected
#      project signer identity.
# Only then is the artifact digest checked against the signed sums file.
#
# The release key is imported into a temporary GNUPGHOME so qualification can
# never mutate an operator's keyring.
#
# shellcheck shell=bash

_LIFECYCLE_SIGNATURE_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=package_helpers.sh
source "${_LIFECYCLE_SIGNATURE_LIB_DIR}/package_helpers.sh"

# verify_signed_sums --sums FILE --signature FILE --key FILE --fingerprint HEX
#
# Returns 0 only when gpg exits zero AND the VALIDSIG signing fingerprint
# matches.  Failure detail goes to stderr.
verify_signed_sums() {
    local sums=""
    local signature=""
    local key=""
    local fingerprint=""
    local gpg_bin="${GPG_BIN:-gpg}"
    local gpg_home=""
    local status_out=""
    local error_out=""
    local rc=0
    local validsig=""
    local expected=""

    while [[ $# -gt 0 ]]; do
        local current="$1"
        case "${current}" in
            --sums) sums="${2:-}"; shift 2 ;;
            --signature) signature="${2:-}"; shift 2 ;;
            --key) key="${2:-}"; shift 2 ;;
            --fingerprint) fingerprint="${2:-}"; shift 2 ;;
            *)
                printf 'verify_signed_sums: unknown argument: %s\n' "${current}" >&2
                return 2
                ;;
        esac
    done

    if [[ -z "${sums}" || -z "${signature}" || -z "${key}" \
        || -z "${fingerprint}" ]]; then
        printf 'verify_signed_sums: sums, signature, key, and fingerprint are required\n' >&2
        return 2
    fi
    if [[ ! -r "${sums}" || ! -s "${sums}" ]]; then
        printf 'verify_signed_sums: cannot read a non-empty sums file: %s\n' \
            "${sums}" >&2
        return 1
    fi
    if [[ ! -r "${signature}" ]]; then
        printf 'verify_signed_sums: cannot read signature: %s\n' "${signature}" >&2
        return 1
    fi
    if [[ ! -r "${key}" ]]; then
        printf 'verify_signed_sums: cannot read release key: %s\n' "${key}" >&2
        return 1
    fi

    gpg_home="$(mktemp -d "${TMPDIR:-/tmp}/lifecycle-gpg.XXXXXX")" || return 1
    chmod 700 "${gpg_home}" 2>/dev/null || true
    status_out="$(mktemp "${TMPDIR:-/tmp}/lifecycle-gpg-status.XXXXXX")" || {
        rm -rf "${gpg_home}"
        return 1
    }
    error_out="$(mktemp "${TMPDIR:-/tmp}/lifecycle-gpg-error.XXXXXX")" || {
        rm -rf "${gpg_home}"
        rm -f "${status_out}"
        return 1
    }

    if ! "${gpg_bin}" --batch --quiet --no-tty \
        --homedir "${gpg_home}" --import "${key}" >/dev/null 2>"${error_out}"; then
        printf 'release key import failed: %s\n' \
            "$(tr '\n' ' ' <"${error_out}" | cut -c1-300)" >&2
        rm -rf "${gpg_home}"
        rm -f "${status_out}" "${error_out}"
        return 1
    fi

    # gpg's exit status is the authoritative cryptographic verdict.  Check it
    # BEFORE parsing status-fd output: a VALIDSIG line must never override a
    # failing --verify result.
    rc=0
    "${gpg_bin}" --batch --no-tty --homedir "${gpg_home}" \
        --status-fd 1 --verify "${signature}" "${sums}" \
        >"${status_out}" 2>"${error_out}" || rc=$?

    if [[ "${rc}" -ne 0 ]]; then
        printf 'signature verification failed: gpg exit %s: %s\n' \
            "${rc}" "$(tr '\n' ' ' <"${error_out}" | cut -c1-300)" >&2
        rm -rf "${gpg_home}"
        rm -f "${status_out}" "${error_out}"
        return 1
    fi

    validsig="$(awk '$1 == "[GNUPG:]" && $2 == "VALIDSIG" { print toupper($3); exit }' \
        "${status_out}")"
    expected="$(printf '%s' "${fingerprint}" | tr -d ' :' \
        | tr '[:lower:]' '[:upper:]')"

    if [[ -z "${validsig}" ]]; then
        printf 'signature verification produced no VALIDSIG record\n' >&2
        rm -rf "${gpg_home}"
        rm -f "${status_out}" "${error_out}"
        return 1
    fi
    if [[ "${validsig}" != "${expected}" ]]; then
        printf 'signature signer mismatch: got %s expected %s\n' \
            "${validsig}" "${expected}" >&2
        rm -rf "${gpg_home}"
        rm -f "${status_out}" "${error_out}"
        return 1
    fi

    printf 'signature verified: signer=%s\n' "${validsig}" >&2
    rm -rf "${gpg_home}"
    rm -f "${status_out}" "${error_out}"
    return 0
}

# verify_signed_artifact --sums FILE --signature FILE --key FILE \
#   --fingerprint HEX --artifact FILE
verify_signed_artifact() {
    local sums=""
    local signature=""
    local key=""
    local fingerprint=""
    local artifact=""

    while [[ $# -gt 0 ]]; do
        local current="$1"
        case "${current}" in
            --sums) sums="${2:-}"; shift 2 ;;
            --signature) signature="${2:-}"; shift 2 ;;
            --key) key="${2:-}"; shift 2 ;;
            --fingerprint) fingerprint="${2:-}"; shift 2 ;;
            --artifact) artifact="${2:-}"; shift 2 ;;
            *)
                printf 'verify_signed_artifact: unknown argument: %s\n' "${current}" >&2
                return 2
                ;;
        esac
    done

    if [[ -z "${artifact}" ]]; then
        printf 'verify_signed_artifact: --artifact is required\n' >&2
        return 2
    fi
    verify_signed_sums --sums "${sums}" --signature "${signature}" \
        --key "${key}" --fingerprint "${fingerprint}" || return 1
    verify_artifact_sha256 "${sums}" "${artifact}" || return 1
    printf 'artifact digest verified against signed sums: %s\n' \
        "$(basename "${artifact}")" >&2
    return 0
}
