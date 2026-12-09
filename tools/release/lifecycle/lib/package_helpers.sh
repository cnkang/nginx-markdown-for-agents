#!/usr/bin/env bash
# Deterministic package helpers for lifecycle qualification.
# shellcheck shell=bash

# Verify one artifact against a signed SHA256SUMS file without feeding the
# whole file to sha256sum when only one line is required. Empty or malformed
# extracted lines fail closed.
verify_artifact_sha256() {
    local sums_file="$1"
    local artifact_file="$2"
    local artifact_name line

    artifact_name="$(basename "${artifact_file}")"
    line="$(awk -v file="${artifact_name}" '
        $2 == file {
            if ($0 ~ /^[0-9a-fA-F]{64}[[:space:]]+( |\*)?[^[:space:]]+$/) {
                print
                count++
            }
        }
        END { exit count == 1 ? 0 : 1 }
    ' "${sums_file}")" || {
        printf 'checksum extraction failed for %s in %s\n' \
            "${artifact_name}" "${sums_file}" >&2
        return 1
    }
    printf '%s\n' "${line}" | (cd "$(dirname "${artifact_file}")" && sha256sum -c -)
}

# Install tools without forcing the full curl package on AlmaLinux/RHEL images
# that already ship curl-minimal. Prefer curl-minimal when present.
install_http_client_rpm() {
    if rpm -q curl-minimal >/dev/null 2>&1; then
        dnf install -y ca-certificates gnupg2 >/dev/null
        return 0
    fi
    if rpm -q curl >/dev/null 2>&1; then
        dnf install -y ca-certificates gnupg2 >/dev/null
        return 0
    fi
    # Prefer curl-minimal on EL9 images to avoid curl/curl-minimal conflicts.
    if dnf install -y curl-minimal ca-certificates gnupg2 >/dev/null 2>&1; then
        return 0
    fi
    dnf install -y curl ca-certificates gnupg2 >/dev/null
    return $?
}

# Ensure load_module and a markdown-enabled site exist after package
# remove+install. Package scripts never edit nginx.conf.
ensure_module_enabled() {
    local module_path="$1"
    local nginx_conf="${2:-/etc/nginx/nginx.conf}"
    local site_conf="${3:-/etc/nginx/conf.d/markdown-lifecycle.conf}"
    local docroot="${4:-/var/www/html}"

    if ! grep -Fq "${module_path}" "${nginx_conf}"; then
        # Insert before the first non-comment line when possible; fall back to
        # prepending. sed -i is GNU/BSD compatible enough for test containers.
        sed -i "1i load_module ${module_path};" "${nginx_conf}"
    fi
    mkdir -p "${docroot}"
    cat >"${site_conf}" <<EOF
server {
    listen 80 default_server;
    server_name _;
    root ${docroot};
    location / {
        markdown_filter on;
    }
}
EOF
    printf '%s\n' '<html><body><h1>Hello</h1><p>World</p></body></html>' \
        >"${docroot}/index.html"
    return 0
}

# Full stop/start. Reload never remaps a replaced module binary.
nginx_full_restart() {
    local nginx_bin="${NGINX_BIN:-nginx}"
    "${nginx_bin}" -t
    if [[ -e /run/nginx.pid ]]; then
        "${nginx_bin}" -s stop || true
        local i=0
        while [[ -e /run/nginx.pid && "${i}" -lt 50 ]]; do
            sleep 0.1
            i=$((i + 1))
        done
    fi
    "${nginx_bin}"
    return $?
}
