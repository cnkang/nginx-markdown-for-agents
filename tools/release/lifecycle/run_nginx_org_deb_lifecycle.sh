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

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
# shellcheck source=lib/assert_representation.sh
source "${ROOT}/tools/release/lifecycle/lib/assert_representation.sh"
# shellcheck source=lib/package_helpers.sh
source "${ROOT}/tools/release/lifecycle/lib/package_helpers.sh"

PACKAGE_NAME="nginx-module-markdown-for-agents"

usage() {
    cat >&2 <<'EOF'
usage: run_nginx_org_deb_lifecycle.sh \
  --baseline-deb FILE --baseline-sums FILE \
  --candidate-deb FILE --candidate-sums FILE \
  [--nginx-version VER] [--nginx-repo-distro debian|ubuntu] \
  [--listen-port PORT] [--url URL] [--module-path PATH]

Each artifact carries its own signed SHA256SUMS file: the baseline and the
candidate come from different releases, so one combined file would not retain
each artifact's provenance.
EOF
    return 0
}

BASELINE_DEB=""
CANDIDATE_DEB=""
BASELINE_SUMS=""
CANDIDATE_SUMS=""
NGINX_VERSION="1.30.7"
LISTEN_PORT="8080"
URL=""
MODULE_PATH="/usr/lib/nginx/modules/ngx_http_markdown_filter_module.so"
# nginx.org publishes separate Debian and Ubuntu repository trees.
NGINX_REPO_DISTRO="debian"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --baseline-deb) BASELINE_DEB="$2"; shift 2 ;;
        --candidate-deb) CANDIDATE_DEB="$2"; shift 2 ;;
        --baseline-sums) BASELINE_SUMS="$2"; shift 2 ;;
        --candidate-sums) CANDIDATE_SUMS="$2"; shift 2 ;;
        --nginx-version) NGINX_VERSION="$2"; shift 2 ;;
        --nginx-repo-distro) NGINX_REPO_DISTRO="$2"; shift 2 ;;
        --listen-port) LISTEN_PORT="$2"; shift 2 ;;
        --url) URL="$2"; shift 2 ;;
        --module-path) MODULE_PATH="$2"; shift 2 ;;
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
[[ "${EUID}" -eq 0 ]] || {
    echo "run as root in a disposable container" >&2
    exit 2
}
BASELINE_DEB="$(cd "$(dirname "${BASELINE_DEB}")" && pwd)/$(basename "${BASELINE_DEB}")"
CANDIDATE_DEB="$(cd "$(dirname "${CANDIDATE_DEB}")" && pwd)/$(basename "${CANDIDATE_DEB}")"

NGINX_CONF="/etc/nginx/nginx.conf"
SITE_CONF="/etc/nginx/conf.d/markdown-lifecycle.conf"
CONFIG_ID=""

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
    local installed_digest payload_digest

    installed_digest="$(sha256sum "${MODULE_PATH}" | awk '{print $1}')"
    payload_digest="$(deb_payload_module_sha256 "${deb}" "${MODULE_PATH}")" || {
        printf 'ASSERT FAIL: %s cannot read the module payload from %s\n' \
            "${label}" "${deb}" >&2
        return 1
    }
    if [[ -z "${payload_digest}" || "${installed_digest}" != "${payload_digest}" ]]; then
        printf 'ASSERT FAIL: %s installed module %s is not the package payload %s\n' \
            "${label}" "${installed_digest}" "${payload_digest}" >&2
        return 1
    fi
    printf 'module payload: %s sha256=%s\n' "${label}" "${installed_digest}" >&2
    return 0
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

install_and_verify() {
    local label="$1"
    local deb="$2"
    local sums="$3"

    verify_artifact_sha256 "${sums}" "${deb}"
    apt-get install -y "${deb}" >/dev/null
    assert_package_matches_deb "${PACKAGE_NAME}" "${deb}"
    ensure_module_enabled "${MODULE_PATH}" "${NGINX_CONF}" "${SITE_CONF}" \
        "/var/www/html" "${LISTEN_PORT}"
    nginx_full_restart
    assert_module_active "${MODULE_PATH}"
    assert_module_payload "${label}" "${deb}"
    return 0
}

assert_both_representations() {
    local label="$1"
    assert_html_representation "${label}-html" "${URL}" \
        || lifecycle_fail "${label} HTML representation"
    assert_markdown_representation "${label}-md" "${URL}" \
        || lifecycle_fail "${label} Markdown representation"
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

step "baseline: install and verify"
install_and_verify "baseline" "${BASELINE_DEB}" "${BASELINE_SUMS}"
CONFIG_ID="$(operator_config_identity)"
printf 'baseline operator config identity: %s\n' "${CONFIG_ID}" >&2
assert_both_representations "baseline"

step "upgrade: baseline -> candidate"
disable_module_for_replacement
apt-get remove -y "${PACKAGE_NAME}" >/dev/null
install_and_verify "candidate" "${CANDIDATE_DEB}" "${CANDIDATE_SUMS}"
assert_config_preserved "after candidate install" \
    || lifecycle_fail "operator configuration was not preserved"
assert_both_representations "candidate"

step "rollback: candidate -> baseline"
disable_module_for_replacement
apt-get remove -y "${PACKAGE_NAME}" >/dev/null
install_and_verify "rollback" "${BASELINE_DEB}" "${BASELINE_SUMS}"
assert_config_preserved "after rollback install" \
    || lifecycle_fail "operator configuration was not preserved after rollback"
assert_both_representations "rollback"

if ! lifecycle_ok; then
    printf '\nlifecycle scenario FAILED (%s required check(s) failed)\n' \
        "${LIFECYCLE_FAILURES}" >&2
    exit 1
fi
printf '\nlifecycle scenario PASSED\n'
exit 0
