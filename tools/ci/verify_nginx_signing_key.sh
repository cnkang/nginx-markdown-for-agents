#!/usr/bin/env bash
# Verify that an nginx.org signing-key bundle matches the approved trust policy.
#
# The bundle is downloaded from the same host as the packages, so its content
# alone proves nothing.  This helper pins the approved primary-key set, rejects
# revoked, expired, disabled or malformed keys, and requires the documented
# anchor fingerprint.  Package-manager signature verification then runs with
# this keyring, which keeps the fail-closed chain intact.
#
# Usage:
#   verify_nginx_signing_key.sh --key-file <bundle> [--allowlist <file>]
#                              [--require-anchor <fingerprint>]
#
# The default allowlist is nginx-signing-key-fingerprints.txt next to this
# script.  The default anchor is the fingerprint documented on
# nginx.org/en/linux_packages.html.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_ALLOWLIST="${SCRIPT_DIR}/nginx-signing-key-fingerprints.txt"
DEFAULT_ANCHOR="573BFD6B3D8FBC641079A6ABABF5BD827BD9BF62"

usage() {
    cat >&2 <<'EOF'
Usage: verify_nginx_signing_key.sh --key-file <bundle> [options]

Options:
  --key-file <path>        Armored or binary nginx.org signing-key bundle.
  --allowlist <path>       Approved fingerprint list (default: next to script).
  --require-anchor <fpr>   Fingerprint that must be present
                           (default: the nginx.org documented anchor).
  -h, --help               Show this help.
EOF
    return 0
}

fail() {
    printf 'ERROR: %s\n' "$1" >&2
    return 1
}

# Read fingerprints from an allowlist.  Blank lines and comments are ignored.
read_allowlist() {
    local path="$1"
    local output="$2"

    if [[ ! -f "${path}" ]]; then
        fail "allowlist not found: ${path}"
        return 1
    fi
    awk '
        /^[[:space:]]*#/ { next }
        /^[[:space:]]*$/ { next }
        {
            gsub(/[[:space:]]/, "")
            print toupper($0)
        }
    ' "${path}" > "${output}"
    if [[ ! -s "${output}" ]]; then
        fail "allowlist has no fingerprints: ${path}"
        return 1
    fi
    return 0
}

# Import the bundle into an isolated keyring and print one line per primary
# key: "<fingerprint> <validity> <expiry>".  Subkey fingerprints are ignored
# because the package repositories are signed by a primary key.
inspect_bundle() {
    local key_file="$1"
    local gnupg_home="$2"
    local output="$3"

    if [[ ! -s "${key_file}" ]]; then
        fail "signing key bundle is empty or missing: ${key_file}"
        return 1
    fi
    if ! GNUPGHOME="${gnupg_home}" gpg --batch --quiet --import "${key_file}" \
        >/dev/null 2>"${gnupg_home}/import.log"; then
        fail "signing key bundle is not a readable OpenPGP key"
        sed 's/^/  /' "${gnupg_home}/import.log" >&2 || true
        return 1
    fi
    GNUPGHOME="${gnupg_home}" gpg --batch --with-colons --list-keys 2>/dev/null \
        | awk -F: '
            $1 == "pub" { validity = $2; expiry = $7; primary = 1; next }
            $1 == "fpr" && primary {
                printf "%s %s %s\n", toupper($10), validity, expiry
                primary = 0
            }
        ' > "${output}"
    if [[ ! -s "${output}" ]]; then
        fail "signing key bundle contains no primary key"
        return 1
    fi
    return 0
}

# Reject keys that cannot authenticate a current signature.
validate_key_state() {
    local inspected="$1"
    local now
    now="$(date +%s)"
    local violations=0
    local fingerprint validity expiry

    while read -r fingerprint validity expiry; do
        case "${validity}" in
            r)
                printf 'ERROR: signing key is revoked: %s\n' "${fingerprint}" >&2
                violations=$((violations + 1))
                ;;
            e)
                printf 'ERROR: signing key is expired: %s\n' "${fingerprint}" >&2
                violations=$((violations + 1))
                ;;
            d)
                printf 'ERROR: signing key is disabled: %s\n' "${fingerprint}" >&2
                violations=$((violations + 1))
                ;;
            i)
                printf 'ERROR: signing key is invalid: %s\n' "${fingerprint}" >&2
                violations=$((violations + 1))
                ;;
            *)
                ;;
        esac
        if [[ "${expiry}" =~ ^[0-9]+$ ]] && [[ "${expiry}" -gt 0 ]] \
            && [[ "${expiry}" -le "${now}" ]]; then
            printf 'ERROR: signing key is past its expiry: %s\n' "${fingerprint}" >&2
            violations=$((violations + 1))
        fi
    done < "${inspected}"

    if [[ "${violations}" -ne 0 ]]; then
        return 1
    fi
    return 0
}

# Compare the bundle's primary-key set with the approved set.  Exact equality
# is deliberate: an unexpected extra key is as much a trust change as a
# missing one.
compare_key_sets() {
    local inspected="$1"
    local allowlist="$2"
    awk '{ print $1 }' "${inspected}" | sort -u > "${inspected}.found"
    sort -u "${allowlist}" > "${inspected}.approved"

    if ! diff -u "${inspected}.approved" "${inspected}.found" >&2; then
        fail "signing key bundle does not match the approved fingerprint set"
        return 1
    fi
    return 0
}

main() {
    local key_file=""
    local allowlist="${DEFAULT_ALLOWLIST}"
    local anchor="${DEFAULT_ANCHOR}"
    local gnupg_home
    local inspected
    local approved

    while [[ $# -gt 0 ]]; do
        case "$1" in
            --key-file)
                [[ $# -ge 2 ]] || { usage; return 1; }
                key_file="$2"
                shift 2
                ;;
            --allowlist)
                [[ $# -ge 2 ]] || { usage; return 1; }
                allowlist="$2"
                shift 2
                ;;
            --require-anchor)
                [[ $# -ge 2 ]] || { usage; return 1; }
                anchor="$2"
                shift 2
                ;;
            -h|--help)
                usage
                return 0
                ;;
            *)
                usage
                fail "unknown argument: $1"
                return 1
                ;;
        esac
    done

    if [[ -z "${key_file}" ]]; then
        usage
        fail "--key-file is required"
        return 1
    fi

    gnupg_home="$(mktemp -d "${TMPDIR:-/tmp}/nsk.XXXXXX")" \
        || { fail "cannot create temporary GNUPGHOME"; return 1; }
    approved="${gnupg_home}/approved.txt"
    inspected="${gnupg_home}/inspected.txt"
    # shellcheck disable=SC2064 # The path is expanded now on purpose.
    trap "rm -rf '${gnupg_home}'" EXIT
    chmod 700 "${gnupg_home}"

    read_allowlist "${allowlist}" "${approved}" || return 1
    inspect_bundle "${key_file}" "${gnupg_home}" "${inspected}" || return 1
    validate_key_state "${inspected}" || return 1
    compare_key_sets "${inspected}" "${approved}" || return 1

    if ! awk '{ print $1 }' "${inspected}" | grep -qx "${anchor}"; then
        fail "documented anchor fingerprint is absent: ${anchor}"
        return 1
    fi

    printf 'nginx.org signing key verification passed: %s approved key(s), anchor present\n' \
        "$(wc -l < "${inspected}" | tr -d ' ')"
    awk '{ printf "  %s\n", $1 }' "${inspected}"
    return 0
}

main "$@"
