#!/usr/bin/env bash
# RPM-family helpers for operator lifecycle qualification.
#
# The RPM install flow is not the DEB flow: identity is an NVRA, payload
# extraction goes through rpm2cpio, and the nginx.org AlmaLinux target must use
# the RHEL-derivative repository tree.  These helpers keep those facts in one
# place so every RPM driver records the same evidence.
# shellcheck shell=bash

# Map lifecycle architecture names to RPM architecture names.
rpm_arch_for() {
    case "${1:-}" in
        amd64) printf 'x86_64' ;;
        arm64) printf 'aarch64' ;;
        *) printf '' ; return 1 ;;
    esac
    return 0
}

# Installed NVRA for a package.  Empty output means the package is absent.
installed_rpm_nvra() {
    local package="$1"
    local output=""
    local rc=0

    output="$(rpm -q --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}' "${package}" 2>/dev/null)" || rc=$?
    if [[ "${rc}" -ne 0 || -z "${output}" ]]; then
        return 1
    fi
    printf '%s' "${output}"
    return 0
}

# NVRA recorded in an RPM file, without installing it.
rpm_file_nvra() {
    local rpm_file="$1"
    local output=""
    local rc=0

    output="$(rpm -qp --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}' "${rpm_file}" 2>/dev/null)" || rc=$?
    if [[ "${rc}" -ne 0 || -z "${output}" ]]; then
        return 1
    fi
    printf '%s' "${output}"
    return 0
}

rpm_file_version() {
    local rpm_file="$1"
    rpm -qp --qf '%{VERSION}-%{RELEASE}' "${rpm_file}" 2>/dev/null
    return $?
}

rpm_file_epoch() {
    local rpm_file="$1"
    rpm -qp --qf '%{EPOCH}' "${rpm_file}" 2>/dev/null
    return $?
}

# Expected module digest as shipped inside an RPM.  The member path may be
# absolute or package-relative; cpio stores it relative to the filesystem root.
rpm_payload_module_sha256() {
    local rpm_file="$1"
    local member="$2"
    local package_member="./${member#/}"

    rpm2cpio "${rpm_file}" \
        | cpio -i --quiet --to-stdout "${package_member}" 2>/dev/null \
        | sha256sum | awk '{print $1}'
    return $?
}

# Require the installed package NVRA to equal the NVRA of the file that was
# installed.  A repository that silently substitutes a different build fails.
assert_rpm_matches_file() {
    local package="$1"
    local rpm_file="$2"
    local installed expected

    installed="$(installed_rpm_nvra "${package}")" || return 1
    expected="$(rpm_file_nvra "${rpm_file}")" || return 1
    if [[ -z "${installed}" || "${installed}" != "${expected}" ]]; then
        printf 'installed RPM %s does not match %s (%s)\n' \
            "${installed:-<none>}" "${rpm_file}" "${expected:-<none>}" >&2
        return 1
    fi
    printf 'installed RPM identity: %s\n' "${installed}" >&2
    return 0
}

# rpm -V reports modified/deleted files.  Empty output + exit 0 means the
# package payload is intact.  A config file listed by the package is expected
# to remain untouched by this harness.
assert_rpm_verify_clean() {
    local package="$1"
    local output=""

    if ! output="$(rpm -V "${package}" 2>&1)"; then
        printf 'rpm -V failed for %s: %s\n' "${package}" "${output}" >&2
        return 1
    fi
    if [[ -n "${output}" ]]; then
        printf 'rpm -V reported modified files for %s: %s\n' \
            "${package}" "${output}" >&2
        return 1
    fi
    printf 'rpm -V clean: %s\n' "${package}" >&2
    return 0
}

# nginx.org serves AlmaLinux 9 packages from the RHEL-derivative tree.
# https://nginx.org/packages/almalinux/9/ returns 404; do not retry it.
nginx_org_rpm_base_url() {
    printf 'https://nginx.org/packages/rhel/9/$basearch/'
    return 0
}

# Write the nginx.org stable repository and import its signing key.  The
# selected baseurl is asserted by the caller: a wrong repository path is a
# target-selection defect, not a product defect.
configure_nginx_org_rpm_repo() {
    local key_url="https://nginx.org/keys/nginx_signing.key"
    local repo_file="/etc/yum.repos.d/nginx-org-lifecycle.repo"
    local base_url
    base_url="$(nginx_org_rpm_base_url)"

    if ! rpm --import "${key_url}" >/dev/null 2>&1; then
        printf 'failed to import the nginx.org RPM signing key\n' >&2
        return 1
    fi
    cat >"${repo_file}" <<EOF
[nginx-org-lifecycle]
name=nginx.org lifecycle qualification
baseurl=${base_url}
gpgcheck=1
gpgkey=${key_url}
enabled=1
module_hotfixes=true
EOF
    printf 'nginx.org RPM repository: %s\n' "${base_url}" >&2
    return 0
}

# Install a pinned nginx.org nginx build.  The nginx.org EL9 package release is
# `1.el9.ngx`; callers pass the upstream version only.
install_nginx_org_rpm() {
    local version="$1"

    dnf install -y "nginx-${version}-1.el9.ngx" >/dev/null
    return $?
}

# Downgrade the module package to an older signed RPM.  `dnf downgrade` is the
# operator-facing path; the rpm fallback keeps the qualification runnable on
# dnf builds that reject a local-file downgrade.  Dependencies were satisfied
# by the baseline install in the same run.
install_rpm_downgrade() {
    local rpm_file="$1"

    if dnf downgrade -y "${rpm_file}" >/dev/null 2>&1; then
        return 0
    fi
    rpm -Uvh --oldpackage "${rpm_file}" >/dev/null
    return $?
}
