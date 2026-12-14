#!/usr/bin/env bash
# Ubuntu-native DEB lifecycle driver.
#
# This is not the nginx.org DEB flow.  NGINX comes from the Ubuntu archive at
# the pinned package revision, and the module package enables itself through
# /etc/nginx/modules-enabled/50-mod-markdown.conf (the Ubuntu nginx.conf
# includes that directory).  Adding a second main-context load_module line
# would make nginx -t fail with a duplicate module, so this driver asserts the
# package-provided symlink instead of editing nginx.conf.
#
# Package replacement needs a deliberate full stop: the package removal path
# removes the modules-enabled link, and a running master would keep the old
# mapping.  The new master must be a different PID after the start.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib/assert_representation.sh
source "${SCRIPT_DIR}/lib/assert_representation.sh"
# shellcheck source=lib/package_helpers.sh
source "${SCRIPT_DIR}/lib/package_helpers.sh"
# shellcheck source=lib/artifact_verify.sh
source "${SCRIPT_DIR}/lib/artifact_verify.sh"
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

PACKAGE_NAME="nginx-module-markdown-for-agents-ubuntu"
MODULES_AVAILABLE="/usr/share/nginx/modules-available/mod-markdown.conf"
MODULES_ENABLED_LINK="/etc/nginx/modules-enabled/50-mod-markdown.conf"

usage() {
    cat >&2 <<'EOF'
usage: run_ubuntu_native_deb_lifecycle.sh \
  --baseline-deb FILE --baseline-sums FILE \
  --candidate-deb FILE --candidate-sums FILE \
  --baseline-signature FILE --candidate-signature FILE \
  --release-key FILE --signer-fingerprint HEX \
  --result-json FILE --target-id ID \
  --ubuntu-suite 24.04|26.04 --nginx-revision REV --nginx-abi ABI \
  [--nginx-upstream-version VER] [--image IMAGE] [--arch amd64|arm64] \
  [--execution-class native|emulated] [--cleanup] \
  [--reproduction-command CMD] [--log-path FILE] \
  [--listen-port PORT] [--url URL] [--module-path PATH]

Run as root inside a disposable Ubuntu container.  The exact Ubuntu NGINX
package revision must be available from the archive; when it is not, the
target is BLOCKED rather than silently accepting a different revision.
EOF
    return 0
}

BASELINE_DEB=""
CANDIDATE_DEB=""
BASELINE_SUMS=""
CANDIDATE_SUMS=""
BASELINE_SIGNATURE=""
CANDIDATE_SIGNATURE=""
RELEASE_KEY=""
SIGNER_FINGERPRINT=""
RESULT_JSON=""
TARGET_ID=""
IMAGE="ubuntu:24.04"
ARCH=""
EXECUTION_CLASS=""
UBUNTU_SUITE=""
NGINX_REVISION=""
NGINX_ABI=""
NGINX_UPSTREAM_VERSION=""
CLEANUP="false"
REPRODUCTION_COMMAND=""
LOG_PATH=""
LISTEN_PORT="8080"
URL=""
MODULE_PATH="/usr/lib/nginx/modules/ngx_http_markdown_filter_module.so"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --baseline-deb) BASELINE_DEB="${2:-}"; shift 2 ;;
        --candidate-deb) CANDIDATE_DEB="${2:-}"; shift 2 ;;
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
        --ubuntu-suite) UBUNTU_SUITE="${2:-}"; shift 2 ;;
        --nginx-revision) NGINX_REVISION="${2:-}"; shift 2 ;;
        --nginx-abi) NGINX_ABI="${2:-}"; shift 2 ;;
        --nginx-upstream-version) NGINX_UPSTREAM_VERSION="${2:-}"; shift 2 ;;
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

if [[ -z "${BASELINE_DEB}" || -z "${CANDIDATE_DEB}" \
    || -z "${BASELINE_SUMS}" || -z "${CANDIDATE_SUMS}" \
    || -z "${UBUNTU_SUITE}" || -z "${NGINX_REVISION}" || -z "${NGINX_ABI}" ]]; then
    usage
    exit 2
fi
if [[ -z "${RESULT_JSON}" || -z "${TARGET_ID}" ]]; then
    printf 'run_ubuntu_native_deb_lifecycle.sh requires --result-json and --target-id\n' >&2
    exit 2
fi
NGINX_UPSTREAM_VERSION="${NGINX_UPSTREAM_VERSION:-${NGINX_REVISION%%-*}}"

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
result_init "${TARGET_ID}" "ubuntu-native-deb" "${ARCH}" "${EXECUTION_CLASS}" \
    "${RESULT_JSON}"
result_meta image "${IMAGE}"
result_meta nginx_origin "ubuntu-archive"
result_meta nginx_version "${NGINX_REVISION}"
result_meta artifact_family "deb"
result_meta reproduction_command "${REPRODUCTION_COMMAND}"
result_meta log_path "${LOG_PATH}"
lc_assert_execution_environment "${ARCH}" "glibc"

if [[ ! -f /.dockerenv && ! -f /run/.containerenv \
    && "${LIFECYCLE_CONTAINER:-}" != "1" ]]; then
    printf 'refusing to run: no disposable-container marker found\n' >&2
    result_block "not running inside a disposable container"
    result_finalize 2
    exit $?
fi
[[ "${EUID}" -eq 0 ]] || {
    echo "run as root in a disposable container" >&2
    exit 2
}
BASELINE_DEB="$(cd "$(dirname "${BASELINE_DEB}")" && pwd)/$(basename "${BASELINE_DEB}")"
CANDIDATE_DEB="$(cd "$(dirname "${CANDIDATE_DEB}")" && pwd)/$(basename "${CANDIDATE_DEB}")"

NGINX_CONF="/etc/nginx/nginx.conf"
SITE_CONF="/etc/nginx/conf.d/markdown-lifecycle.conf"
CONFIG_ID=""
BASELINE_INODE=""

# Ubuntu nginx.conf includes both conf.d and sites-enabled.  Both operator
# surfaces are part of the identity; the harness-owned site file is excluded.
operator_config_identity() {
    local conf_d_identity=""
    local sites_identity=""
    conf_d_identity="$(nginx_config_identity "${NGINX_CONF}" \
        "/etc/nginx/conf.d" "${SITE_CONF}")" || return 1
    sites_identity="$(nginx_config_identity "${NGINX_CONF}" \
        "/etc/nginx/sites-enabled" "")" || return 1
    printf '%s:%s' "${conf_d_identity}" "${sites_identity}"
    return 0
}

verify_phase_signature() {
    local phase="$1"
    local sums="$2"
    local signature="$3"
    local artifact="$4"

    lc_verify_signed_artifact "${phase}" "${sums}" "${signature}" \
        "${RELEASE_KEY}" "${SIGNER_FINGERPRINT}" "${artifact}" || return 1
    return 0
}

assert_ubuntu_release() {
    local actual=""
    actual="$(. /etc/os-release && printf '%s' "${VERSION_ID}")"
    result_assert_equal "ubuntu_release_version" "${actual}" "${UBUNTU_SUITE}"
    return 0
}

assert_modules_enabled_link() {
    local phase="$1"
    local target=""

    if [[ ! -L "${MODULES_ENABLED_LINK}" ]]; then
        result_assert "${phase}_modules_enabled_symlink" FAIL \
            "missing modules-enabled link: ${MODULES_ENABLED_LINK}" || true
        return 1
    fi
    target="$(readlink "${MODULES_ENABLED_LINK}")"
    if [[ "${target}" != "${MODULES_AVAILABLE}" ]]; then
        result_assert "${phase}_modules_enabled_symlink" FAIL \
            "link target ${target} != ${MODULES_AVAILABLE}" || true
        return 1
    fi
    result_assert "${phase}_modules_enabled_symlink" PASS \
        "link -> ${MODULES_AVAILABLE}" || true
    return 0
}

assert_module_payload() {
    local phase="$1"
    local deb="$2"
    local payload_digest=""

    payload_digest="$(deb_payload_module_sha256 "${deb}" "${MODULE_PATH}")" \
        || payload_digest=""
    assert_installed_payload_digest "${phase}" "${MODULE_PATH}" "${payload_digest}"
    return $?
}

install_module_deb() {
    local phase="$1"
    local deb="$2"
    local sums="$3"
    local signature="$4"
    local identity=""
    local version_output=""

    verify_phase_signature "${phase}" "${sums}" "${signature}" "${deb}" \
        || return 1
    if ! apt-get install -y --allow-downgrades "${deb}" >/dev/null; then
        result_assert "${phase}_install_identity" FAIL "apt-get install failed" || true
        return 1
    fi
    version_output="$(assert_package_matches_deb "${PACKAGE_NAME}" "${deb}" 2>&1)" \
        || version_output=""
    identity="$(installed_package_identity "${PACKAGE_NAME}" 2>/dev/null)" \
        || identity=""
    if [[ -z "${version_output}" || -z "${identity}" ]]; then
        result_assert "${phase}_install_identity" FAIL \
            "installed package does not match ${deb##*/}" || true
        return 1
    fi
    result_assert "${phase}_install_identity" PASS "${identity}" || true
    if ! assert_module_payload "${phase}" "${deb}"; then
        result_assert "${phase}_installed_payload_digest" FAIL \
            "installed module is not the package payload" || true
        return 1
    fi
    result_assert "${phase}_installed_payload_digest" PASS \
        "installed module digest equals package payload" || true
    assert_modules_enabled_link "${phase}" || return 1
    return 0
}

stop_before_replacement() {
    local phase="$1"
    local old_pid
    printf '\n=== deliberate stop before package replacement (%s) ===\n' \
        "${phase}" >&2
    old_pid="$(nginx_master_pid 2>/dev/null)" || old_pid=""
    printf '%s' "${old_pid}"
    nginx_full_stop || return 1
    rm -f "${SITE_CONF}"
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
    if ! output="$(nginx -t 2>&1)"; then
        result_assert "${ASSERT_CLEANUP_COMPLETED}" FAIL \
            "nginx -t failed after cleanup: ${output}" || true
        return 1
    fi
    if ! apt-get remove -y "${PACKAGE_NAME}" >/dev/null 2>&1; then
        result_assert "${ASSERT_CLEANUP_COMPLETED}" FAIL "package removal failed" || true
        return 1
    fi
    if installed_package_version "${PACKAGE_NAME}" >/dev/null 2>&1; then
        result_assert "${ASSERT_CLEANUP_COMPLETED}" FAIL \
            "package ${PACKAGE_NAME} is still installed" || true
        return 1
    fi
    if ! assert_file_absent "${MODULE_PATH}" >/dev/null 2>&1; then
        result_assert "${ASSERT_CLEANUP_COMPLETED}" FAIL "module file remains" || true
        return 1
    fi
    if ! assert_file_absent "${MODULES_ENABLED_LINK}" >/dev/null 2>&1; then
        result_assert "${ASSERT_CLEANUP_COMPLETED}" FAIL "modules-enabled link remains" || true
        return 1
    fi
    result_assert "${ASSERT_CLEANUP_COMPLETED}" PASS \
        "package, module file, modules-enabled link, and site config removed" || true
    return 0
}

export DEBIAN_FRONTEND=noninteractive
printf '\n=== prepare Ubuntu native packages ===\n' >&2
apt-get update -qq
apt-get install -y -qq curl ca-certificates gnupg2 >/dev/null
assert_ubuntu_release
if ! apt-get install -y -qq "nginx=${NGINX_REVISION}" >/dev/null 2>&1; then
    result_block "Ubuntu archive does not provide nginx=${NGINX_REVISION}"
    result_finalize 2
    exit $?
fi
DISTRO_NGINX_VERSION="$(dpkg-query -W -f '${Version}' nginx 2>/dev/null)" \
    || DISTRO_NGINX_VERSION=""
result_assert_equal "distro_nginx_package_version" \
    "${DISTRO_NGINX_VERSION}" "${NGINX_REVISION}"
NGINX_VERSION_OUTPUT="$(nginx -v 2>&1)" || NGINX_VERSION_OUTPUT=""
if [[ "${NGINX_VERSION_OUTPUT}" == *"nginx/${NGINX_UPSTREAM_VERSION}"* ]]; then
    result_assert "nginx_upstream_version" PASS "${NGINX_VERSION_OUTPUT}" || true
else
    result_assert "nginx_upstream_version" FAIL \
        "expected nginx/${NGINX_UPSTREAM_VERSION}, got ${NGINX_VERSION_OUTPUT:-<none>}" || true
fi
PROVIDES="$(dpkg-query -W -f '${Provides}' nginx 2>/dev/null)" || PROVIDES=""
case " ${PROVIDES} " in
    *" ${NGINX_ABI} "*)
        result_assert "ubuntu_abi_virtual_package" PASS "nginx provides ${NGINX_ABI}" || true
        ;;
    *)
        result_assert "ubuntu_abi_virtual_package" FAIL \
            "nginx does not provide ${NGINX_ABI}; provides=${PROVIDES:-<none>}" || true
        ;;
esac

printf '\n=== baseline: install and verify ===\n' >&2
install_module_deb "${PHASE_BASELINE}" "${BASELINE_DEB}" "${BASELINE_SUMS}" \
    "${BASELINE_SIGNATURE}" || lifecycle_fail "baseline install and verification"
lc_assert_module_enabled "${PHASE_BASELINE}" "${MODULE_PATH}" \
    || lifecycle_fail "baseline module enablement"
write_lifecycle_site_config "${SITE_CONF}" "/var/www/html" "${LISTEN_PORT}"
lc_assert_config_test "${PHASE_BASELINE}" || lifecycle_fail "baseline nginx -t"
lc_restart "${PHASE_BASELINE}" || lifecycle_fail "baseline restart"
lc_assert_module_mapped "${PHASE_BASELINE}" "${MODULE_PATH}" \
    || lifecycle_fail "baseline module mapping"
CONFIG_ID="$(operator_config_identity)"
BASELINE_INODE="$(module_file_inode "${MODULE_PATH}")"
lc_assert_representations "${PHASE_BASELINE}" "${URL}"

printf '\n=== upgrade: baseline -> candidate ===\n' >&2
OLD_PID="$(stop_before_replacement "${PHASE_CANDIDATE}")" \
    || lifecycle_fail "candidate deliberate stop"
apt-get remove -y "${PACKAGE_NAME}" >/dev/null
install_module_deb "${PHASE_CANDIDATE}" "${CANDIDATE_DEB}" "${CANDIDATE_SUMS}" \
    "${CANDIDATE_SIGNATURE}" || lifecycle_fail "candidate install and verification"
CANDIDATE_INODE="$(module_file_inode "${MODULE_PATH}")"
lc_assert_inode_changed "${PHASE_CANDIDATE}" "${BASELINE_INODE}" "${CANDIDATE_INODE}"
if [[ "$(deb_payload_module_sha256 "${BASELINE_DEB}" "${MODULE_PATH}")" \
    == "$(deb_payload_module_sha256 "${CANDIDATE_DEB}" "${MODULE_PATH}")" ]]; then
    result_assert "candidate_payload_differs_from_baseline" FAIL \
        "baseline and candidate payload digests are identical" || true
else
    result_assert "candidate_payload_differs_from_baseline" PASS \
        "candidate payload differs from baseline" || true
fi
lc_assert_module_enabled "${PHASE_CANDIDATE}" "${MODULE_PATH}" \
    || lifecycle_fail "candidate module enablement"
lc_assert_config_test "${PHASE_CANDIDATE}" || lifecycle_fail "candidate nginx -t"
lc_start_after_stop "${PHASE_CANDIDATE}" "${OLD_PID}" || lifecycle_fail "candidate start"
lc_assert_module_mapped "${PHASE_CANDIDATE}" "${MODULE_PATH}" \
    || lifecycle_fail "candidate module mapping"
lc_assert_config_preserved "${PHASE_CANDIDATE}" "${CONFIG_ID}" \
    || lifecycle_fail "operator configuration changed after candidate install"
lc_assert_representations "${PHASE_CANDIDATE}" "${URL}"

printf '\n=== rollback: candidate -> baseline ===\n' >&2
OLD_PID="$(stop_before_replacement "${PHASE_ROLLBACK}")" \
    || lifecycle_fail "rollback deliberate stop"
apt-get remove -y "${PACKAGE_NAME}" >/dev/null
install_module_deb "${PHASE_ROLLBACK}" "${BASELINE_DEB}" "${BASELINE_SUMS}" \
    "${BASELINE_SIGNATURE}" || lifecycle_fail "rollback install and verification"
ROLLBACK_INODE="$(module_file_inode "${MODULE_PATH}")"
lc_assert_inode_changed "${PHASE_ROLLBACK}" "${CANDIDATE_INODE}" "${ROLLBACK_INODE}"
ROLLBACK_DIGEST="$(deb_payload_module_sha256 "${BASELINE_DEB}" "${MODULE_PATH}")" \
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
lc_start_after_stop "${PHASE_ROLLBACK}" "${OLD_PID}" || lifecycle_fail "rollback start"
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
