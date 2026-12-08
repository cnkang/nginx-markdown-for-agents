#!/usr/bin/env bash
# Unit checks for lifecycle package helpers (no root, no package manager).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../../.." && pwd)"
# shellcheck source=../lib/package_helpers.sh
source "${ROOT}/tools/release/lifecycle/lib/package_helpers.sh"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/pkg-helpers.XXXXXX")"
trap 'rm -rf "${TMP}"' EXIT

printf 'hello\n' >"${TMP}/artifact.bin"
digest="$( (cd "${TMP}" && sha256sum artifact.bin | awk '{print $1}') )"

# Well-formed single line must pass.
printf '%s  artifact.bin\n' "${digest}" >"${TMP}/SHA256SUMS"
verify_artifact_sha256 "${TMP}/SHA256SUMS" "${TMP}/artifact.bin"

# Empty extraction must fail closed.
: >"${TMP}/empty.sums"
if verify_artifact_sha256 "${TMP}/empty.sums" "${TMP}/artifact.bin"; then
    echo "FAIL: empty checksum file was accepted" >&2
    exit 1
fi
echo "PASS: empty checksum file rejected"

# Wrong digest must fail.
printf '%s  artifact.bin\n' "$(printf '0%.0s' {1..64})" >"${TMP}/bad.sums"
if verify_artifact_sha256 "${TMP}/bad.sums" "${TMP}/artifact.bin"; then
    echo "FAIL: wrong digest was accepted" >&2
    exit 1
fi
echo "PASS: wrong digest rejected"
echo "test_package_helpers: all cases passed"
exit 0
