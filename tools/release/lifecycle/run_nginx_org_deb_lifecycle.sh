#!/usr/bin/env bash
# Reusable nginx.org DEB lifecycle driver for qualification containers.
#
# Requires root inside a disposable container. Sources the shared helpers so
# remove+install re-enables the module, Markdown assertions fail closed, and
# checksum extraction never feeds empty input to sha256sum.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
# shellcheck source=lib/assert_representation.sh
source "${ROOT}/tools/release/lifecycle/lib/assert_representation.sh"
# shellcheck source=lib/package_helpers.sh
source "${ROOT}/tools/release/lifecycle/lib/package_helpers.sh"

usage() {
    cat >&2 <<'EOF'
usage: run_nginx_org_deb_lifecycle.sh \
  --baseline-deb FILE --candidate-deb FILE --sums FILE \
  [--nginx-version VER] [--url URL]
EOF
    return 0
}

BASELINE_DEB=""
CANDIDATE_DEB=""
SUMS=""
NGINX_VERSION="1.30.7"
URL="http://127.0.0.1/"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --baseline-deb) BASELINE_DEB="$2"; shift 2 ;;
        --candidate-deb) CANDIDATE_DEB="$2"; shift 2 ;;
        --sums) SUMS="$2"; shift 2 ;;
        --nginx-version) NGINX_VERSION="$2"; shift 2 ;;
        --url) URL="$2"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) usage; exit 2 ;;
    esac
done

[[ -n "${BASELINE_DEB}" && -n "${CANDIDATE_DEB}" && -n "${SUMS}" ]] || {
    usage
    exit 2
}
[[ "${EUID}" -eq 0 ]] || {
    echo "run as root in a disposable container" >&2
    exit 2
}

MODULE_PATH="/usr/lib/nginx/modules/ngx_http_markdown_filter_module.so"
FAIL=0

record_fail() {
    echo "SCENARIO FAIL: $*" >&2
    FAIL=1
    return 0
}

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq curl ca-certificates gnupg2 lsb-release procps >/dev/null
curl -fsSL --proto '=https' --tlsv1.2 https://nginx.org/keys/nginx_signing.key \
    | gpg --dearmor -o /usr/share/keyrings/nginx-archive-keyring.gpg
. /etc/os-release
echo "deb [signed-by=/usr/share/keyrings/nginx-archive-keyring.gpg] https://nginx.org/packages/debian ${VERSION_CODENAME} nginx" \
    >/etc/apt/sources.list.d/nginx.list
apt-get update -qq
apt-get install -y -qq "nginx=${NGINX_VERSION}-1~${VERSION_CODENAME}" >/dev/null

verify_artifact_sha256 "${SUMS}" "${BASELINE_DEB}"
apt-get install -y "${BASELINE_DEB}"
ensure_module_enabled "${MODULE_PATH}"
nginx_full_restart
assert_html_representation "baseline-html" "${URL}" || record_fail "baseline HTML"
assert_markdown_representation "baseline-md" "${URL}" || record_fail "baseline Markdown"

# Package removal refuses an active load_module. Drop enablement, remove,
# install the candidate, then restore enablement before the restart.
sed -i '/ngx_http_markdown_filter_module\.so/d' /etc/nginx/nginx.conf || true
rm -f /etc/nginx/conf.d/markdown-lifecycle.conf
nginx -t
nginx_full_restart
apt-get remove -y nginx-module-markdown-for-agents
verify_artifact_sha256 "${SUMS}" "${CANDIDATE_DEB}"
apt-get install -y "${CANDIDATE_DEB}"
ensure_module_enabled "${MODULE_PATH}"
nginx_full_restart
assert_html_representation "candidate-html" "${URL}" || record_fail "candidate HTML"
assert_markdown_representation "candidate-md" "${URL}" || record_fail "candidate Markdown"

# Rollback with full restart and loaded-module identity check.
sed -i '/ngx_http_markdown_filter_module\.so/d' /etc/nginx/nginx.conf || true
rm -f /etc/nginx/conf.d/markdown-lifecycle.conf
nginx -t
nginx_full_restart
apt-get remove -y nginx-module-markdown-for-agents
verify_artifact_sha256 "${SUMS}" "${BASELINE_DEB}"
apt-get install -y "${BASELINE_DEB}"
ensure_module_enabled "${MODULE_PATH}"
nginx_full_restart
assert_markdown_representation "rollback-md" "${URL}" || record_fail "rollback Markdown"

if [[ "${FAIL}" -ne 0 ]]; then
    echo "lifecycle scenario FAILED" >&2
    exit 1
fi
echo "lifecycle scenario PASSED"
exit 0
