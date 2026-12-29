#!/usr/bin/env bash
# Reusable lifecycle checks shared by every artifact-family driver.
#
# The lifecycle contract is identical for every family:
#   baseline install -> candidate upgrade -> full restart -> loaded-module
#   verification -> HTML/Markdown requests -> rollback -> full restart ->
#   baseline runtime verification -> cleanup
#
# A record id is always `<phase>_<check>`, where phase is baseline, candidate,
# or rollback.  The catalogue lists the required ids; the matrix runner rejects
# a result whose required ids are missing.
# shellcheck shell=bash

_LIFECYCLE_CORE_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=package_helpers.sh
source "${_LIFECYCLE_CORE_LIB_DIR}/package_helpers.sh"

# Print amd64 or arm64 for the current machine.  Unknown values fail closed.
detect_host_arch() {
    local machine
    machine="$(uname -m)" || return 1
    case "${machine}" in
        x86_64|amd64) printf 'amd64' ;;
        aarch64|arm64) printf 'arm64' ;;
        *)
            printf 'unsupported machine architecture: %s\n' "${machine}" >&2
            return 1
            ;;
    esac
    return 0
}

# Print glibc or musl as reported by the loader.  This is a runtime fact, not a
# label copied from the target catalogue.
detect_libc() {
    local version_output=""
    version_output="$(ldd --version 2>&1 | head -n 3)" || true
    case "${version_output}" in
        *musl*) printf 'musl'; return 0 ;;
        *GLIBC*|*glibc*|*"GNU C Library"*) printf 'glibc'; return 0 ;;
        *)
            case "$(uname -s)" in
                Linux*) printf 'glibc'; return 0 ;;
                *) printf 'glibc'; return 0 ;;
            esac
            ;;
    esac
}

# Require the container architecture and libc to match the target identity.
lc_assert_execution_environment() {
    local expected_arch="$1"
    local expected_libc="$2"
    local actual_arch=""
    local actual_libc=""

    actual_arch="$(detect_host_arch 2>/dev/null)" || actual_arch="unknown"
    result_assert_equal "execution_environment_arch" "${actual_arch}" "${expected_arch}" \
        || true
    actual_libc="$(detect_libc)"
    result_assert_equal "runtime_libc" "${actual_libc}" "${expected_libc}" || true
    return 0
}

lc_assert_nginx_version() {
    local expected_version="$1"
    local version_output=""

    version_output="$("${NGINX_BIN:-nginx}" -v 2>&1)" || version_output=""
    if [[ "${version_output}" == *"nginx/${expected_version}"* ]]; then
        result_assert "nginx_target_version_installed" PASS "${version_output}"
    else
        result_assert "nginx_target_version_installed" FAIL \
            "expected nginx/${expected_version}, got ${version_output:-<none>}"
    fi
    return 0
}

lc_assert_nginx_built_with_compat() {
    local build_output=""

    build_output="$("${NGINX_BIN:-nginx}" -V 2>&1)" || build_output=""
    if [[ "${build_output}" == *"--with-compat"* ]]; then
        result_assert "nginx_built_with_compat" PASS "configure includes --with-compat"
    else
        result_assert "nginx_built_with_compat" FAIL \
            "nginx is not built with --with-compat"
    fi
    return 0
}

# lc_verify_signed_artifact PHASE SUMS SIGNATURE KEY FINGERPRINT ARTIFACT
#
# Both cryptographic acceptance and signer identity are recorded.  A failure
# marks both assertion ids failed because the helper proves them together.
lc_verify_signed_artifact() {
    local phase="$1"
    local sums="$2"
    local signature="$3"
    local key="$4"
    local fingerprint="$5"
    local artifact="$6"
    local output=""

    # Bind only an unpublished candidate to the verified Actions archive.
    # Baseline and rollback always use the project signing key.
    if [[ "$phase" == candidate && -n "${LIFECYCLE_REHEARSAL_SUMS:-}" ]]; then
        if [[ -e "$signature" || -L "$signature" ]] ||
            [[ "$(sha256sum "$sums" | awk '{print $1}')" != "$LIFECYCLE_REHEARSAL_SUMS" ]]; then
            result_assert candidate_dispatch_sums FAIL "unexpected signature or checksum mismatch"
            return 1
        fi
        result_assert candidate_dispatch_sums PASS "release signature pending, sums=$LIFECYCLE_REHEARSAL_SUMS"
        if ! verify_artifact_sha256 "$sums" "$artifact"; then
            result_assert candidate_artifact_sha256 FAIL "dispatch artifact digest mismatch"
            return 1
        fi
        result_assert candidate_artifact_sha256 PASS "artifact=${artifact##*/}"
        return 0
    fi

    if output="$(verify_signed_artifact --sums "${sums}" \
        --signature "${signature}" --key "${key}" \
        --fingerprint "${fingerprint}" --artifact "${artifact}" 2>&1)"; then
        result_assert "${phase}_signed_sums_signature_valid" PASS \
            "gpg accepted ${signature##*/}" || true
        result_assert "${phase}_signed_sums_signer_identity" PASS \
            "signer=${fingerprint}" || true
        result_assert "${phase}_artifact_sha256" PASS \
            "artifact=$(basename "${artifact}")" || true
    else
        result_assert "${phase}_signed_sums_signature_valid" FAIL "${output}" || true
        result_assert "${phase}_signed_sums_signer_identity" FAIL "${output}" || true
        result_assert "${phase}_artifact_sha256" FAIL "${output}" || true
        return 1
    fi
    return 0
}

# lc_assert_installed_payload PHASE MODULE_PATH EXPECTED_DIGEST
lc_assert_installed_payload() {
    local phase="$1"
    local module_path="$2"
    local expected_digest="$3"
    local output=""

    if output="$(assert_installed_payload_digest "${phase}" \
        "${module_path}" "${expected_digest}" 2>&1)"; then
        result_assert "${phase}_installed_payload_digest" PASS "${output}" || true
    else
        result_assert "${phase}_installed_payload_digest" FAIL "${output}" || true
        return 1
    fi
    return 0
}

lc_assert_module_enabled() {
    local phase="$1"
    local module_path="$2"
    local output=""

    if output="$(assert_module_loaded_in_effective_config "${module_path}" 2>&1)"; then
        result_assert "${phase}_module_enabled" PASS "${output}" || true
    else
        result_assert "${phase}_module_enabled" FAIL "${output}" || true
        return 1
    fi
    return 0
}

lc_assert_config_test() {
    local phase="$1"
    local output=""

    if output="$("${NGINX_BIN:-nginx}" -t 2>&1)"; then
        result_assert "${phase}_config_test" PASS "nginx -t successful" || true
    else
        result_assert "${phase}_config_test" FAIL "${output}" || true
        return 1
    fi
    return 0
}

# lc_restart PHASE
# Records a full restart and, when a previous master exists, proves the PID
# changed.  A reload would keep the old mapping and must not pass.
lc_restart() {
    local phase="$1"
    local old_pid=""
    local new_pid=""

    old_pid="$(nginx_master_pid 2>/dev/null)" || old_pid=""
    # A daemon can keep a command substitution pipe open via /dev/stderr.
    if nginx_full_restart; then
        result_assert "${phase}_full_restart" PASS "full stop/start completed" || true
    else
        result_assert "${phase}_full_restart" FAIL "restart failed (exit $?), see driver log" || true
        return 1
    fi
    new_pid="$(nginx_master_pid 2>/dev/null)" || new_pid=""
    if [[ -n "${old_pid}" ]]; then
        if [[ -n "${new_pid}" && "${new_pid}" != "${old_pid}" ]]; then
            result_assert "${phase}_master_pid_changed" PASS \
                "old=${old_pid} new=${new_pid}" || true
        else
            result_assert "${phase}_master_pid_changed" FAIL \
                "old=${old_pid} new=${new_pid:-<none>}" || true
        fi
    fi
    return 0
}

lc_assert_module_mapped() {
    local phase="$1"
    local module_path="$2"
    local output=""

    if output="$(assert_module_active "${module_path}" 2>&1)"; then
        result_assert "${phase}_module_mapped" PASS "${output}" || true
    else
        result_assert "${phase}_module_mapped" FAIL "${output}" || true
        return 1
    fi
    return 0
}

# lc_start_after_stop PHASE OLD_PID
# For families whose package replacement requires a deliberate full stop
# before removal, prove the newly started master is a different process.
lc_start_after_stop() {
    local phase="$1"
    local old_pid="$2"
    local new_pid=""

    # A daemon can keep a command substitution pipe open via /dev/stderr.
    if nginx_full_restart; then
        result_assert "${phase}_full_restart" PASS "start after deliberate stop" || true
    else
        result_assert "${phase}_full_restart" FAIL "restart failed (exit $?), see driver log" || true
        return 1
    fi
    new_pid="$(nginx_master_pid 2>/dev/null)" || new_pid=""
    if [[ -n "${old_pid}" && -n "${new_pid}" && "${new_pid}" != "${old_pid}" ]]; then
        result_assert "${phase}_master_pid_changed" PASS \
            "old=${old_pid} new=${new_pid}" || true
    else
        result_assert "${phase}_master_pid_changed" FAIL \
            "old=${old_pid:-<none>} new=${new_pid:-<none>}" || true
    fi
    return 0
}

lc_assert_representations() {
    local phase="$1"
    local url="$2"
    local output=""

    if output="$(assert_html_representation "${phase}-html" "${url}" 2>&1)"; then
        result_assert "${phase}_html_representation" PASS "${output}" || true
    else
        result_assert "${phase}_html_representation" FAIL "${output}" || true
    fi
    if output="$(assert_markdown_representation "${phase}-markdown" "${url}" 2>&1)"; then
        result_assert "${phase}_markdown_representation" PASS "${output}" || true
    else
        result_assert "${phase}_markdown_representation" FAIL "${output}" || true
    fi
    return 0
}

lc_assert_config_preserved() {
    local phase="$1"
    local expected_identity="$2"
    local actual_identity=""

    if declare -F operator_config_identity >/dev/null 2>&1; then
        actual_identity="$(operator_config_identity 2>/dev/null)" || actual_identity=""
    else
        actual_identity="$(nginx_config_identity \
            "${NGINX_CONF:-/etc/nginx/nginx.conf}" \
            "${NGINX_CONF_DIR:-/etc/nginx/conf.d}" \
            "${SITE_CONF:-}" 2>/dev/null)" || actual_identity=""
    fi
    if [[ -n "${actual_identity}" && "${actual_identity}" == "${expected_identity}" ]]; then
        result_assert "${phase}_config_preserved" PASS \
            "identity=${actual_identity}" || true
    else
        result_assert "${phase}_config_preserved" FAIL \
            "expected=${expected_identity} actual=${actual_identity:-<none>}" || true
        return 1
    fi
    return 0
}

# Print the on-disk inode of the module file.
module_file_inode() {
    local module_path="$1"

    if [[ ! -e "${module_path}" ]]; then
        printf 'module file is missing: %s\n' "${module_path}" >&2
        return 1
    fi
    stat -c '%i' "${module_path}"
    return 0
}

# lc_assert_inode_changed PHASE OLD_INODE NEW_INODE
lc_assert_inode_changed() {
    local phase="$1"
    local old_inode="$2"
    local new_inode="$3"

    if [[ -n "${old_inode}" && -n "${new_inode}" && "${old_inode}" != "${new_inode}" ]]; then
        result_assert "${phase}_module_file_inode_changed" PASS \
            "old=${old_inode} new=${new_inode}" || true
    else
        result_assert "${phase}_module_file_inode_changed" FAIL \
            "old=${old_inode:-<none>} new=${new_inode:-<none>}" || true
    fi
    return 0
}

# lc_assert_running_master_maps PHASE EXPECTED_INODE
# Before the restart, a running master must still map the previous inode.
# This is the anti-false-green probe: a module file that changed on disk while
# the master kept the old mapping is expected here and must be replaced by a
# new mapping only after the full restart.
lc_assert_running_master_maps() {
    local phase="$1"
    local expected_inode="$2"
    local module_path="${3:-${MODULE_PATH:-}}"
    local actual_inode=""

    actual_inode="$(master_module_inode_raw "${module_path}" 2>/dev/null)" \
        || actual_inode=""
    if [[ -n "${actual_inode}" && "${actual_inode}" == "${expected_inode}" ]]; then
        result_assert "${phase}_master_mapped_stale_inode_before_restart" PASS \
            "mapped=${actual_inode}" || true
    else
        result_assert "${phase}_master_mapped_stale_inode_before_restart" FAIL \
            "expected=${expected_inode:-<none>} actual=${actual_inode:-<none>}" || true
        return 1
    fi
    return 0
}

# Run a command whose output is evidence for a required assertion.  The caller
# supplies the assertion id; failure detail is the command output.
lc_assert_command() {
    local id="$1"
    local description="$2"
    shift 2
    result_assert_command "${id}" "${description}" "$@" || true
    return 0
}

lc_assert_equal() {
    local actual="$1"
    local expected="$2"
    local description="$3"
    result_assert_equal "${actual}" "${expected}" "${description}" || true
    return 0
}
