#!/usr/bin/env bash
# Tarball-family helpers for official-image lifecycle qualification.
#
# The published module tarball contains exactly one file:
#   ngx_http_markdown_filter_module.so
# Install it with a rename so the new file has a new inode; copying over the
# existing path can preserve the inode and mask a master process that still
# maps the previous module.
# shellcheck shell=bash

TARBALL_MODULE_MEMBER="ngx_http_markdown_filter_module.so"

tarball_payload_module_sha256() {
    local tarball="$1"
    local member="${2:-${TARBALL_MODULE_MEMBER}}"

    if [[ ! -r "${tarball}" ]]; then
        printf 'cannot read module tarball: %s\n' "${tarball}" >&2
        return 1
    fi
    tar -xOzf "${tarball}" "${member}" 2>/dev/null | sha256sum | awk '{print $1}'
    return $?
}

# Extract the single module member into a temporary directory.  Extra members
# are a packaging defect and fail closed rather than being ignored.
_extract_tarball_module() {
    local tarball="$1"
    local destination_dir="$2"
    local member_count

    mkdir -p "${destination_dir}" || return 1
    tar -xzf "${tarball}" -C "${destination_dir}" || return 1
    member_count="$(find "${destination_dir}" -type f | wc -l | tr -d ' ')"
    if [[ "${member_count}" != "1" || ! -f "${destination_dir}/${TARBALL_MODULE_MEMBER}" ]]; then
        printf 'module tarball must contain exactly %s, found %s file(s)\n' \
            "${TARBALL_MODULE_MEMBER}" "${member_count}" >&2
        return 1
    fi
    return 0
}

# install_tarball_module TARBALL MODULE_PATH
# Atomic rename: the destination inode must change on every replacement.
install_tarball_module() {
    local tarball="$1"
    local module_path="$2"
    local staging=""
    local staged_module=""

    if [[ ! -r "${tarball}" ]]; then
        printf 'cannot read module tarball: %s\n' "${tarball}" >&2
        return 1
    fi
    staging="$(mktemp -d "${TMPDIR:-/tmp}/lifecycle-tarball.XXXXXX")" || return 1
    if ! _extract_tarball_module "${tarball}" "${staging}"; then
        rm -rf "${staging}"
        return 1
    fi
    mkdir -p "$(dirname "${module_path}")" || {
        rm -rf "${staging}"
        return 1
    }
    staged_module="${module_path}.lifecycle.$$"
    if ! cp "${staging}/${TARBALL_MODULE_MEMBER}" "${staged_module}"; then
        rm -rf "${staging}"
        rm -f "${staged_module}"
        return 1
    fi
    chmod 0644 "${staged_module}" || true
    if ! mv -f "${staged_module}" "${module_path}"; then
        rm -rf "${staging}"
        rm -f "${staged_module}"
        return 1
    fi
    rm -rf "${staging}"
    printf 'installed module tarball %s -> %s\n' \
        "$(basename "${tarball}")" "${module_path}" >&2
    return 0
}
