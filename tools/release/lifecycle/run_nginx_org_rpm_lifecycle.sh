#!/usr/bin/env bash
# nginx.org RPM lifecycle driver for AlmaLinux 9 qualification containers.
#
# Target-selection trap (recorded in the Week 4 report): nginx.org serves
# AlmaLinux 9 packages from the RHEL-derivative tree,
#   https://nginx.org/packages/rhel/9/$basearch/
# The synthetic path packages/almalinux/9/ returns 404.  The driver asserts
# the selected repository path and never retries the almalinux path.
#
# The lifecycle keeps the running master alive across the RPM upgrade so the
# stale mapping can be observed before the full restart:
#   baseline install -> candidate upgrade (old master still maps old inode)
#   -> full restart -> loaded-module verification -> requests -> downgrade
#   -> full restart -> baseline runtime verification -> cleanup
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib/assert_representation.sh
source "${SCRIPT_DIR}/lib/assert_representation.sh"
# shellcheck source=lib/package_helpers.sh
source "${SCRIPT_DIR}/lib/package_helpers.sh"
# shellcheck source=lib/artifact_verify.sh
source "${SCRIPT_DIR}/lib/artifact_verify.sh"
# shellcheck source=lib/rpm_helpers.sh
source "${SCRIPT_DIR}/lib/rpm_helpers.sh"
# shellcheck source=lib/lifecycle_core.sh
source "${SCRIPT_DIR}/lib/lifecycle_core.sh"
# shellcheck source=lib/result_record.sh
source "${SCRIPT_DIR}/lib/result_record.sh"

# Phase labels and assertion ids appear in every lifecycle step and in the
# per-target result record.  Keep one definition so a rename cannot leave a
# driver writing a label that no assertion reads.
readonly PHASE_BASELINE="${PHASE_BASELINE}"
readonly PHASE_CANDIDATE="${PHASE_CANDIDATE}"
readonly PHASE_ROLLBACK="${PHASE_ROLLBACK}"
readonly ASSERT_CLEANUP_COMPLETED="${ASSERT_CLEANUP_COMPLETED}"

PACKAGE_NAME="nginx-module-markdown-for-agents"
NGINX_PACKAGE="nginx"

usage() {
    cat >&2 <<'EOF'
usage: run_nginx_org_rpm_lifecycle.sh \
  --baseline-rpm FILE --baseline-sums FILE \
  --candidate-rpm FILE --candidate-sums FILE \
  --baseline-signature FILE --candidate-signature FILE \
  --release-key FILE --signer-fingerprint HEX \
  --result-json FILE --target-id ID \
  [--image IMAGE] [--arch amd64|arm64] [--execution-class native|emulated] \
  [--nginx-version VER] [--nginx-epoch N] [--cleanup] \
  [--reproduction-command CMD] [--log-path FILE] \
  [--listen-port PORT] [--url URL] [--module-path PATH]

Run as root inside a disposable AlmaLinux 9 container.  The nginx.org
repository must be selected from packages/rhel/9, never packages/almalinux/9.
EOF
    return 0
}

BASELINE_RPM=""
CANDIDATE_RPM=""
BASELINE_SUMS=""
CANDIDATE_SUMS=""
BASELINE_SIGNATURE=""
CANDIDATE_SIGNATURE=""
RELEASE_KEY=""
SIGNER_FINGERPRINT=""
RESULT_JSON=""
TARGET_ID=""
IMAGE="almalinux:9"
ARCH=""
EXECUTION_CLASS=""
NGINX_VERSION="1.30.7"
NGINX_EPOCH="2"
CLEANUP="false"
REPRODUCTION_COMMAND=""
LOG_PATH=""
LISTEN_PORT="8080"
URL=""
MODULE_PATH="/usr/lib64/nginx/modules/ngx_http_markdown_filter_module.so"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --baseline-rpm) BASELINE_RPM="${2:-}"; shift 2 ;;
        --candidate-rpm) CANDIDATE_RPM="${2:-}"; shift 2 ;;
        --baseline-sums) BASELINE_SUMS="${2:-}"; shift 2 ;;
        --candidate-sums) CANDIDATE_SUMS="${2:-}"; shift 2 ;;
        --baseline-signature) BASELINE_SIGNATURE="${2:-}"; shift 2 ;;
        --candidate-signature) CANDIDATE_SIGNATURE="${2:-}"; shift 2 ;;
        --release-key) RELEASE_KEY="${2:-}"; shift 2 ;;
        --signer-fingerprint) SIGNER_FINGERPRINT="${2:-}"; shift 2 ;;
        --result-json) RESULT_JSON="${2:-}"; shift 2 ;;
        --target-id) TARGET_ID="${2:-}"; shift 2 ;;
        --image) IMAGE="${2:-}"; shift 2 ;;
        --arch) ARCH="${2:-}"; shift 2 ;;
        --execution-class) EXECUTION_CLASS="${2:-}"; shift 2 ;;
        --nginx-version) NGINX_VERSION="${2:-}"; shift 2 ;;
        --nginx-epoch) NGINX_EPOCH="${2:-}"; shift 2 ;;
        --cleanup) CLEANUP="true"; shift ;;
        --reproduction-command) REPRODUCTION_COMMAND="${2:-}"; shift 2 ;;
        --log-path) LOG_PATH="${2:-}"; shift 2 ;;
        --listen-port) LISTEN_PORT="${2:-}"; shift 2 ;;
        --url) URL="${2:-}"; shift 2 ;;
        --module-path) MODULE_PATH="${2:-}"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) usage; exit 2 ;;
    esac
done

case "${LISTEN_PORT}" in
    ''|*[!0-9]*)
        printf 'unsupported --listen-port: %s\n' "${LISTEN_PORT}" >&2
        exit 2
        ;;
    *) : ;;
esac
URL="${URL:-http://127.0.0.1:${LISTEN_PORT}/}"

if [[ -z "${BASELINE_RPM}" || -z "${CANDIDATE_RPM}" \
    || -z "${BASELINE_SUMS}" || -z "${CANDIDATE_SUMS}" ]]; then
    usage
    exit 2
fi
if [[ -n "${RESULT_JSON}" && -z "${TARGET_ID}" ]]; then
    printf -- '--result-json requires --target-id\n' >&2
    exit 2
fi
if [[ -z "${RESULT_JSON}" ]]; then
    printf 'run_nginx_org_rpm_lifecycle.sh requires --result-json for qualification evidence\n' >&2
    exit 2
fi

if [[ -n "${RESULT_JSON}" ]]; then
    ARCH="${ARCH:-$(detect_host_arch)}"
    if [[ -z "${EXECUTION_CLASS}" ]]; then
        if [[ "${ARCH}" == "$(detect_host_arch)" ]]; then
            EXECUTION_CLASS="native"
        else
            EXECUTION_CLASS="emulated"
        fi
    fi
    case "${EXECUTION_CLASS}" in
        native|emulated) ;;
        *)
            printf 'unsupported --execution-class: %s\n' "${EXECUTION_CLASS}" >&2
            exit 2
            ;;
    esac
    result_init "${TARGET_ID}" "nginx-org-rpm" "${ARCH}" "${EXECUTION_CLASS}" \
        "${RESULT_JSON}"
    result_meta image "${IMAGE}"
    result_meta nginx_origin "nginx.org"
    result_meta nginx_version "${NGINX_VERSION}"
    result_meta artifact_family "rpm"
    result_meta reproduction_command "${REPRODUCTION_COMMAND}"
    result_meta log_path "${LOG_PATH}"
    lc_assert_execution_environment "${ARCH}" "glibc"
fi

if [[ ! -f /.dockerenv && ! -f /run/.containerenv \
    && "${LIFECYCLE_CONTAINER:-}" != "1" ]]; then
    printf 'refusing to run: no disposable-container marker found\n' >&2
    if [[ -n "${RESULT_JSON}" ]]; then
        result_block "not running inside a disposable container"
        result_finalize 2
        exit $?
    fi
    exit 2
fi
[[ "${EUID}" -eq 0 ]] || {
    echo "run as root in a disposable container" >&2
    exit 2
}
BASELINE_RPM="$(cd "$(dirname "${BASELINE_RPM}")" && pwd)/$(basename "${BASELINE_RPM}")"
CANDIDATE_RPM="$(cd "$(dirname "${CANDIDATE_RPM}")" && pwd)/$(basename "${CANDIDATE_RPM}")"

NGINX_CONF="/etc/nginx/nginx.conf"
SITE_CONF="/etc/nginx/conf.d/markdown-lifecycle.conf"
CONFIG_ID=""
BASELINE_INODE=""

operator_config_identity() {
    nginx_config_identity "${NGINX_CONF}" "/etc/nginx/conf.d" "${SITE_CONF}"
    return $?
}

verify_phase_signature() {
    local phase="$1"
    local sums="$2"
    local signature="$3"
    local artifact="$4"

    if [[ -z "${signature}" || -z "${RELEASE_KEY}" \
        || -z "${SIGNER_FINGERPRINT}" ]]; then
        result_assert "${phase}_signed_sums_signature_valid" FAIL \
            "signature inputs were not supplied" || true
        result_assert "${phase}_signed_sums_signer_identity" FAIL \
            "signature inputs were not supplied" || true
        result_assert "${phase}_artifact_sha256" FAIL \
            "signature inputs were not supplied" || true
        return 1
    fi
    lc_verify_signed_artifact "${phase}" "${sums}" "${signature}" \
        "${RELEASE_KEY}" "${SIGNER_FINGERPRINT}" "${artifact}" || return 1
    return 0
}

assert_repo_uses_rhel_tree() {
    local repo_file="/etc/yum.repos.d/nginx-org-lifecycle.repo"
    local base_url=""

    if [[ ! -r "${repo_file}" ]]; then
        result_assert "nginx_repo_rhel_tree_selected" FAIL \
            "repository file is missing: ${repo_file}" || true
        return 1
    fi
    base_url="$(sed -n 's/^baseurl=//p' "${repo_file}" | head -n 1)"
    case "${base_url}" in
        *"/packages/rhel/9/"*)
            result_assert "nginx_repo_rhel_tree_selected" PASS \
                "baseurl=${base_url}" || true
            ;;
        *)
            result_assert "nginx_repo_rhel_tree_selected" FAIL \
                "expected packages/rhel/9, got ${base_url:-<none>}" || true
            return 1
            ;;
    esac
    return 0
}

assert_rpm_payload() {
    local phase="$1"
    local rpm_file="$2"
    local payload_digest=""

    payload_digest="$(rpm_payload_module_sha256 "${rpm_file}" "${MODULE_PATH}")" \
        || payload_digest=""
    assert_installed_payload_digest "${phase}" "${MODULE_PATH}" "${payload_digest}"
    return $?
}

install_and_verify() {
    local phase="$1"
    local rpm_file="$2"
    local sums="$3"
    local signature="$4"
    local verify_output=""
    local identity=""

    if ! verify_phase_signature "${phase}" "${sums}" "${signature}" "${rpm_file}"; then
        return 1
    fi
    if ! dnf install -y "${rpm_file}" >/dev/null; then
        result_assert "${phase}_install_identity" FAIL "dnf install failed" || true
        return 1
    fi
    verify_output="$(assert_rpm_matches_file "${PACKAGE_NAME}" "${rpm_file}" 2>&1)" \
        || verify_output=""
    identity="$(installed_rpm_nvra "${PACKAGE_NAME}" 2>/dev/null)" || identity=""
    if [[ -z "${verify_output}" || -z "${identity}" ]]; then
        result_assert "${phase}_install_identity" FAIL \
            "installed RPM does not match ${rpm_file##*/}" || true
        return 1
    fi
    result_assert "${phase}_install_identity" PASS "${identity}" || true
    if ! assert_rpm_verify_clean "${PACKAGE_NAME}" >/dev/null 2>&1; then
        result_assert "${phase}_rpm_verify_clean" FAIL "rpm -V reported changes" || true
        return 1
    fi
    result_assert "${phase}_rpm_verify_clean" PASS "rpm -V clean" || true
    if ! assert_rpm_payload "${phase}" "${rpm_file}"; then
        result_assert "${phase}_installed_payload_digest" FAIL \
            "installed module is not the RPM payload" || true
        return 1
    fi
    result_assert "${phase}_installed_payload_digest" PASS \
        "installed module digest equals RPM payload" || true
    return 0
}

cleanup_after_rollback() {
    local output=""

    printf '\n=== cleanup ===\n' >&2
    nginx_full_stop || {
        result_assert "${ASSERT_CLEANUP_COMPLETED}" FAIL "nginx did not stop" || true
        return 1
    }
    rm -f "${SITE_CONF}"
    disable_load_module_line "${NGINX_CONF}" "${MODULE_PATH}"
    if ! output="$(nginx -t 2>&1)"; then
        result_assert "${ASSERT_CLEANUP_COMPLETED}" FAIL \
            "nginx -t failed after cleanup: ${output}" || true
        return 1
    fi
    if ! dnf remove -y "${PACKAGE_NAME}" >/dev/null 2>&1; then
        result_assert "${ASSERT_CLEANUP_COMPLETED}" FAIL "RPM removal failed" || true
        return 1
    fi
    if installed_rpm_nvra "${PACKAGE_NAME}" >/dev/null 2>&1; then
        result_assert "${ASSERT_CLEANUP_COMPLETED}" FAIL \
            "package ${PACKAGE_NAME} is still installed" || true
        return 1
    fi
    if ! assert_file_absent "${MODULE_PATH}" >/dev/null 2>&1; then
        result_assert "${ASSERT_CLEANUP_COMPLETED}" FAIL "module file remains" || true
        return 1
    fi
    if ! assert_no_load_module_line "${NGINX_CONF}" "${MODULE_PATH}" \
        >/dev/null 2>&1; then
        result_assert "${ASSERT_CLEANUP_COMPLETED}" FAIL "load_module line remains" || true
        return 1
    fi
    result_assert "${ASSERT_CLEANUP_COMPLETED}" PASS \
        "RPM, module file, site config, and load_module line removed" || true
    return 0
}

printf '\n=== prepare nginx.org RPM repository ===\n' >&2
if ! install_http_client_rpm; then
    result_block "cannot install curl/gnupg2 dependencies"
    result_finalize 2
    exit $?
fi
dnf install -y cpio procps-ng >/dev/null
configure_nginx_org_rpm_repo || {
    result_assert "nginx_repo_rhel_tree_selected" FAIL \
        "cannot configure the nginx.org repository" || true
    result_finalize 1
    exit $?
}
assert_repo_uses_rhel_tree || true
install_nginx_org_rpm "${NGINX_VERSION}" || {
    result_finalize 1
    exit $?
}
lc_assert_nginx_version "${NGINX_VERSION}"
installed_epoch="$(rpm -q --qf '%{EPOCH}' "${NGINX_PACKAGE}" 2>/dev/null)" \
    || installed_epoch=""
result_assert_equal "baseline_nginx_package_epoch" "${installed_epoch}" "${NGINX_EPOCH}"

printf '\n=== baseline: install and verify ===\n' >&2
install_and_verify "${PHASE_BASELINE}" "${BASELINE_RPM}" "${BASELINE_SUMS}" \
    "${BASELINE_SIGNATURE}" || lifecycle_fail "baseline install and verification"
ensure_module_enabled "${MODULE_PATH}" "${NGINX_CONF}" "${SITE_CONF}" \
    "/usr/share/nginx/html" "${LISTEN_PORT}"
lc_assert_module_enabled "${PHASE_BASELINE}" "${MODULE_PATH}" \
    || lifecycle_fail "baseline module enablement"
lc_assert_config_test "${PHASE_BASELINE}" || lifecycle_fail "baseline nginx -t"
lc_restart "${PHASE_BASELINE}" || lifecycle_fail "baseline restart"
lc_assert_module_mapped "${PHASE_BASELINE}" "${MODULE_PATH}" \
    || lifecycle_fail "baseline module mapping"
CONFIG_ID="$(operator_config_identity)"
BASELINE_INODE="$(module_file_inode "${MODULE_PATH}")"
lc_assert_representations "${PHASE_BASELINE}" "${URL}"

printf '\n=== upgrade: baseline -> candidate ===\n' >&2
install_and_verify "${PHASE_CANDIDATE}" "${CANDIDATE_RPM}" "${CANDIDATE_SUMS}" \
    "${CANDIDATE_SIGNATURE}" || lifecycle_fail "candidate install and verification"
CANDIDATE_INODE="$(module_file_inode "${MODULE_PATH}")"
lc_assert_inode_changed "${PHASE_CANDIDATE}" "${BASELINE_INODE}" "${CANDIDATE_INODE}"
lc_assert_running_master_maps "${PHASE_CANDIDATE}" "${BASELINE_INODE}" "${MODULE_PATH}" \
    || lifecycle_fail "candidate stale mapping probe"
BASELINE_PAYLOAD="$(rpm_payload_module_sha256 "${BASELINE_RPM}" "${MODULE_PATH}")" \
    || BASELINE_PAYLOAD=""
CANDIDATE_PAYLOAD="$(rpm_payload_module_sha256 "${CANDIDATE_RPM}" "${MODULE_PATH}")" \
    || CANDIDATE_PAYLOAD=""
if [[ -z "${BASELINE_PAYLOAD}" || -z "${CANDIDATE_PAYLOAD}" \
    || "${BASELINE_PAYLOAD}" == "${CANDIDATE_PAYLOAD}" ]]; then
    result_assert "candidate_payload_differs_from_baseline" FAIL \
        "baseline and candidate module payloads are identical or unreadable" || true
else
    result_assert "candidate_payload_differs_from_baseline" PASS \
        "candidate module payload differs from baseline" || true
fi
lc_assert_module_enabled "${PHASE_CANDIDATE}" "${MODULE_PATH}" \
    || lifecycle_fail "candidate module enablement"
lc_assert_config_test "${PHASE_CANDIDATE}" || lifecycle_fail "candidate nginx -t"
lc_restart "${PHASE_CANDIDATE}" || lifecycle_fail "candidate restart"
lc_assert_module_mapped "${PHASE_CANDIDATE}" "${MODULE_PATH}" \
    || lifecycle_fail "candidate module mapping"
lc_assert_config_preserved "${PHASE_CANDIDATE}" "${CONFIG_ID}" \
    || lifecycle_fail "operator configuration changed after candidate install"
lc_assert_representations "${PHASE_CANDIDATE}" "${URL}"

printf '\n=== rollback: candidate -> baseline ===\n' >&2
if ! verify_phase_signature "${PHASE_ROLLBACK}" "${BASELINE_SUMS}" \
    "${BASELINE_SIGNATURE}" "${BASELINE_RPM}"; then
    lifecycle_fail "rollback artifact verification"
fi
ROLLBACK_INSTALL_RECORDED="false"
if ! install_rpm_downgrade "${BASELINE_RPM}"; then
    result_assert "rollback_install_identity" FAIL "RPM downgrade failed" || true
    ROLLBACK_INSTALL_RECORDED="true"
    lifecycle_fail "rollback install"
fi
ROLLBACK_INODE="$(module_file_inode "${MODULE_PATH}")"
lc_assert_inode_changed "${PHASE_ROLLBACK}" "${CANDIDATE_INODE}" "${ROLLBACK_INODE}"
lc_assert_running_master_maps "${PHASE_ROLLBACK}" "${CANDIDATE_INODE}" "${MODULE_PATH}" \
    || lifecycle_fail "rollback stale mapping probe"
if [[ "${ROLLBACK_INSTALL_RECORDED}" == "false" ]]; then
    ROLLBACK_IDENTITY="$(installed_rpm_nvra "${PACKAGE_NAME}" 2>/dev/null)" \
        || ROLLBACK_IDENTITY=""
    if [[ -n "${ROLLBACK_IDENTITY}" \
        && "${ROLLBACK_IDENTITY}" == "$(rpm_file_nvra "${BASELINE_RPM}")" ]]; then
        result_assert "rollback_install_identity" PASS "${ROLLBACK_IDENTITY}" || true
    else
        result_assert "rollback_install_identity" FAIL \
            "installed=${ROLLBACK_IDENTITY:-<none>}" || true
        lifecycle_fail "rollback package identity"
    fi
fi
if assert_rpm_verify_clean "${PACKAGE_NAME}" >/dev/null 2>&1; then
    result_assert "rollback_rpm_verify_clean" PASS "rpm -V clean" || true
else
    result_assert "rollback_rpm_verify_clean" FAIL "rpm -V reported changes" || true
fi
ROLLBACK_DIGEST="$(rpm_payload_module_sha256 "${BASELINE_RPM}" "${MODULE_PATH}")" \
    || ROLLBACK_DIGEST=""
if assert_installed_payload_digest "${PHASE_ROLLBACK}" "${MODULE_PATH}" \
    "${ROLLBACK_DIGEST}" >/dev/null 2>&1; then
    result_assert "rollback_installed_payload_digest" PASS \
        "rollback module digest equals baseline payload" || true
else
    result_assert "rollback_installed_payload_digest" FAIL \
        "rollback module digest does not equal baseline payload" || true
    lifecycle_fail "rollback payload mismatch"
fi
lc_assert_module_enabled "${PHASE_ROLLBACK}" "${MODULE_PATH}" \
    || lifecycle_fail "rollback module enablement"
lc_assert_config_test "${PHASE_ROLLBACK}" || lifecycle_fail "rollback nginx -t"
lc_restart "${PHASE_ROLLBACK}" || lifecycle_fail "rollback restart"
lc_assert_module_mapped "${PHASE_ROLLBACK}" "${MODULE_PATH}" \
    || lifecycle_fail "rollback module mapping"
lc_assert_config_preserved "${PHASE_ROLLBACK}" "${CONFIG_ID}" \
    || lifecycle_fail "operator configuration changed after rollback"
lc_assert_representations "${PHASE_ROLLBACK}" "${URL}"

if [[ "${CLEANUP}" == "true" ]]; then
    cleanup_after_rollback || lifecycle_fail "cleanup"
fi

if ! lifecycle_ok; then
    printf '\nlifecycle scenario FAILED (%s required check(s) failed)\n' \
        "${LIFECYCLE_FAILURES}" >&2
    result_finalize 1
    exit $?
fi
printf '\nlifecycle scenario PASSED\n'
result_finalize 0
exit $?
