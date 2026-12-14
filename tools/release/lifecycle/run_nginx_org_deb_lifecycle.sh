#!/usr/bin/env bash
# Reusable nginx.org DEB lifecycle driver for qualification containers.
#
# Requires root inside a disposable container. Sources the shared helpers so
# remove+install re-enables the module, representation assertions fail closed,
# and checksum extraction never feeds empty input to sha256sum.
#
# The driver distinguishes four claims that are easy to confuse:
#   * the package transaction installed the expected version
#   * the installed file is the package payload
#   * the running master maps that file (not an older one)
#   * the served representation is the requested one
# It also records the operator configuration identity across the upgrade, and
# records the deliberate disable/restore steps a remove+install requires.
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

PACKAGE_NAME="nginx-module-markdown-for-agents"

usage() {
    cat >&2 <<'EOF'
usage: run_nginx_org_deb_lifecycle.sh \
  --baseline-deb FILE --baseline-sums FILE \
  --candidate-deb FILE --candidate-sums FILE \
  [--baseline-signature FILE] [--candidate-signature FILE] \
  [--release-key FILE] [--signer-fingerprint HEX] \
  [--result-json FILE] [--target-id ID] [--image IMAGE] \
  [--execution-class native|emulated] [--cleanup] \
  [--reproduction-command CMD] [--log-path FILE] \
  [--nginx-version VER] [--nginx-repo-distro debian|ubuntu] \
  [--listen-port PORT] [--url URL] [--module-path PATH]

Each artifact carries its own signed SHA256SUMS file: the baseline and the
candidate come from different releases, so one combined file would not retain
each artifact's provenance.

Signature verification is required for a qualification result: supply both
detached signatures, the release key, and the expected signing fingerprint.
A bare VALIDSIG line never overrides a failing gpg --verify exit status.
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
IMAGE=""
EXECUTION_CLASS=""
ARCH=""
LIBC="glibc"
CLEANUP="false"
REPRODUCTION_COMMAND=""
LOG_PATH=""
NGINX_VERSION="1.30.7"
LISTEN_PORT="8080"
URL=""
MODULE_PATH="/usr/lib/nginx/modules/ngx_http_markdown_filter_module.so"
# nginx.org publishes separate Debian and Ubuntu repository trees.
NGINX_REPO_DISTRO="debian"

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
        --execution-class) EXECUTION_CLASS="${2:-}"; shift 2 ;;
        --arch) ARCH="${2:-}"; shift 2 ;;
        --cleanup) CLEANUP="true"; shift ;;
        --reproduction-command) REPRODUCTION_COMMAND="${2:-}"; shift 2 ;;
        --log-path) LOG_PATH="${2:-}"; shift 2 ;;
        --nginx-version) NGINX_VERSION="${2:-}"; shift 2 ;;
        --nginx-repo-distro) NGINX_REPO_DISTRO="${2:-}"; shift 2 ;;
        --listen-port) LISTEN_PORT="${2:-}"; shift 2 ;;
        --url) URL="${2:-}"; shift 2 ;;
        --module-path) MODULE_PATH="${2:-}"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) usage; exit 2 ;;
    esac
done

case "${NGINX_REPO_DISTRO}" in
    debian|ubuntu) ;;
    *)
        printf 'unsupported --nginx-repo-distro: %s\n' "${NGINX_REPO_DISTRO}" >&2
        exit 2
        ;;
esac

case "${LISTEN_PORT}" in
    ''|*[!0-9]*)
        printf 'unsupported --listen-port: %s\n' "${LISTEN_PORT}" >&2
        exit 2
        ;;
    *) : ;;
esac

# The harness serves its own isolated listener, so it never competes with the
# operator's default server on port 80.
URL="${URL:-http://127.0.0.1:${LISTEN_PORT}/}"

if [[ -z "${BASELINE_DEB}" || -z "${CANDIDATE_DEB}" \
    || -z "${BASELINE_SUMS}" || -z "${CANDIDATE_SUMS}" ]]; then
    usage
    exit 2
fi
if [[ -n "${RESULT_JSON}" && -z "${TARGET_ID}" ]]; then
    printf -- '--result-json requires --target-id\n' >&2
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
    result_init "${TARGET_ID}" "nginx-org-deb" "${ARCH}" "${EXECUTION_CLASS}" \
        "${RESULT_JSON}"
    result_meta image "${IMAGE:-debian:12}"
    result_meta nginx_origin "nginx.org"
    result_meta nginx_version "${NGINX_VERSION}"
    result_meta artifact_family "deb"
    result_meta reproduction_command "${REPRODUCTION_COMMAND}"
    result_meta log_path "${LOG_PATH}"
    lc_assert_execution_environment "${ARCH}" "${LIBC}"
fi

# A destructive run is only honest inside a disposable container.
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
BASELINE_DEB="$(cd "$(dirname "${BASELINE_DEB}")" && pwd)/$(basename "${BASELINE_DEB}")"
CANDIDATE_DEB="$(cd "$(dirname "${CANDIDATE_DEB}")" && pwd)/$(basename "${CANDIDATE_DEB}")"

NGINX_CONF="/etc/nginx/nginx.conf"
SITE_CONF="/etc/nginx/conf.d/markdown-lifecycle.conf"
CONFIG_ID=""
BASELINE_INODE=""

step() {
    printf '\n=== %s ===\n' "$*" >&2
    return 0
}

# The operator configuration is nginx.conf without load_module lines plus every
# other conf.d file. The harness-owned site file is excluded by name.
operator_config_identity() {
    nginx_config_identity "${NGINX_CONF}" "/etc/nginx/conf.d" "${SITE_CONF}"
    return $?
}

assert_config_preserved() {
    local label="$1"
    local current
    current="$(operator_config_identity)"
    if [[ "${current}" != "${CONFIG_ID}" ]]; then
        printf 'ASSERT FAIL: %s operator configuration changed (%s -> %s)\n' \
            "${label}" "${CONFIG_ID}" "${current}" >&2
        return 1
    fi
    printf 'config preserved: %s identity=%s\n' "${label}" "${current}" >&2
    return 0
}

assert_module_payload() {
    local label="$1"
    local deb="$2"
    local payload_digest

    payload_digest="$(deb_payload_module_sha256 "${deb}" "${MODULE_PATH}")" || {
        printf 'ASSERT FAIL: %s cannot read the module payload from %s\n' \
            "${label}" "${deb}" >&2
        return 1
    }
    assert_installed_payload_digest "${label}" "${MODULE_PATH}" "${payload_digest}"
    return $?
}

deb_payload_digest() {
    local deb="$1"
    deb_payload_module_sha256 "${deb}" "${MODULE_PATH}"
    return $?
}

# Remove enablement so the package can be replaced, then prove nginx still
# starts without the module. Every call is a recorded deliberate step.
disable_module_for_replacement() {
    step "deliberate disablement before package replacement"
    disable_load_module_line "${NGINX_CONF}" "${MODULE_PATH}"
    rm -f "${SITE_CONF}"
    nginx_full_restart
    printf 'recorded: load_module removed and %s deleted before removal\n' \
        "${SITE_CONF}" >&2
    return 0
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

install_and_verify() {
    local phase="$1"
    local deb="$2"
    local sums="$3"
    local signature="$4"
    local output=""
    local version_output=""

    if ! verify_phase_signature "${phase}" "${sums}" "${signature}" "${deb}"; then
        return 1
    fi
    if ! apt-get install -y "${deb}" >/dev/null; then
        result_assert "${phase}_install_identity" FAIL "apt-get install failed" || true
        return 1
    fi
    version_output="$(assert_package_matches_deb "${PACKAGE_NAME}" "${deb}" 2>&1)" \
        || version_output=""
    if [[ -z "${version_output}" ]]; then
        result_assert "${phase}_install_identity" FAIL \
            "installed package version does not match ${deb##*/}" || true
        return 1
    fi
    output="$(installed_package_identity "${PACKAGE_NAME}" 2>/dev/null)" || output=""
    if [[ -z "${output}" ]]; then
        result_assert "${phase}_install_identity" FAIL \
            "package ${PACKAGE_NAME} is not installed" || true
        return 1
    fi
    result_assert "${phase}_install_identity" PASS "${output}" || true
    if ! assert_module_payload "${phase}" "${deb}"; then
        result_assert "${phase}_installed_payload_digest" FAIL \
            "installed module is not the package payload" || true
        return 1
    fi
    result_assert "${phase}_installed_payload_digest" PASS \
        "installed module digest equals package payload" || true
    ensure_module_enabled "${MODULE_PATH}" "${NGINX_CONF}" "${SITE_CONF}" \
        "/var/www/html" "${LISTEN_PORT}"
    lc_assert_module_enabled "${phase}" "${MODULE_PATH}" || return 1
    return 0
}

assert_both_representations() {
    local phase="$1"
    lc_assert_representations "${phase}" "${URL}"
    return 0
}

cleanup_after_rollback() {
    local output=""

    step "cleanup"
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
    if ! apt-get remove -y "${PACKAGE_NAME}" >/dev/null 2>&1; then
        result_assert "${ASSERT_CLEANUP_COMPLETED}" FAIL \
            "package removal failed" || true
        return 1
    fi
    if installed_package_version "${PACKAGE_NAME}" >/dev/null 2>&1; then
        result_assert "${ASSERT_CLEANUP_COMPLETED}" FAIL \
            "package ${PACKAGE_NAME} is still installed" || true
        return 1
    fi
    if ! assert_file_absent "${MODULE_PATH}" >/dev/null 2>&1; then
        result_assert "${ASSERT_CLEANUP_COMPLETED}" FAIL \
            "module file remains after cleanup" || true
        return 1
    fi
    if ! assert_no_load_module_line "${NGINX_CONF}" "${MODULE_PATH}" \
        >/dev/null 2>&1; then
        result_assert "${ASSERT_CLEANUP_COMPLETED}" FAIL \
            "load_module line remains after cleanup" || true
        return 1
    fi
    result_assert "${ASSERT_CLEANUP_COMPLETED}" PASS \
        "package, module file, site config, and load_module line removed" || true
    return 0
}

export DEBIAN_FRONTEND=noninteractive
step "prepare nginx.org repository"
apt-get update -qq
apt-get install -y -qq curl ca-certificates gnupg2 lsb-release procps >/dev/null
curl -fsSL --proto '=https' --tlsv1.2 https://nginx.org/keys/nginx_signing.key \
    | gpg --dearmor -o /usr/share/keyrings/nginx-archive-keyring.gpg
. /etc/os-release
printf 'deb [signed-by=/usr/share/keyrings/nginx-archive-keyring.gpg] https://nginx.org/packages/%s %s nginx\n' \
    "${NGINX_REPO_DISTRO}" "${VERSION_CODENAME}" \
    >/etc/apt/sources.list.d/nginx.list
apt-get update -qq
apt-get install -y -qq "nginx=${NGINX_VERSION}-1~${VERSION_CODENAME}" >/dev/null
lc_assert_nginx_version "${NGINX_VERSION}"
if [[ -n "${RESULT_JSON}" ]]; then
    result_assert "baseline_nginx_package_identity" PASS \
        "$(dpkg-query -W -f '${Package} ${Version}' nginx 2>/dev/null)" || true
fi

step "baseline: install and verify"
install_and_verify "${PHASE_BASELINE}" "${BASELINE_DEB}" "${BASELINE_SUMS}" \
    "${BASELINE_SIGNATURE}" || lifecycle_fail "baseline install and verification"
if [[ -n "${RESULT_JSON}" ]]; then
    lc_assert_config_test "${PHASE_BASELINE}" || lifecycle_fail "baseline nginx -t"
    lc_restart "${PHASE_BASELINE}" || lifecycle_fail "baseline restart"
    lc_assert_module_mapped "${PHASE_BASELINE}" "${MODULE_PATH}" \
        || lifecycle_fail "baseline module mapping"
fi
CONFIG_ID="$(operator_config_identity)"
printf 'baseline operator config identity: %s\n' "${CONFIG_ID}" >&2
BASELINE_INODE="$(module_file_inode "${MODULE_PATH}")"
assert_both_representations "${PHASE_BASELINE}"

step "upgrade: baseline -> candidate"
disable_module_for_replacement
apt-get remove -y "${PACKAGE_NAME}" >/dev/null
install_and_verify "${PHASE_CANDIDATE}" "${CANDIDATE_DEB}" "${CANDIDATE_SUMS}" \
    "${CANDIDATE_SIGNATURE}" || lifecycle_fail "candidate install and verification"
CANDIDATE_INODE="$(module_file_inode "${MODULE_PATH}")"
result_assert_equal "candidate_module_file_inode_changed" \
    "$([[ "${CANDIDATE_INODE}" != "${BASELINE_INODE}" ]] && printf changed || printf unchanged)" \
    "changed"
if [[ "$(deb_payload_digest "${BASELINE_DEB}")" == "$(deb_payload_digest "${CANDIDATE_DEB}")" ]]; then
    result_assert "candidate_payload_differs_from_baseline" FAIL \
        "baseline and candidate payload digests are identical" || true
else
    result_assert "candidate_payload_differs_from_baseline" PASS \
        "candidate payload differs from baseline" || true
fi
lc_assert_config_test "${PHASE_CANDIDATE}" || lifecycle_fail "candidate nginx -t"
lc_restart "${PHASE_CANDIDATE}" || lifecycle_fail "candidate restart"
lc_assert_module_mapped "${PHASE_CANDIDATE}" "${MODULE_PATH}" \
    || lifecycle_fail "candidate module mapping"
if assert_config_preserved "after candidate install" >/dev/null 2>&1; then
    result_assert "candidate_config_preserved" PASS "${CONFIG_ID}" || true
else
    result_assert "candidate_config_preserved" FAIL \
        "operator configuration changed after candidate install" || true
    lifecycle_fail "operator configuration was not preserved"
fi
assert_both_representations "${PHASE_CANDIDATE}"

step "rollback: candidate -> baseline"
disable_module_for_replacement
apt-get remove -y "${PACKAGE_NAME}" >/dev/null
install_and_verify "${PHASE_ROLLBACK}" "${BASELINE_DEB}" "${BASELINE_SUMS}" \
    "${BASELINE_SIGNATURE}" || lifecycle_fail "rollback install and verification"
ROLLBACK_INODE="$(module_file_inode "${MODULE_PATH}")"
result_assert_equal "rollback_module_file_inode_changed" \
    "$([[ "${ROLLBACK_INODE}" != "${CANDIDATE_INODE}" ]] && printf changed || printf unchanged)" \
    "changed"
ROLLBACK_DIGEST="$(deb_payload_digest "${BASELINE_DEB}")"
if assert_installed_payload_digest "${PHASE_ROLLBACK}" "${MODULE_PATH}" \
    "${ROLLBACK_DIGEST}" >/dev/null 2>&1; then
    result_assert "rollback_installed_payload_digest" PASS \
        "rollback module digest equals baseline payload" || true
else
    result_assert "rollback_installed_payload_digest" FAIL \
        "rollback module digest does not equal baseline payload" || true
    lifecycle_fail "rollback payload mismatch"
fi
lc_assert_config_test "${PHASE_ROLLBACK}" || lifecycle_fail "rollback nginx -t"
lc_restart "${PHASE_ROLLBACK}" || lifecycle_fail "rollback restart"
lc_assert_module_mapped "${PHASE_ROLLBACK}" "${MODULE_PATH}" \
    || lifecycle_fail "rollback module mapping"
if assert_config_preserved "after rollback install" >/dev/null 2>&1; then
    result_assert "rollback_config_preserved" PASS "${CONFIG_ID}" || true
else
    result_assert "rollback_config_preserved" FAIL \
        "operator configuration changed after rollback" || true
    lifecycle_fail "operator configuration was not preserved after rollback"
fi
assert_both_representations "${PHASE_ROLLBACK}"

if [[ "${CLEANUP}" == "true" ]]; then
    cleanup_after_rollback || lifecycle_fail "cleanup"
fi

if ! lifecycle_ok; then
    printf '\nlifecycle scenario FAILED (%s required check(s) failed)\n' \
        "${LIFECYCLE_FAILURES}" >&2
    if [[ -n "${RESULT_JSON}" ]]; then
        result_finalize 1
        exit $?
    fi
    exit 1
fi
printf '\nlifecycle scenario PASSED\n'
if [[ -n "${RESULT_JSON}" ]]; then
    result_finalize 0
    exit $?
fi
exit 0
