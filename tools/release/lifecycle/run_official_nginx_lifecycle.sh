#!/usr/bin/env bash
# Official NGINX image lifecycle driver (tarball module artifact family).
#
# Two runtime profiles share the same artifact family:
#   alpine-musl    nginx:1.26.3-alpine3.20 + musl/aarch64 module tarball
#   debian-glibc   nginx:1.26.3 (Debian 12) + glibc/x86_64 module tarball
#
# Target-selection trap recorded in the Week 4 report: `apk add nginx` inside a
# plain alpine:3.20 image installs a distro build that rejects the published
# musl module as not binary compatible.  This driver never installs nginx; it
# requires the official image's own NGINX, then asserts the pinned version,
# --with-compat, and the runtime libc before touching the module.
#
# The module is replaced by renaming a new file over the destination so the
# on-disk inode changes.  Copying in place can preserve the inode and let a
# master that still maps the old module pass a naive check.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib/assert_representation.sh
source "${SCRIPT_DIR}/lib/assert_representation.sh"
# shellcheck source=lib/package_helpers.sh
source "${SCRIPT_DIR}/lib/package_helpers.sh"
# shellcheck source=lib/artifact_verify.sh
source "${SCRIPT_DIR}/lib/artifact_verify.sh"
# shellcheck source=lib/tarball_helpers.sh
source "${SCRIPT_DIR}/lib/tarball_helpers.sh"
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

usage() {
    cat >&2 <<'EOF'
usage: run_official_nginx_lifecycle.sh \
  --runtime-profile alpine-musl|debian-glibc \
  --baseline-tarball FILE --baseline-sums FILE \
  --candidate-tarball FILE --candidate-sums FILE \
  --baseline-signature FILE --candidate-signature FILE \
  --release-key FILE --signer-fingerprint HEX \
  --result-json FILE --target-id ID \
  [--image IMAGE] [--arch amd64|arm64] [--execution-class native|emulated] \
  [--nginx-version VER] [--cleanup] \
  [--reproduction-command CMD] [--log-path FILE] \
  [--listen-port PORT] [--url URL] [--module-path PATH]

Run as root inside the official image named by --image.  The driver refuses to
install NGINX: the image-provided binary is the qualification subject.
EOF
    return 0
}

BASELINE_TARBALL=""
CANDIDATE_TARBALL=""
BASELINE_SUMS=""
CANDIDATE_SUMS=""
BASELINE_SIGNATURE=""
CANDIDATE_SIGNATURE=""
RELEASE_KEY=""
SIGNER_FINGERPRINT=""
RESULT_JSON=""
TARGET_ID=""
RUNTIME_PROFILE=""
IMAGE=""
ARCH=""
EXECUTION_CLASS=""
NGINX_VERSION="1.26.3"
CLEANUP="false"
REPRODUCTION_COMMAND=""
LOG_PATH=""
LISTEN_PORT="8080"
URL=""
MODULE_PATH="/usr/lib/nginx/modules/ngx_http_markdown_filter_module.so"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --runtime-profile) RUNTIME_PROFILE="${2:-}"; shift 2 ;;
        --baseline-tarball) BASELINE_TARBALL="${2:-}"; shift 2 ;;
        --candidate-tarball) CANDIDATE_TARBALL="${2:-}"; shift 2 ;;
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

case "${RUNTIME_PROFILE}" in
    alpine-musl) EXPECTED_LIBC="musl" ;;
    debian-glibc) EXPECTED_LIBC="glibc" ;;
    *)
        printf 'unsupported --runtime-profile: %s\n' "${RUNTIME_PROFILE:-<none>}" >&2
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
URL="${URL:-http://127.0.0.1:${LISTEN_PORT}/}"

if [[ -z "${BASELINE_TARBALL}" || -z "${CANDIDATE_TARBALL}" \
    || -z "${BASELINE_SUMS}" || -z "${CANDIDATE_SUMS}" ]]; then
    usage
    exit 2
fi
if [[ -z "${RESULT_JSON}" || -z "${TARGET_ID}" ]]; then
    printf 'run_official_nginx_lifecycle.sh requires --result-json and --target-id\n' >&2
    exit 2
fi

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
result_init "${TARGET_ID}" "official-nginx-tarball" "${ARCH}" \
    "${EXECUTION_CLASS}" "${RESULT_JSON}"
result_meta image "${IMAGE}"
result_meta nginx_origin "nginx.org-official-image"
result_meta nginx_version "${NGINX_VERSION}"
result_meta artifact_family "tarball"
result_meta reproduction_command "${REPRODUCTION_COMMAND}"
result_meta log_path "${LOG_PATH}"
lc_assert_execution_environment "${ARCH}" "${EXPECTED_LIBC}"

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
BASELINE_TARBALL="$(cd "$(dirname "${BASELINE_TARBALL}")" && pwd)/$(basename "${BASELINE_TARBALL}")"
CANDIDATE_TARBALL="$(cd "$(dirname "${CANDIDATE_TARBALL}")" && pwd)/$(basename "${CANDIDATE_TARBALL}")"

NGINX_CONF="/etc/nginx/nginx.conf"
SITE_CONF="/etc/nginx/conf.d/markdown-lifecycle.conf"
DOCROOT="/usr/share/nginx/html"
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

    lc_verify_signed_artifact "${phase}" "${sums}" "${signature}" \
        "${RELEASE_KEY}" "${SIGNER_FINGERPRINT}" "${artifact}" || return 1
    return 0
}

assert_runtime_profile() {
    local actual=""

    case "${RUNTIME_PROFILE}" in
        alpine-musl)
            actual="$(cat /etc/alpine-release 2>/dev/null)" || actual=""
            case "${actual}" in
                3.20.*)
                    result_assert "alpine_release_3_20" PASS "${actual}" || true
                    ;;
                *)
                    result_assert "alpine_release_3_20" FAIL \
                        "expected Alpine 3.20.x, got ${actual:-<none>}" || true
                    ;;
            esac
            actual="$(apk list --installed nginx 2>/dev/null \
                | awk '{print $1}' | head -n 1)" || actual=""
            case "${actual}" in
                nginx-"${NGINX_VERSION}"-*)
                    result_assert "official_image_nginx_package_version" PASS \
                        "${actual}" || true
                    ;;
                *)
                    result_assert "official_image_nginx_package_version" FAIL \
                        "expected nginx-${NGINX_VERSION}, got ${actual:-<none>}" || true
                    ;;
            esac
            ;;
        debian-glibc)
            actual="$(cat /etc/debian_version 2>/dev/null)" || actual=""
            case "${actual}" in
                12.*|bookworm/*)
                    result_assert "debian_base_12" PASS "${actual}" || true
                    ;;
                *)
                    result_assert "debian_base_12" FAIL \
                        "expected Debian 12, got ${actual:-<none>}" || true
                    ;;
            esac
            actual="$(dpkg-query -W -f '${Version}' nginx 2>/dev/null)" \
                || actual=""
            case "${actual}" in
                "${NGINX_VERSION}"-*)
                    result_assert "official_image_nginx_package_version" PASS \
                        "${actual}" || true
                    ;;
                *)
                    result_assert "official_image_nginx_package_version" FAIL \
                        "expected nginx ${NGINX_VERSION}-*, got ${actual:-<none>}" || true
                    ;;
            esac
            ;;
        *)
            result_assert "runtime_profile_supported" FAIL \
                "unexpected runtime profile ${RUNTIME_PROFILE}" || true
            return 1
            ;;
    esac
    if [[ "${EXPECTED_LIBC}" == "musl" ]]; then
        actual="$(detect_libc)"
        if [[ "${actual}" == "musl" ]]; then
            result_assert "nginx_musl_libc" PASS "loader reports musl" || true
        else
            result_assert "nginx_musl_libc" FAIL "loader reports ${actual}" || true
        fi
    fi
    return 0
}

install_dependencies() {
    case "${RUNTIME_PROFILE}" in
        alpine-musl)
            # libgcc is a legitimate runtime dependency of the Rust module
            # (libgcc_s.so.1); the official nginx image does not ship it.
            apk add --no-cache gnupg ca-certificates libgcc >/dev/null
            return $?
            ;;
        debian-glibc)
            apt-get update -qq
            apt-get install -y -qq gnupg2 ca-certificates >/dev/null
            return $?
            ;;
        *) return 1 ;;
    esac
}

install_and_verify_tarball() {
    local phase="$1"
    local tarball="$2"
    local sums="$3"
    local signature="$4"
    local payload_digest=""

    verify_phase_signature "${phase}" "${sums}" "${signature}" "${tarball}" \
        || return 1
    payload_digest="$(tarball_payload_module_sha256 "${tarball}")" \
        || payload_digest=""
    if ! install_tarball_module "${tarball}" "${MODULE_PATH}"; then
        result_assert "${phase}_install_identity" FAIL "tarball install failed" || true
        return 1
    fi
    result_assert "${phase}_install_identity" PASS \
        "tarball=$(basename "${tarball}") sha256=${payload_digest}" || true
    assert_installed_payload_digest "${phase}" "${MODULE_PATH}" "${payload_digest}"
    return $?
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
    if ! rm -f "${MODULE_PATH}"; then
        result_assert "${ASSERT_CLEANUP_COMPLETED}" FAIL "module file removal failed" || true
        return 1
    fi
    if ! output="$(nginx -t 2>&1)"; then
        result_assert "${ASSERT_CLEANUP_COMPLETED}" FAIL \
            "nginx -t failed after cleanup: ${output}" || true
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
        "module file, site config, and load_module line removed" || true
    return 0
}

printf '\n=== runtime profile: %s ===\n' "${RUNTIME_PROFILE}" >&2
if ! install_dependencies; then
    result_block "cannot install gnupg/ca-certificates dependencies"
    result_finalize 2
    exit $?
fi
assert_runtime_profile
lc_assert_nginx_version "${NGINX_VERSION}"
lc_assert_nginx_built_with_compat

printf '\n=== baseline: install and verify ===\n' >&2
install_and_verify_tarball "${PHASE_BASELINE}" "${BASELINE_TARBALL}" "${BASELINE_SUMS}" \
    "${BASELINE_SIGNATURE}" || lifecycle_fail "baseline install and verification"
ensure_module_enabled "${MODULE_PATH}" "${NGINX_CONF}" "${SITE_CONF}" \
    "${DOCROOT}" "${LISTEN_PORT}"
lc_assert_module_enabled "${PHASE_BASELINE}" "${MODULE_PATH}" \
    || lifecycle_fail "baseline module enablement"
lc_assert_config_test "${PHASE_BASELINE}" || lifecycle_fail "baseline nginx -t"
lc_restart "${PHASE_BASELINE}" || lifecycle_fail "baseline restart"
lc_assert_module_mapped "${PHASE_BASELINE}" "${MODULE_PATH}" \
    || lifecycle_fail "baseline module mapping"
BASELINE_INODE="$(module_file_inode "${MODULE_PATH}")"
if assert_module_payload_elf_arch "${PHASE_BASELINE}" "${MODULE_PATH}" "${ARCH}" \
    >/dev/null 2>&1; then
    result_assert "module_payload_is_elf" PASS "baseline module is ELF" || true
    result_assert "module_payload_arch_matches_target" PASS \
        "baseline module ELF arch is ${ARCH}" || true
else
    result_assert "module_payload_is_elf" FAIL "baseline module is not ELF" || true
    result_assert "module_payload_arch_matches_target" FAIL \
        "baseline module ELF arch does not match ${ARCH}" || true
fi
CONFIG_ID="$(operator_config_identity)"
lc_assert_representations "${PHASE_BASELINE}" "${URL}"

printf '\n=== upgrade: baseline -> candidate ===\n' >&2
install_and_verify_tarball "${PHASE_CANDIDATE}" "${CANDIDATE_TARBALL}" \
    "${CANDIDATE_SUMS}" "${CANDIDATE_SIGNATURE}" \
    || lifecycle_fail "candidate install and verification"
CANDIDATE_INODE="$(module_file_inode "${MODULE_PATH}")"
lc_assert_inode_changed "${PHASE_CANDIDATE}" "${BASELINE_INODE}" "${CANDIDATE_INODE}"
lc_assert_running_master_maps "${PHASE_CANDIDATE}" "${BASELINE_INODE}" "${MODULE_PATH}" \
    || lifecycle_fail "candidate stale mapping probe"
BASELINE_PAYLOAD="$(tarball_payload_module_sha256 "${BASELINE_TARBALL}")" \
    || BASELINE_PAYLOAD=""
CANDIDATE_PAYLOAD="$(tarball_payload_module_sha256 "${CANDIDATE_TARBALL}")" \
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
install_and_verify_tarball "${PHASE_ROLLBACK}" "${BASELINE_TARBALL}" "${BASELINE_SUMS}" \
    "${BASELINE_SIGNATURE}" || lifecycle_fail "rollback install and verification"
ROLLBACK_INODE="$(module_file_inode "${MODULE_PATH}")"
lc_assert_inode_changed "${PHASE_ROLLBACK}" "${CANDIDATE_INODE}" "${ROLLBACK_INODE}"
lc_assert_running_master_maps "${PHASE_ROLLBACK}" "${CANDIDATE_INODE}" "${MODULE_PATH}" \
    || lifecycle_fail "rollback stale mapping probe"
if assert_installed_payload_digest "${PHASE_ROLLBACK}" "${MODULE_PATH}" \
    "${BASELINE_PAYLOAD}" >/dev/null 2>&1; then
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
