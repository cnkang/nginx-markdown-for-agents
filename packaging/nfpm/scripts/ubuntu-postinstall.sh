#!/bin/bash
# ubuntu-postinstall.sh — enable the Ubuntu-native module snippet.
#
# The package installs the snippet in /usr/share/nginx/modules-available. This
# script links it into /etc/nginx/modules-enabled, which the Ubuntu nginx.conf
# includes at the main context. The link is created only when the directory
# exists, so a host without nginx-common keeps a clean package state.
#
# The script never reloads or restarts NGINX. APT hooks such as needrestart
# can restart services as soon as package configuration finishes.
#
# Exit codes:
#   0  Success, including the "nothing to do" paths

set -euo pipefail

# Executable-trust invariant: establish a trusted PATH before any command
# resolution, so a caller-controlled environment cannot influence which
# binaries run.
TRUSTED_PATH_ROOT=""
PATH="${TRUSTED_PATH_ROOT}/usr/sbin:${TRUSTED_PATH_ROOT}/usr/bin:${TRUSTED_PATH_ROOT}/sbin:${TRUSTED_PATH_ROOT}/bin"
export PATH

MODULES_AVAILABLE="/usr/share/nginx/modules-available/mod-markdown.conf"
MODULES_ENABLED_DIR="/etc/nginx/modules-enabled"
MODULES_ENABLED_LINK="${MODULES_ENABLED_DIR}/50-mod-markdown.conf"

info() {
    printf '[nginx-module-markdown-ubuntu] %s\n' "$1" >&2
}

# The standalone installer writes 50-ngx-http-markdown-filter-module.conf.
# Preserve existing loaders, including operator files with a different name.
existing_loader() {
    local file line
    local directive='^[[:space:]]*load_module[[:space:]]+'
    local module="(^|[/[:space:]\"'])ngx_http_markdown_filter_module[.]so[\"']?[[:space:]]*;"
    for file in /etc/nginx/nginx.conf "${MODULES_ENABLED_DIR}"/*.conf; do
        [[ -f "$file" && -r "$file" ]] || continue
        while IFS= read -r line || [[ -n "$line" ]]; do
            if [[ "$line" =~ $directive && "${line%%#*}" =~ $module ]]; then
                info "preserving existing Markdown loader in $file"
                return 0
            fi
        done < "$file"
    done
    return 1
}

case "${1:-configure}" in
    configure|1|2)
        if [[ ! -f "${MODULES_AVAILABLE}" ]]; then
            info "module snippet is missing; leaving the configuration unchanged"
            exit 0
        fi
        if [[ ! -d "${MODULES_ENABLED_DIR}" ]]; then
            info "nginx-common is not configured; run 'nginx -t' after you enable the module"
            exit 0
        fi
        if [[ -e "$MODULES_ENABLED_LINK" || -L "$MODULES_ENABLED_LINK" ]]; then
            info "preserving existing entry $MODULES_ENABLED_LINK"
        elif ! existing_loader; then
            ln -s "$MODULES_AVAILABLE" "$MODULES_ENABLED_LINK"
            info "module enabled through $MODULES_ENABLED_LINK"
        fi
        info "run 'nginx -t' before you restart NGINX; a reload keeps the already-loaded module"
        ;;
    *)
        # Package managers pass lifecycle arguments this package does not use.
        # An unknown argument is not an installation failure.
        exit 0
        ;;
esac
