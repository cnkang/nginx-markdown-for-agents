#!/bin/bash
# Exercise installer helpers without root, network access or a live NGINX.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
helpers="$(mktemp)"
trap 'rm -f "$helpers"' EXIT
awk '/^# When --json is set, save original stdout/ { found=1; exit }
     { print } END { if (!found) exit 1 }' "$root/tools/install.sh" > "$helpers"
# shellcheck disable=SC1090
source "$helpers"

# Only a matching system applet may resolve outside the normal command roots.
target=/usr/lib/cargo/bin/coreutils/basename
is_trusted_command_target /usr/bin/basename "$target"
is_trusted_command_target /bin/basename "$target"
is_trusted_command_target /usr/bin/basename /usr/bin/basename
for candidate in /usr/bin/cat /usr/local/bin/basename /usr/bin/subdir/basename; do
  if is_trusted_command_target "$candidate" "$target"; then
    echo "Unexpected coreutils alias: $candidate" >&2
    exit 1
  fi
done
if is_trusted_command_target /usr/bin/basename /usr/lib/cargo/bin/basename; then
  echo "Accepted a target outside the coreutils directory" >&2
  exit 1
fi

# A compiler string mentioning Ubuntu does not identify the NGINX package.
export DOWNLOAD_URL_OVERRIDE=""
check_release_nginx_build $'nginx version: nginx/1.28.3\nbuilt by gcc (Ubuntu)'
for version in 1.24.0 1.28.3; do
  build="nginx version: nginx/$version (Ubuntu)"
  if output="$(check_release_nginx_build $'warning\n'"$build"$'\nconfigure arguments: --with-compat' 2>&1)"; then
    echo "Accepted generic artifact for $build" >&2
    exit 1
  fi
  [[ "$output" == *"[ERROR] config:"* && "$output" == *"SOURCE=ubuntu"* ]]
done
# Operator-supplied builds keep the existing independent checksum requirement.
DOWNLOAD_URL_OVERRIDE=https://example.invalid/custom.tar.gz \
  check_release_nginx_build 'nginx version: nginx/1.28.3 (Ubuntu)'
echo "PASS: Ubuntu coreutils targets and NGINX package selection"
