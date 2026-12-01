#!/usr/bin/env bash
# Bind a release asset to an authenticated SHA256SUMS manifest.
#
# The installer accepts DOWNLOAD_URL_OVERRIDE + DOWNLOAD_SHA256 as an
# operator-supplied trust anchor.  The install-verification workflow must not
# pass a digest that it read before authenticating the manifest.  This helper
# reads the already signature-verified manifest, requires exactly one entry
# for the selected asset, validates the digest shape, rejects a resolver
# digest mismatch, and writes the authenticated override to an env file.
#
# Usage:
#   pin_release_asset_digest.sh --manifest PATH --asset NAME --asset-url URL
#       [--resolver-sha256 HEX] --output PATH
#
# Exit codes:
#   0  authenticated entry found and output written
#   1  invalid input, missing/duplicate/malformed entry, or digest mismatch

set -euo pipefail

MANIFEST=""
ASSET=""
ASSET_URL=""
RESOLVER_SHA256=""
OUTPUT=""

usage() {
    cat >&2 <<'EOF'
Usage: pin_release_asset_digest.sh --manifest PATH --asset NAME
       --asset-url URL [--resolver-sha256 HEX] --output PATH
EOF
    return 0
}

fail() {
    printf 'ERROR: %s\n' "$1" >&2
    return 1
}

main() {
    local argument
    local matches=""
    local count=""
    local authenticated=""

    while [[ $# -gt 0 ]]; do
        argument="$1"
        case "${argument}" in
            --manifest)
                [[ $# -ge 2 ]] || { usage; return 1; }
                MANIFEST="$2"
                shift 2
                ;;
            --asset)
                [[ $# -ge 2 ]] || { usage; return 1; }
                ASSET="$2"
                shift 2
                ;;
            --asset-url)
                [[ $# -ge 2 ]] || { usage; return 1; }
                ASSET_URL="$2"
                shift 2
                ;;
            --resolver-sha256)
                [[ $# -ge 2 ]] || { usage; return 1; }
                RESOLVER_SHA256="$2"
                shift 2
                ;;
            --output)
                [[ $# -ge 2 ]] || { usage; return 1; }
                OUTPUT="$2"
                shift 2
                ;;
            -h|--help)
                usage
                return 0
                ;;
            *)
                usage
                fail "unknown argument: ${argument}"
                return 1
                ;;
        esac
    done

    if [[ -z "${MANIFEST}" || -z "${ASSET}" || -z "${ASSET_URL}" \
        || -z "${OUTPUT}" ]]; then
        usage
        fail "manifest, asset, asset-url, and output are required"
        return 1
    fi
    if [[ "${ASSET}" == */* || "${ASSET}" == *[[:space:]]* \
        || "${ASSET}" == *[[:cntrl:]]* ]]; then
        fail "asset name is not a safe manifest filename"
        return 1
    fi
    if [[ "${ASSET_URL}" == *[[:space:]]* \
        || "${ASSET_URL}" == *[[:cntrl:]]* ]]; then
        fail "asset URL contains whitespace or control characters"
        return 1
    fi
    if [[ ! "${ASSET_URL}" =~ ^https://[A-Za-z0-9._-]+/ ]]; then
        fail "asset URL must use https and a literal host"
        return 1
    fi
    if [[ ! -f "${MANIFEST}" ]]; then
        fail "authenticated manifest is missing: ${MANIFEST}"
        return 1
    fi

    matches="$(awk -v name="${ASSET}" '
        { file = $2; sub(/^\*/, "", file) }
        file == name { print tolower($1) }
    ' "${MANIFEST}")"
    count="$(printf '%s\n' "${matches}" | sed '/^$/d' | wc -l | tr -d ' ')"
    if [[ "${count}" -ne 1 ]]; then
        fail "expected exactly one manifest entry for ${ASSET}, found ${count}"
        return 1
    fi
    authenticated="${matches}"
    if [[ ! "${authenticated}" =~ ^[0-9a-f]{64}$ ]]; then
        fail "manifest digest for ${ASSET} is malformed"
        return 1
    fi
    if [[ -n "${RESOLVER_SHA256}" \
        && "${RESOLVER_SHA256}" != "${authenticated}" ]]; then
        fail "resolver digest does not match the authenticated manifest"
        return 1
    fi

    {
        printf 'DOWNLOAD_URL_OVERRIDE=%s\n' "${ASSET_URL}"
        printf 'DOWNLOAD_SHA256=%s\n' "${authenticated}"
    } > "${OUTPUT}"
    return 0
}

main "$@"
