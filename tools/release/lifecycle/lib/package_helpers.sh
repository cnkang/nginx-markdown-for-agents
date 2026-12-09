#!/usr/bin/env bash
# Deterministic package helpers for lifecycle qualification.
#
# A package installation transaction is not proof of runtime activation, and a
# configuration reload is not proof that a replaced module binary was remapped.
# The helpers therefore check the installed package, the installed file, the
# master process, and the inode the master actually maps.
# shellcheck shell=bash

# Verify one artifact against a signed SHA256SUMS file without feeding the
# whole file to sha256sum when only one line is required. Empty or malformed
# extracted lines fail closed.
verify_artifact_sha256() {
    local sums_file="$1"
    local artifact_file="$2"
    local artifact_name line

    artifact_name="$(basename "${artifact_file}")"
    # Debian 12 mawk 1.3.4.20200120 has no {n} intervals, so the digest
    # length is checked separately from the hexadecimal character class.
    line="$(awk -v file="${artifact_name}" '
        $2 == file {
            digest = $1
            if (length(digest) == 64 && digest ~ /^[0-9a-fA-F]+$/ &&
                $0 ~ /^[0-9a-fA-F]+[[:space:]]+( |\*)?[^[:space:]]+$/) {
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

# Insert one load_module line before the first non-comment line. The rewrite
# goes through a temporary file so no in-place editor dialect is assumed.
enable_load_module_line() {
    local nginx_conf="$1"
    local module_path="$2"
    local tmp_file

    if grep -Eq "^[[:space:]]*load_module[[:space:]]+${module_path//\//\\/};" "${nginx_conf}"; then
        return 0
    fi
    tmp_file="$(mktemp "${TMPDIR:-/tmp}/nginx.conf.XXXXXX")" || return 1
    {
        printf 'load_module %s;\n' "${module_path}"
        cat "${nginx_conf}"
    } >"${tmp_file}" || {
        rm -f "${tmp_file}"
        return 1
    }
    chmod --reference="${nginx_conf}" "${tmp_file}" 2>/dev/null || true
    mv "${tmp_file}" "${nginx_conf}"
    return 0
}

# Remove every load_module line for one module path. Used before a package
# removal that refuses an active module, and recorded as a deliberate step.
disable_load_module_line() {
    local nginx_conf="$1"
    local module_path="$2"
    local tmp_file

    tmp_file="$(mktemp "${TMPDIR:-/tmp}/nginx.conf.XXXXXX")" || return 1
    awk -v module="${module_path}" '
        $1 == "load_module" && index($0, module) { next }
        { print }
    ' "${nginx_conf}" >"${tmp_file}" || {
        rm -f "${tmp_file}"
        return 1
    }
    chmod --reference="${nginx_conf}" "${tmp_file}" 2>/dev/null || true
    mv "${tmp_file}" "${nginx_conf}"
    return 0
}

# Ensure load_module and a markdown-enabled site exist after package
# remove+install. Package scripts never edit nginx.conf.
ensure_module_enabled() {
    local module_path="$1"
    local nginx_conf="${2:-/etc/nginx/nginx.conf}"
    local site_conf="${3:-/etc/nginx/conf.d/markdown-lifecycle.conf}"
    local docroot="${4:-/var/www/html}"
    local listen_port="${5:-8080}"

    enable_load_module_line "${nginx_conf}" "${module_path}" || return 1
    mkdir -p "${docroot}"
    cat >"${site_conf}" <<EOF
server {
    listen ${listen_port};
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

nginx_pid_file() {
    printf '%s' "${NGINX_PID_FILE:-/run/nginx.pid}"
    return 0
}

# Full stop/start. Reload never remaps a replaced module binary, so a failed
# configuration test or a master that will not exit must fail the scenario.
nginx_full_restart() {
    local nginx_bin="${NGINX_BIN:-nginx}"
    local pid_file master_pid i=0

    pid_file="$(nginx_pid_file)"
    if ! "${nginx_bin}" -t; then
        printf 'nginx configuration test failed; not restarting\n' >&2
        return 1
    fi
    if [[ -s "${pid_file}" ]]; then
        master_pid="$(cat "${pid_file}")"
        if ! "${nginx_bin}" -s stop; then
            printf 'nginx stop signal failed for master %s\n' "${master_pid}" >&2
            return 1
        fi
        while kill -0 "${master_pid}" 2>/dev/null; do
            if [[ "${i}" -ge 100 ]]; then
                printf 'nginx master %s did not exit after stop\n' "${master_pid}" >&2
                return 1
            fi
            sleep 0.1
            i=$((i + 1))
        done
    fi
    "${nginx_bin}" || return 1
    i=0
    while [[ ! -s "${pid_file}" ]]; do
        if [[ "${i}" -ge 100 ]]; then
            printf 'nginx did not write a pid file after start\n' >&2
            return 1
        fi
        sleep 0.1
        i=$((i + 1))
    done
    master_pid="$(cat "${pid_file}")"
    kill -0 "${master_pid}" 2>/dev/null || {
        printf 'nginx master %s is not running\n' "${master_pid}" >&2
        return 1
    }
    return 0
}

# Expected module digest as shipped inside a package, so an installed file can
# be compared with the payload instead of with itself.
deb_payload_module_sha256() {
    local deb="$1"
    local member="$2"
    dpkg-deb --fsys-tarfile "${deb}" \
        | tar -xO "./${member#/}" \
        | sha256sum | awk '{print $1}'
    return $?
}

installed_package_version() {
    local package="$1"
    dpkg-query -W -f '${Version}' "${package}" 2>/dev/null
    return $?
}

installed_package_identity() {
    local package="$1"
    dpkg-query -W -f '${Package} ${Version} ${Architecture}\n' "${package}"
    return $?
}

deb_package_version() {
    local deb="$1"
    dpkg-deb -f "${deb}" Version
    return $?
}

# Require the installed package to be exactly the file that was just installed.
assert_package_matches_deb() {
    local package="$1"
    local deb="$2"
    local installed expected

    installed="$(installed_package_version "${package}")" || return 1
    expected="$(deb_package_version "${deb}")" || return 1
    if [[ -z "${installed}" || "${installed}" != "${expected}" ]]; then
        printf 'installed package %s version %s does not match %s (%s)\n' \
            "${package}" "${installed:-<none>}" "${deb}" "${expected}" >&2
        return 1
    fi
    printf 'installed package identity: %s\n' \
        "$(installed_package_identity "${package}")" >&2
    return 0
}

# Inode the nginx master process actually maps for the module path. A deleted
# mapping means the running master still holds a replaced binary.
master_module_inode() {
    local module_path="$1"
    local pid maps line inode

    pid="$(cat "$(nginx_pid_file)")" || return 1
    maps="/proc/${pid}/maps"
    if [[ ! -r "${maps}" ]]; then
        printf 'cannot read %s to verify the loaded module\n' "${maps}" >&2
        return 1
    fi
    if grep -F " ${module_path}" "${maps}" | grep -Fq '(deleted)'; then
        printf 'nginx master %s still maps a deleted module: %s\n' \
            "${pid}" "${module_path}" >&2
        return 1
    fi
    line="$(grep -F " ${module_path}" "${maps}" | head -n 1)"
    if [[ -z "${line}" ]]; then
        printf 'module %s is not mapped in nginx master %s\n' \
            "${module_path}" "${pid}" >&2
        return 1
    fi
    inode="$(printf '%s\n' "${line}" | awk '{print $5}')"
    if [[ -z "${inode}" ]]; then
        printf 'cannot read the mapped inode for %s\n' "${module_path}" >&2
        return 1
    fi
    printf '%s' "${inode}"
}

# Require the running master to map the installed module file, not an older one.
assert_module_active() {
    local module_path="$1"
    local file_inode mapped_inode

    if [[ ! -f "${module_path}" ]]; then
        printf 'installed module file is missing: %s\n' "${module_path}" >&2
        return 1
    fi
    file_inode="$(stat -c '%i' "${module_path}")" || return 1
    mapped_inode="$(master_module_inode "${module_path}")" || return 1
    if [[ "${file_inode}" != "${mapped_inode}" ]]; then
        printf 'installed module inode %s is not the mapped inode %s\n' \
            "${file_inode}" "${mapped_inode}" >&2
        return 1
    fi
    printf 'module active: %s inode=%s\n' "${module_path}" "${file_inode}" >&2
    return 0
}

# Identity of the operator configuration: nginx.conf without load_module lines
# plus every other conf.d file. The harness-owned site file is excluded because
# the harness creates it deliberately.
nginx_config_identity() {
    local nginx_conf="${1:-/etc/nginx/nginx.conf}"
    local conf_d="${2:-/etc/nginx/conf.d}"
    local exclude="${3:-}"
    local file identity conf_body digest

    if [[ ! -r "${nginx_conf}" ]]; then
        printf 'cannot read nginx configuration: %s\n' "${nginx_conf}" >&2
        return 1
    fi
    if [[ ! -d "${conf_d}" ]]; then
        printf 'cannot read configuration directory: %s\n' "${conf_d}" >&2
        return 1
    fi
    conf_body="$(sed -E '/^[[:space:]]*load_module[[:space:]]/d' "${nginx_conf}")" || {
        printf 'cannot read nginx configuration: %s\n' "${nginx_conf}" >&2
        return 1
    }
    identity="$(
        {
            printf 'nginx.conf '
            printf '%s\n' "${conf_body}" | sha256sum | awk '{print $1}'
            for file in "${conf_d}"/*.conf; do
                [[ -e "${file}" ]] || continue
                if [[ -n "${exclude}" && "${file}" == "${exclude}" ]]; then
                    continue
                fi
                digest="$(sha256sum "${file}")" || {
                    printf 'cannot read %s\n' "${file}" >&2
                    exit 1
                }
                printf '%s %s\n' "$(basename "${file}")" "${digest%% *}"
            done
        } | sha256sum | awk '{print $1}'
    )" || return 1
    printf '%s\n' "${identity}"
    return 0
}

# Scenario aggregation. A required step that fails must make the driver exit
# nonzero even when later steps still run to collect evidence.
LIFECYCLE_FAILURES=0

lifecycle_fail() {
    printf 'SCENARIO FAIL: %s\n' "$*" >&2
    LIFECYCLE_FAILURES=$((LIFECYCLE_FAILURES + 1))
    return 0
}

lifecycle_ok() {
    if [[ "${LIFECYCLE_FAILURES}" -ne 0 ]]; then
        return 1
    fi
    return 0
}
