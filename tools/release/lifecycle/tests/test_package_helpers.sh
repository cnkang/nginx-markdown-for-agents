#!/usr/bin/env bash
# Unit checks for lifecycle package helpers (no root, no package manager).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../../.." && pwd)"
# shellcheck source=../lib/package_helpers.sh
source "${ROOT}/tools/release/lifecycle/lib/package_helpers.sh"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/pkg-helpers.XXXXXX")"
trap 'rm -rf "${TMP}"' EXIT

failures=0
fail() {
    echo "FAIL: $*" >&2
    failures=$((failures + 1))
    return 0
}

printf 'hello\n' >"${TMP}/artifact.bin"
digest="$( (cd "${TMP}" && sha256sum artifact.bin | awk '{print $1}') )"

# Well-formed single line must pass.
printf '%s  artifact.bin\n' "${digest}" >"${TMP}/SHA256SUMS"
verify_artifact_sha256 "${TMP}/SHA256SUMS" "${TMP}/artifact.bin"

# Empty extraction must fail closed.
: >"${TMP}/empty.sums"
if verify_artifact_sha256 "${TMP}/empty.sums" "${TMP}/artifact.bin"; then
    fail "empty checksum file was accepted"
else
    echo "PASS: empty checksum file rejected"
fi

# Wrong digest must fail.
printf '%s  artifact.bin\n' "$(printf '0%.0s' {1..64})" >"${TMP}/bad.sums"
if verify_artifact_sha256 "${TMP}/bad.sums" "${TMP}/artifact.bin"; then
    fail "wrong digest was accepted"
else
    echo "PASS: wrong digest rejected"
fi

# Debian 12 mawk has no {n} intervals. A valid 64-hex line must still match.
if command -v mawk >/dev/null 2>&1; then
    awk() { command mawk "$@"; }
    if verify_artifact_sha256 "${TMP}/SHA256SUMS" "${TMP}/artifact.bin"; then
        echo "PASS: mawk accepts a 64-hex checksum line"
    else
        fail "mawk rejected a valid 64-hex checksum line"
    fi
    unset -f awk
else
    echo "SKIP: mawk is not installed"
fi

# load_module enablement is idempotent and restricted to one module path.
mkdir -p "${TMP}/conf.d"
cat >"${TMP}/nginx.conf" <<'EOF'
user nginx;
worker_processes auto;
events {}
http {}
EOF
enable_load_module_line "${TMP}/nginx.conf" "/usr/lib/nginx/modules/ngx_http_markdown_filter_module.so"
enable_load_module_line "${TMP}/nginx.conf" "/usr/lib/nginx/modules/ngx_http_markdown_filter_module.so"
count="$(grep -c '^load_module /usr/lib/nginx/modules/ngx_http_markdown_filter_module.so;' "${TMP}/nginx.conf")"
if [[ "${count}" -ne 1 ]]; then
    fail "expected exactly one load_module line, got ${count}"
else
    echo "PASS: load_module enablement is idempotent"
fi

enable_load_module_line "${TMP}/nginx.conf" "/usr/lib/nginx/modules/ngx_http_other_module.so"
disable_load_module_line "${TMP}/nginx.conf" "/usr/lib/nginx/modules/ngx_http_markdown_filter_module.so"
if grep -q "ngx_http_markdown_filter_module" "${TMP}/nginx.conf"; then
    fail "disable_load_module_line left the markdown module enabled"
else
    echo "PASS: disable_load_module_line removed only its module"
fi
if ! grep -q "ngx_http_other_module" "${TMP}/nginx.conf"; then
    fail "disable_load_module_line removed an unrelated module"
else
    echo "PASS: unrelated load_module line preserved"
fi

# Configuration identity ignores load_module lines and the harness site file,
# but changes when any other operator file changes.
printf 'server { listen 80; }\n' >"${TMP}/conf.d/operator.conf"
printf 'server { listen 8080; }\n' >"${TMP}/conf.d/markdown-lifecycle.conf"
identity_a="$(nginx_config_identity "${TMP}/nginx.conf" "${TMP}/conf.d" "${TMP}/conf.d/markdown-lifecycle.conf")"
enable_load_module_line "${TMP}/nginx.conf" "/usr/lib/nginx/modules/ngx_http_markdown_filter_module.so"
identity_b="$(nginx_config_identity "${TMP}/nginx.conf" "${TMP}/conf.d" "${TMP}/conf.d/markdown-lifecycle.conf")"
printf 'server { listen 8080; root /srv; }\n' >"${TMP}/conf.d/markdown-lifecycle.conf"
identity_c="$(nginx_config_identity "${TMP}/nginx.conf" "${TMP}/conf.d" "${TMP}/conf.d/markdown-lifecycle.conf")"
printf 'server { listen 81; }\n' >"${TMP}/conf.d/operator.conf"
identity_d="$(nginx_config_identity "${TMP}/nginx.conf" "${TMP}/conf.d" "${TMP}/conf.d/markdown-lifecycle.conf")"
if [[ "${identity_a}" != "${identity_b}" ]]; then
    fail "configuration identity changed when only load_module changed"
else
    echo "PASS: configuration identity ignores load_module lines"
fi
if [[ "${identity_a}" != "${identity_c}" ]]; then
    fail "configuration identity changed when only the harness site file changed"
else
    echo "PASS: configuration identity ignores the harness site file"
fi
if [[ "${identity_a}" == "${identity_d}" ]]; then
    fail "configuration identity did not change when an operator file changed"
else
    echo "PASS: configuration identity tracks operator files"
fi

# A missing nginx.conf or an unreadable conf.d entry must fail closed.
if nginx_config_identity "${TMP}/absent.conf" "${TMP}/conf.d" ""; then
    fail "missing nginx.conf produced a configuration identity"
else
    echo "PASS: missing nginx.conf fails closed"
fi

mkdir -p "${TMP}/broken.d/bad.conf"
if nginx_config_identity "${TMP}/nginx.conf" "${TMP}/broken.d" ""; then
    fail "unreadable conf.d entry produced a configuration identity"
else
    echo "PASS: unreadable conf.d entry fails closed"
fi

if nginx_config_identity "${TMP}/nginx.conf" "${TMP}/absent.d" ""; then
    fail "missing conf.d directory produced a configuration identity"
else
    echo "PASS: missing conf.d directory fails closed"
fi

# Scenario aggregation turns one required failure into a failed qualification.
if ! lifecycle_ok; then
    fail "clean aggregation reported failure"
else
    echo "PASS: clean aggregation reports success"
fi
lifecycle_fail "required check"
if lifecycle_ok; then
    fail "failed aggregation reported success"
else
    echo "PASS: failed aggregation reports failure"
fi

# AlmaLinux/RHEL http client selection. The branches are driven through fake
# rpm/dnf so the curl-minimal conflict handling is exercised without an EL host.
make_fake_rpm_tools() {
    local mode="$1"
    local dnf_status="${2:-0}"
    mkdir -p "${TMP}/bin"
    cat >"${TMP}/bin/rpm" <<EOF
#!/usr/bin/env bash
if [[ "\$1" == "-q" && "\$2" == "${mode}" ]]; then exit 0; fi
exit 1
EOF
    cat >"${TMP}/bin/dnf" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >>"${TMP}/dnf.log"
if [[ "\$*" == *curl-minimal* && "${mode}" == "none" ]]; then exit 1; fi
exit ${dnf_status}
EOF
    chmod +x "${TMP}/bin/rpm" "${TMP}/bin/dnf"
    : >"${TMP}/dnf.log"
    return 0
}

make_fake_rpm_tools curl-minimal
if ! PATH="${TMP}/bin:${PATH}" install_http_client_rpm; then
    fail "install_http_client_rpm failed with curl-minimal present"
elif grep -q "curl " "${TMP}/dnf.log"; then
    fail "install_http_client_rpm tried to install curl beside curl-minimal"
else
    echo "PASS: curl-minimal host keeps curl-minimal"
fi

make_fake_rpm_tools none
if ! PATH="${TMP}/bin:${PATH}" install_http_client_rpm; then
    fail "install_http_client_rpm failed when neither curl package is present"
elif ! grep -q "curl-minimal" "${TMP}/dnf.log"; then
    fail "install_http_client_rpm did not try curl-minimal first"
else
    echo "PASS: EL9 host falls back to curl when curl-minimal is unavailable"
fi

for client in curl-minimal curl; do
    make_fake_rpm_tools "${client}" 42
    if PATH="${TMP}/bin:${PATH}" install_http_client_rpm; then
        fail "install_http_client_rpm hid dnf failure with ${client} present"
    elif [[ "$?" -ne 42 ]]; then
        fail "install_http_client_rpm changed the dnf exit status with ${client} present"
    else
        echo "PASS: ${client} host reports dependency installation failure"
    fi
done

# Official images log to stdout/stderr. Capturing a daemon start in a
# command substitution waits forever for the inherited pipe to close.
# shellcheck source=../lib/lifecycle_core.sh
source "${ROOT}/tools/release/lifecycle/lib/lifecycle_core.sh"
restart_count=0
restart_status=0
nginx_full_restart() {
    restart_count=$((restart_count + 1))
    return "${restart_status}"
}
nginx_master_pid() {
    printf '%s' "$((restart_count + 1))"
    return "$?"
}
result_assert() {
    printf '%s %s\n' "$1" "$2" >>"${TMP}/restart.events"
    return "$?"
}

# Holding the old file open prevents reuse. In-place writes must still fail.
lc_assert_inode_changed candidate 101 102
lc_assert_inode_changed rollback 102 102
grep -qx 'candidate_module_file_inode_changed PASS' "${TMP}/restart.events" ||
    fail "replaced inode rejected"
grep -qx 'rollback_module_file_inode_changed FAIL' "${TMP}/restart.events" ||
    fail "unchanged rollback inode accepted"

# Only an unsigned rehearsal candidate may use the archive digest.
verify_signed_artifact() { return 1; }
LIFECYCLE_REHEARSAL_SUMS="$(sha256sum "${TMP}/SHA256SUMS" | awk '{print $1}')"
export LIFECYCLE_REHEARSAL_SUMS
check_archive() {
    lc_verify_signed_artifact "$1" "${TMP}/SHA256SUMS" "${TMP}/missing.asc" \
        key fingerprint "${TMP}/artifact.bin"
    return "$?"
}
check_archive candidate || fail "valid rehearsal digest rejected"
grep -qx 'candidate_dispatch_sums PASS' "${TMP}/restart.events" || fail "missing archive proof"
if check_archive baseline || check_archive rollback; then
    fail "archive digest bypassed published verification"
fi
touch "${TMP}/missing.asc"
if check_archive candidate; then
    fail "accepted a signed asset as an unsigned rehearsal"
fi
mv "${TMP}/missing.asc" "${TMP}/present.asc"
printf 'changed\n' >"${TMP}/artifact.bin"
if check_archive candidate; then
    fail "accepted modified package"
fi
printf 'hello\n' >"${TMP}/artifact.bin"
check_archive candidate || fail "restored package rejected"
printf 'changed\n' >>"${TMP}/SHA256SUMS"
verify_artifact_sha256 "${TMP}/SHA256SUMS" "${TMP}/artifact.bin" ||
    fail "checksum change invalidated the package entry"
if check_archive candidate; then
    fail "accepted modified checksums"
fi
unset LIFECYCLE_REHEARSAL_SUMS

lc_restart baseline || fail "baseline restart failed"
lc_start_after_stop candidate 2 || fail "candidate restart failed"
[[ "${restart_count}" -eq 2 ]] || fail "restart ran in a capture subshell"
restart_status=1
if lc_restart rollback || lc_start_after_stop candidate 3; then
    fail "restart failure was ignored"
fi
grep -qx 'rollback_full_restart FAIL' "${TMP}/restart.events" || fail "lost restart failure"
grep -qx 'candidate_full_restart FAIL' "${TMP}/restart.events" || fail "lost start failure"

if [[ "${failures}" -ne 0 ]]; then
    echo "test_package_helpers: ${failures} failure(s)" >&2
    exit 1
fi
echo "test_package_helpers: all cases passed"
exit 0
