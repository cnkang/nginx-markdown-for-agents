# NGINX Markdown Filter Module — Installation Guide

> On v0.9.5 and v1.0.0-rc.3, streamed Brotli responses can return incomplete
> Markdown with HTTP 200. Follow the [mitigation](../releases/1.0.0-rc.4-release-notes.md#mitigation-for-v095-and-v100-rc3)
> before enabling traffic or rolling back.

> **Linux** — [Install a signed DEB or RPM and serve your first Markdown page](PACKAGE_INSTALLATION.md#linux-quick-start).
> Choose the package by NGINX source, version and architecture.

The current stable compatibility maintenance release is v0.9.5, published
2026-12-15. Use its signed release assets and checksums for stable installs.
The project published 1.0.0-rc.3 as a prerelease on 2026-12-15.
Select it only when you explicitly test the prerelease.
The 1.0.0-rc.4 artifacts will become available after publication.

The compatibility matrix in this guide describes RC.3 qualification
and the published v0.9.5 asset inventory. Use only packages present in the
v0.9.5 release for a stable install. The 1.30.8 and 1.31.10 packages are not
in v0.9.5.

## Table of Contents

1. [Overview](#1-overview)
2. [Shortest Success Path](#2-shortest-success-path)
3. [Install Path Tiers](#3-install-path-tiers)
4. [Secondary: Install Script](#4-secondary-install-script)
4.1 [Convenience: Homebrew Tap (macOS)](#41-convenience-homebrew-tap-macos)
4.2 [Primary: Linux Package Artifacts](#42-primary-linux-package-artifacts)
5. [Secondary: Docker Source Build](#5-secondary-docker-source-build)
6. [Secondary: Manual Source Build](#6-secondary-manual-source-build)
7. [Compatibility Matrix](#7-compatibility-matrix)
8. [Release Artifact Naming](#8-release-artifact-naming)
9. [Operator Verification](#9-operator-verification)
10. [Troubleshooting](#10-troubleshooting)
11. [Environment-Specific Notes](#11-environment-specific-notes)

---

## 1. Overview

0.9.5 is the current compatibility maintenance release, published 2026-12-15.
Use the v0.9.5 release-tag downloads.

The NGINX Markdown filter module enables AI agents to retrieve web content in Markdown format through HTTP content negotiation. When a client sends `Accept: text/markdown`, the module converts the upstream HTML response to Markdown on the fly. Browsers and normal clients continue to receive HTML unchanged.

The project consists of two main components:

- **Rust converter**: HTML-to-Markdown conversion library (`libnginx_markdown_converter.a`)
- **NGINX filter module (C)**: NGINX integration layer that invokes the Rust converter through FFI

This guide covers every supported installation method. Methods range from a single-command install script to a full source build.

---

## 2. Shortest Success Path

On Linux with an existing NGINX, use the [Linux quick start](PACKAGE_INSTALLATION.md#linux-quick-start). That guide selects the package from the NGINX source, version, and architecture. It verifies the signed manifest, installs the package, loads the module, and checks both representations.

For an existing installation, follow the package [upgrade](PACKAGE_INSTALLATION.md#upgrade) or [rollback](PACKAGE_INSTALLATION.md#rollback) procedure. Restart NGINX after a module replacement.

Verify the result with an HTML page in the configured location:

```bash
curl -sD - -o /dev/null -H "Accept: text/markdown" http://localhost/
curl -sD - -o /dev/null -H "Accept: text/html" http://localhost/
```

The first response returns `Content-Type: text/markdown`. The second returns `Content-Type: text/html`. Both responses have a `Vary` value that lists `Accept` or is `*`. Do not require the upstream response's `Vary` header to change to `*`.

## 2.1 Test the 1.0 prerelease on Linux

Use `v1.0.0-rc.3` for staging only. Follow the
[Linux quick start](PACKAGE_INSTALLATION.md#linux-quick-start) and change
`VERSION=0.9.5` to `VERSION=1.0.0-rc.3` in the block in Appendix A.
Confirm the signing subkey for that tag before installation.
Check both response types after enabling the filter.
For an existing installation, follow the [upgrade](PACKAGE_INSTALLATION.md#upgrade)
or [rollback](PACKAGE_INSTALLATION.md#rollback) procedure and restart NGINX.

---

## 3. Install Path Tiers

| Tier | Meaning | Example |
|------|---------|---------|
| **Primary** | Recommended path for an existing NGINX installation | Signed DEB/RPM artifact from the [Package Installation Guide](PACKAGE_INSTALLATION.md#linux-quick-start) |
| **Secondary** | Supported path with more steps or automatic setup | `tools/install.sh`, Docker source build, manual source build |
| **Convenience** | Not part of the project CI pipeline | Homebrew tap (macOS) |

- **Primary** — Use the signed package for the exact NGINX version, platform, and architecture. The package guide covers artifact selection, signature checks, installation, loader setup, verification, upgrade, and rollback.
- **Secondary** — Use `tools/install.sh` when you want automatic loader wiring on a supported nginx.org build. It can restart NGINX. On Ubuntu 26.04 with nginx.org NGINX, use `SOURCE=deb` and the package guide instead. The published v0.9.5 installer rejects the Rust coreutils `basename` path there. Use a source build when no package matches the exact NGINX version or architecture.
- **Convenience** — Homebrew support remains experimental.

---

## 4. Secondary: Install Script

**Tier: Secondary**

On Ubuntu 26.04, the published v0.9.5 installer rejects the Rust coreutils
path for `basename`. For nginx.org NGINX there, use `SOURCE=deb` with the
[signed DEB procedure](PACKAGE_INSTALLATION.md#download-and-install).
For Ubuntu archive NGINX, the block below selects a signed Ubuntu-native DEB
by suite, full package revision and architecture. Check `dpkg-query -W nginx`
and `apt-cache policy nginx` first. The DEB path skips the generic installer
and its restart. APT hooks can still restart NGINX.
For existing loaders, [check the migration steps](UBUNTU-LTS-NGINX-COMPATIBILITY.md#3-install-the-ubuntu-native-package) first.
After installation, [verify the loader and enable the filter](PACKAGE_INSTALLATION.md#serve-your-first-markdown-page).
For other supported nginx.org builds, the block runs the generic installer.

### Usage

Confirm the [signing subkey](GPG_KEY_MANAGEMENT.md) through an independent
channel. Run this block in Bash. It verifies the selected artifact before installation. If you already have a verified public key file, set
`RELEASE_KEY_PATH` to its path. Otherwise the block downloads the tagged
repository copy and checks the signature against the pinned fingerprint.

```bash
(
# Step 1: Download the signed artifact for this build.
set -euo pipefail
RELEASE_TAG=v0.9.5
RELEASE_BASE="https://github.com/cnkang/nginx-markdown-for-agents/releases/download/${RELEASE_TAG}"
as_root() {
    if (( EUID == 0 )); then "$@"; else sudo "$@"; fi
}
NGINX_BUILD="$(nginx -v 2>&1)"
NGINX_LINE="$(printf '%s\n' "$NGINX_BUILD" | awk '/^nginx version: nginx\// {print}')"
[[ -n "$NGINX_LINE" && "$NGINX_LINE" != *$'\n'* ]] || { echo 'Cannot identify NGINX build' >&2; exit 1; }
if [[ "$NGINX_LINE" == *" (Ubuntu)" ]]; then
    SUITE="$(. /etc/os-release && [[ "${ID:-}" == ubuntu ]] && printf '%s' "$VERSION_ID")"
    ARCH="$(dpkg --print-architecture)"
    REV="$(dpkg-query -W -f='${Version}' nginx)"
    if [[ "$NGINX_LINE" != "nginx version: nginx/${REV%%-*} (Ubuntu)" ]]; then
        echo "NGINX build does not match installed nginx package $REV" >&2
        exit 1
    fi
    ASSET="nginx-module-markdown-for-agents-ubuntu_${RELEASE_TAG#v}_ubuntu-${SUITE}_nginx-${REV}_${ARCH}.deb"
elif [[ "$RELEASE_TAG" == v0.9.5 && -r /etc/os-release ]] &&
    ( . /etc/os-release && [[ "${ID:-}" == ubuntu && "${VERSION_ID:-}" == 26.04 ]] ); then
    echo 'Ubuntu 26.04 with nginx.org NGINX requires SOURCE=deb in the Linux package quick start.' >&2
    exit 1
else
    ASSET="nginx-markdown-for-agents-installer-${RELEASE_TAG}.sh"
fi
TRUSTED_FINGERPRINT=15C792438EAA762B421E60D21E8D41E7D19A8A75
WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT
GNUPGHOME="$WORKDIR/gnupg"
mkdir -m 700 "$GNUPGHOME"
if [[ -z "${RELEASE_KEY_PATH:-}" ]]; then
    RELEASE_KEY_PATH="$WORKDIR/release.asc"
    curl -fsSL -o "$RELEASE_KEY_PATH" \
      "https://raw.githubusercontent.com/cnkang/nginx-markdown-for-agents/${RELEASE_TAG}/packaging/nginx-markdown-for-agents-release.asc"
fi
gpg --batch --homedir "$GNUPGHOME" --import "$RELEASE_KEY_PATH"
for file in SHA256SUMS SHA256SUMS.asc; do
    curl --proto '=https' --tlsv1.2 -fsSL -o "$WORKDIR/$file" "$RELEASE_BASE/$file"
done
VALIDSIG="$(gpg --batch --homedir "$GNUPGHOME" --status-fd=1 \
    --verify "$WORKDIR/SHA256SUMS.asc" "$WORKDIR/SHA256SUMS" \
    | awk '$2 == "VALIDSIG" { print toupper($3) }')"
[[ "$VALIDSIG" == "$TRUSTED_FINGERPRINT" ]] || { echo "Unexpected signer" >&2; exit 1; }
CHECKSUM_LINE="$(awk -v file="$ASSET" '$2 == file { print; count++ }
    END { exit count == 1 ? 0 : 1 }' "$WORKDIR/SHA256SUMS")" || {
    echo "Expected exactly one signed checksum for $ASSET. Check $RELEASE_TAG assets or build from source." >&2
    exit 1
}
curl --proto '=https' --tlsv1.2 -fsSL -o "$WORKDIR/$ASSET" "$RELEASE_BASE/$ASSET"
printf '%s\n' "$CHECKSUM_LINE" | (cd "$WORKDIR" && sha256sum -c -)
if [[ "$ASSET" == *.deb ]]; then
    # The published v0.9.5 DEB creates a loader before APT hooks run.
    # Read directive arguments across lines. Ignore comments outside quotes.
    if ! as_root nginx -T | awk '
        function token() {
            if (word == "") return
            if (pos == 0) loader = (word == "load_module")
            if (pos == 1 && loader && word ~ /(^|\/)ngx_http_markdown_filter_module[.]so$/) found = 1
            pos++
            word = ""
        }
        {
            for (i = 1; i <= length($0); i++) {
                c = substr($0, i, 1)
                if (c == "\\") { word = word substr($0, ++i, 1); continue }
                if (quote) {
                    if (c == quote) quote = ""
                    else word = word c
                } else if (c == "#" && word == "") break
                else if (c == "\"" || c == "\047") quote = c
                else if (c ~ /[;{}]/) { token(); pos = 0 }
                else if (c ~ /[[:space:]]/) token()
                else word = word c
            }
            if (!quote) token()
        }
        END { exit (found || quote != "") }'; then
        echo 'Check nginx -t and existing Markdown loaders before installing. See the Ubuntu migration guide.' >&2
        exit 1
    fi
    as_root apt install "$WORKDIR/$ASSET"
    as_root nginx -t
    echo 'Verify the Ubuntu module loader before enabling markdown_filter. Do not add a second load_module.'
    exit 0
fi
sudo env VERSION="$RELEASE_TAG" bash "$WORKDIR/$ASSET"
sudo nginx -t
if command -v systemctl >/dev/null 2>&1 && [[ -d /run/systemd/system ]] \
    && systemctl cat nginx >/dev/null 2>&1; then
    sudo systemctl restart nginx
else
    sudo nginx -s stop
    while sudo test -e /run/nginx.pid; do sleep 0.2; done
    sudo nginx
fi
)
```

For an NGINX upgrade with stale module snippets, add
`AUTO_DISABLE_STALE_MODULE=1` immediately after `sudo env` in the verified
sequence above. Return to [the HTTP checks](#2-shortest-success-path).

The script requires `sudo` (root privileges) to write the module binary and modify NGINX configuration files.
By default, the installer requires a release-signed `SHA256SUMS` manifest and refuses artifacts whose signature, key, manifest entry, or digest verification is unavailable.

### Auto-Wiring Behavior

The install script performs the following automatically:

1. Detects the NGINX version from `nginx -V`, the libc flavor from the host, and the architecture from `uname -m`.
2. Downloads the correct pre-built binary from GitHub Releases.
3. Verifies the SHA-256 checksum of the downloaded binary.
4. Copies the `.so` file to the NGINX modules directory.
5. Wires the `load_module` directive into the NGINX configuration:
   - Absolute path: `load_module /usr/lib/nginx/modules/ngx_http_markdown_filter_module.so;`
   - Relative path: `load_module modules/ngx_http_markdown_filter_module.so;`
6. Enables `markdown_filter on;` automatically (prefers `conf.d` snippet, falls back to `http {}` insertion).
7. Runs `nginx -t` and prints a targeted manual-action list only if auto-wiring is incomplete.

### Integrity Guardrails (Install Script)

- Default behavior: installation fails when the selected artifact cannot pass
  authentication against the release's signed `SHA256SUMS` manifest. The
  installer downloads `SHA256SUMS` and `SHA256SUMS.asc` from the same release.
  It verifies the detached signature with the pinned public key embedded in the
  installer. It binds the artifact hash to its exact entry in the verified
  manifest. It also cross-checks the manifest digest against the release API digest
  when one is present. The standalone installer does not trust a public key
  downloaded from the same release. If the signature, key, manifest, or
  fingerprint trust material is missing, the installer fails closed and does
  not install the artifact.
- `TRUSTED_FINGERPRINT` pins the embedded release signing key. The default is
  the fingerprint of the signing subkey of the checked-in release key
  (`packaging/nginx-markdown-for-agents-release.asc`). Operators maintaining a
  replacement installer must update the embedded key and verify its
  independently authenticated fingerprint before changing this value.
- `DOWNLOAD_URL_OVERRIDE` (operator-supplied URL) always requires
  `DOWNLOAD_SHA256`.
  The operator-supplied digest is the independent trust anchor for that path.
  The installer performs no manifest download or GPG verification.
- The installer has no checksumless bypass. If an independently authenticated
  digest is unavailable, withhold the binary installation and use the manual
  source-build path instead.
- `NGINX_BIN` optionally overrides PATH discovery with an operator-chosen
  absolute path to the nginx executable. Without it, a PATH-discovered nginx
  must live in a trusted system executable directory. When running as root the
  resolved binary must also have root ownership and must not be writable by
  group or other users.

After the script completes, restart NGINX:

```bash
sudo nginx -t && sudo systemctl restart nginx
```

Restart NGINX. A reload is not enough here. The installer replaces the file
at a path that the master already loaded, and the master keeps that mapping,
so a reload would serve the earlier module. On systems without systemd, stop
NGINX, wait for the master to exit, then start it:

```bash
sudo nginx -s stop
while sudo test -e /run/nginx.pid; do sleep 0.2; done
sudo nginx
```

### When to Use a Different Method

- Your NGINX version is not in the [Compatibility Matrix](#7-compatibility-matrix) → use [Manual Source Build](#6-secondary-manual-source-build)
- You need a fully self-contained Docker image → use [Docker Source Build](#5-secondary-docker-source-build)
- You are on macOS → use [Manual Source Build](#6-secondary-manual-source-build) (no pre-built macOS binaries)

---

## 4.1 Convenience: Homebrew Tap (macOS)

**Tier: Convenience**

You can install this project from a dedicated Homebrew tap on macOS:

```bash
brew tap cnkang/nginx-markdown
brew install cnkang/nginx-markdown/nginx-markdown-module
```

Notes:
- If you publish and maintain your own tap, replace `cnkang/nginx-markdown` with your tap name.
- The formula ties to the immutable full-commit archive produced by the release
  workflow, not the movable tag archive.
- Generate SHA-256 from that published full-commit artifact, not local `git archive`.
- Tap publish and macOS post-release verification automation have documentation in [`docs/guides/HOMEBREW_TAP_RELEASE.md`](./HOMEBREW_TAP_RELEASE.md).

If you need deterministic control over compiler flags or local patching, use [Manual Source Build](#6-secondary-manual-source-build).

---

## 4.2 Primary: Linux Package Artifacts

**Tier: Primary** (release gate)

For DEB/RPM availability, exact artifact naming, authenticated checksum and
signature verification, supported distributions, installation, upgrade, and
rollback, use the [Package Installation Guide](PACKAGE_INSTALLATION.md).

The strategy in [PACKAGE_DISTRIBUTION.md](PACKAGE_DISTRIBUTION.md) serves
release and packaging maintainers. It describes the release matrix, manifest,
signing, and repository-publishing contract. It is not a second operator
installation procedure.

If the target release does not publish an artifact for the exact NGINX version
and architecture, use [Manual Source Build](#6-secondary-manual-source-build).

---

## 5. Secondary: Docker Source Build

**Tier: Secondary**

For a fully self-contained Docker image that compiles the module from source, use the provided multi-stage Dockerfile. It builds against the exact official `nginx` image you run.

- [`examples/docker/Dockerfile.official-nginx-source-build`](../../examples/docker/Dockerfile.official-nginx-source-build)

This follows the official-image multi-stage pattern:

1. Start from an official `nginx` image.
2. Install build dependencies in the build stage.
3. Clone this repository inside the image.
4. Compile the module in the build stage.
5. Copy the resulting `.so` into a clean official `nginx` runtime stage.
6. Run NGINX as the image's unprivileged `nginx` user on port `8080`, with
   PID and temporary files under `/tmp`.

### Platform-Specific Build Notes

- **Alpine-based** official images ship the matching NGINX source tree at `/usr/src/nginx-<version>`. When that tree is absent, the Dockerfile downloads the matching tarball.
- **Debian-based** official images do not currently provide a matching `nginx-dev` package. The Dockerfile downloads the exact matching NGINX source tarball for the build stage only.
- In all cases, the runtime stage keeps the official `nginx` image and adds
  only the module, example content, and the non-root runtime configuration.

### Build Examples

```bash
MODULE_SHA="$(git rev-parse HEAD)"

# mainline
docker build \
  -f examples/docker/Dockerfile.official-nginx-source-build \
  --build-arg NGINX_IMAGE=nginx:mainline \
  --build-arg MODULE_REPO=https://github.com/cnkang/nginx-markdown-for-agents.git \
  --build-arg MODULE_REF=main \
  --build-arg MODULE_SHA="${MODULE_SHA}" \
  -t nginx-markdown:mainline \
  .

# mainline-alpine
docker build \
  -f examples/docker/Dockerfile.official-nginx-source-build \
  --build-arg NGINX_IMAGE=nginx:mainline-alpine \
  --build-arg MODULE_REPO=https://github.com/cnkang/nginx-markdown-for-agents.git \
  --build-arg MODULE_REF=main \
  --build-arg MODULE_SHA="${MODULE_SHA}" \
  -t nginx-markdown:mainline-alpine \
  .

# stable
docker build \
  -f examples/docker/Dockerfile.official-nginx-source-build \
  --build-arg NGINX_IMAGE=nginx:stable \
  --build-arg MODULE_REPO=https://github.com/cnkang/nginx-markdown-for-agents.git \
  --build-arg MODULE_REF=main \
  --build-arg MODULE_SHA="${MODULE_SHA}" \
  -t nginx-markdown:stable \
  .

# stable-alpine
docker build \
  -f examples/docker/Dockerfile.official-nginx-source-build \
  --build-arg NGINX_IMAGE=nginx:stable-alpine \
  --build-arg MODULE_REPO=https://github.com/cnkang/nginx-markdown-for-agents.git \
  --build-arg MODULE_REF=main \
  --build-arg MODULE_SHA="${MODULE_SHA}" \
  -t nginx-markdown:stable-alpine \
  .
```

### Run and Verify

```bash
docker run --rm -p 8080:8080 nginx-markdown:mainline

# Markdown conversion
curl -sD - -o /dev/null -H "Accept: text/markdown" http://127.0.0.1:8080/

# HTML passthrough (unchanged)
curl -sD - -o /dev/null -H "Accept: text/html" http://127.0.0.1:8080/
```

---

## 6. Secondary: Manual Source Build

**Tier: Secondary**

Compile the module from source when you use a custom NGINX build or a platform without pre-built binaries. This section covers the Rust library build, NGINX module compilation, and platform prerequisites. The manual path fits custom builds and unsupported platforms.

**Existing NGINX server:** do not replace the installed server with the standalone `/usr/local/nginx` build below. Use [Build for an Existing NGINX Server](#build-for-an-existing-nginx-server) to build a dynamic module against that server's exact source and configuration. Steps 4 through 7 install and start a separate server and are not an upgrade path for an existing installation.

### Scope and Verification Notes

- This section includes both Rust converter build steps and manual NGINX module compilation steps.
- The top-level repository `Makefile` builds the Rust library and generated header, but does **not** compile NGINX itself.
- NGINX compilation requires a local NGINX source tree and platform-specific build dependencies.
- For local development builds and standalone test binaries, see `docs/guides/BUILD_INSTRUCTIONS.md`.

### Build for an Existing NGINX Server

Use this procedure when NGINX is already installed, including a distribution
archive package. Build a dynamic module for that server and do not install a
second NGINX binary.

1. Record the installed server's identity and module directory. Point
   `NGINX_BIN` at the executable used by the installed service, not a new
   build.

   ```bash
   NGINX_BIN="$(command -v nginx)"  # Replace with the executable used by the installed service.
   sudo "$NGINX_BIN" -v
   sudo "$NGINX_BIN" -V
   ```

   The `-v` output gives the exact installed version. The `-V` output lists
   the configure arguments and `--modules-path` that produced that binary.

2. Obtain the source and build configuration that produced the installed
   binary. For a distribution package, use the matching source package with
   its patches and build rules. For an upstream or custom build, use the
   matching source tree and the exact configure options from `nginx -V`. Do
   not use an upstream tarball with different patches, or drop configure
   options, because the resulting module can have a different ABI.

3. Follow [Step 1: Clone the Repository](#step-1-clone-the-repository) and
   [Step 2: Build the Rust Library](#step-2-build-the-rust-library) below to
   clone the repository and build the Rust library. Then build only the
   dynamic module from the matching NGINX source tree. Use every exact
   configure argument reported by `nginx -V`, preserve quoting, and append
   only `--add-dynamic-module`. Keep `--with-compat` only when the installed
   server reports it. `NGX_MARKDOWN_RUST_FEATURES=default` matches Step 2's
   Cargo default features (`prune_noise_regions` and `streaming`). If you
   built Rust with `--no-default-features` or another feature set, set
   `NGX_MARKDOWN_RUST_FEATURES` to that exact comma-separated list (`none`
   when no features) so the C build matches the library.

   ```bash
   cd /path/to/matching-nginx-source
   export MODULE_PATH=/path/to/nginx-markdown-for-agents/components/nginx-module
   export NGX_MARKDOWN_RUST_FEATURES=default
   # Example only: use the complete configure arguments from nginx -V.
   ./configure --prefix=/etc/nginx --modules-path=/usr/lib/nginx/modules \
       --with-compat --add-dynamic-module="$MODULE_PATH"
   make -j"$(nproc)" modules
   ls -lh objs/ngx_http_markdown_filter_module.so
   ```

   Do not run `make install`. That target installs files into the source
   tree's prefix and can replace the existing server binary or configuration.

4. Before you choose the destination, inspect the installed server's
   configuration with `"$NGINX_BIN" -T` and the service's effective `-c` and
   `-p` options. Look for an existing `load_module` directive that names
   `ngx_http_markdown_filter_module.so`. Set `MODULE_LOADER_PRESENT=1` when
   that directive exists, even when its path differs from `MODULE_SO`.
   Otherwise set `MODULE_LOADER_PRESENT=0`. Use this flag in Step 5 to decide
   whether to add a loader. Keep `MODULE_WAS_PRESENT` as the separate
   file-existence flag for backup and restart decisions. If a loader exists,
   set `MODULE_SO` to that directive's absolute path, even outside
   `MODULES_DIR`. Resolve a relative `load_module` path against the NGINX
   prefix. When no loader exists, set absolute `MODULES_DIR` from
   `--modules-path` in `nginx -V`, resolving a relative value against
   `--prefix`, and use `$MODULES_DIR/ngx_http_markdown_filter_module.so`. When
   no `--modules-path` appears, use the absolute `prefix/modules` path. Create
   the directory. If a module already exists at `MODULE_SO`, retain it as
   `MODULE_SO.previous` before you install the new file. Each upgrade replaces
   an existing `.previous` with a fresh backup of the current module. An
   interrupted run leaves `$STATE_FILE` in place until reconciliation, so a
   retry cannot overwrite the known-working backup with unvalidated bytes.
   Before changing module files, Step 4 writes `$STATE_FILE` with `0` for a
   first install or `1` for an upgrade. If that file exists, stop and
   reconcile the interrupted attempt before retrying. After the fresh backup
   commits, Step 4 writes `$BACKUP_READY_FILE` and only then replaces
   `MODULE_SO`.

   ```bash
   # Preserve an operator-supplied MODULE_SO. Defaults derive from nginx -V.
   MODULES_DIR="${MODULES_DIR:-/usr/lib/nginx/modules}"  # Absolute path; resolve relative values against --prefix.
   MODULE_SO="${MODULE_SO:-$MODULES_DIR/ngx_http_markdown_filter_module.so}"
   MODULE_LOADER_PRESENT="${MODULE_LOADER_PRESENT:-0}"  # Set to 1 when the Step 4 nginx -T inspection found a loader for this module.
   STATE_FILE="$MODULE_SO.install-state"
   BACKUP_READY_FILE="$MODULE_SO.backup-ready"
   install_module() {
       local tmp state_tmp ready_tmp
       if sudo test -e "$STATE_FILE"; then
           echo "Install state $STATE_FILE exists. Reconcile the interrupted attempt before retrying." >&2
           return 1
       elif sudo test -e "$BACKUP_READY_FILE"; then
           echo "Backup-ready marker $BACKUP_READY_FILE exists without STATE_FILE. Confirm MODULE_SO, remove the marker, then retry." >&2
           return 1
       fi
       MODULE_WAS_PRESENT=0
       sudo install -d "$(dirname "$MODULE_SO")" || return 1
       if sudo test -e "$MODULE_SO"; then
           MODULE_WAS_PRESENT=1
       fi
       state_tmp="$(mktemp)" || return 1
       printf '%s\n' "$MODULE_WAS_PRESENT" > "$state_tmp" || { rm -f "$state_tmp"; return 1; }
       if ! sudo install -m 0644 "$state_tmp" "$STATE_FILE"; then
           rm -f "$state_tmp"
           return 1
       fi
       rm -f "$state_tmp"
       if [ "$MODULE_WAS_PRESENT" -eq 1 ]; then
           tmp="$(sudo mktemp "$MODULE_SO.previous.XXXXXX")" || return 1
           if ! sudo cp -p "$MODULE_SO" "$tmp"; then
               sudo rm -f "$tmp"
               return 1
           fi
           if ! sudo mv -f "$tmp" "$MODULE_SO.previous"; then
               sudo rm -f "$tmp"
               return 1
           fi
           ready_tmp="$(mktemp)" || return 1
           printf 'ready\n' > "$ready_tmp" || { rm -f "$ready_tmp"; return 1; }
           if ! sudo install -m 0644 "$ready_tmp" "$BACKUP_READY_FILE"; then
               rm -f "$ready_tmp"
               return 1
           fi
           rm -f "$ready_tmp"
       fi
       sudo install -m 0644 objs/ngx_http_markdown_filter_module.so "$MODULE_SO" || return 1
   }
   if ! install_module; then
       echo "Module installation failed. Stop here and resolve the error before continuing." >&2
   fi
   ```

5. When `MODULE_LOADER_PRESENT` is 1, retain the existing module loader and
   its `load_module` directive. Do not add a second loader. When it is 0, add
   the module at the main context. Enable the filter with `markdown_filter` in
   the intended HTTP context (`http`, `server`, or `location`). Keep the
   existing HTTP settings and server blocks.

   ```nginx
   # Add only when MODULE_LOADER_PRESENT=0. When it is 1, keep the existing loader.
   load_module /usr/lib/nginx/modules/ngx_http_markdown_filter_module.so;

   http {
       # Keep the existing HTTP settings and server blocks.
       markdown_filter on;
   }
   ```

   Replace the load path with the absolute `$MODULE_SO` when you add it.

6. Identify the systemd unit that runs the installed master. Assign its name
   to `UNIT` and check that `ExecStart` uses `$NGINX_BIN`. Use the same
   effective `-c` and `-p` options as that unit when you test the
   configuration. On success, restart `$UNIT` when the running master already
   loads this module path before this install. Reload `$UNIT` when loading it
   for the first time. A reload cannot replace a module the master maps, so
   when `$MODULE_WAS_PRESENT` is 1, require a restart.

   ```bash
   UNIT="<unit-name>"  # Unit whose ExecStart uses $NGINX_BIN.
   systemctl show -p ExecStart "$UNIT"
   NGINX_ARGS=()  # Add the service's effective -c and -p options when used.
   activate_module() {
       if ! MODULE_WAS_PRESENT="$(sudo cat "$STATE_FILE")"; then
           echo "Install state $STATE_FILE is missing. Do not start or reload yet." >&2
           return 1
       fi
       case "$MODULE_WAS_PRESENT" in
           0|1) ;;
           *) echo "Install state $STATE_FILE is invalid. Do not start or reload." >&2; return 1 ;;
       esac
       if [ "$MODULE_WAS_PRESENT" -eq 1 ] && ! sudo test -e "$BACKUP_READY_FILE"; then
           echo "Backup-ready marker $BACKUP_READY_FILE is missing. Do not start or reload." >&2
           return 1
       fi
       if ! sudo "$NGINX_BIN" "${NGINX_ARGS[@]}" -t; then
           if [ "$MODULE_WAS_PRESENT" -eq 1 ]; then
               if sudo test -e "$MODULE_SO.previous"; then
                   sudo cp -p "$MODULE_SO.previous" "$MODULE_SO" || return 1
               else
                   echo "Upgrade backup is missing. Keep $STATE_FILE and reconcile manually." >&2
                   return 1
               fi
           else
               sudo rm -f "$MODULE_SO" || return 1
           fi
           echo "Restore the previous module configuration, then rerun the test." >&2
           return 1
       fi
       if [ "$MODULE_WAS_PRESENT" -eq 1 ]; then
           sudo systemctl restart "$UNIT" || return 1
       else
           sudo systemctl reload "$UNIT" || return 1
       fi
       sudo rm -f "$BACKUP_READY_FILE" "$STATE_FILE" "$MODULE_SO.previous"
   }
   if ! activate_module; then
       echo "Module activation failed. Stop here and resolve the error before continuing." >&2
   fi
   ```

   If `nginx -t` fails, the block reads `MODULE_WAS_PRESENT` from `STATE_FILE`
   and restores `MODULE_SO.previous` only when it is 1 and
   `$BACKUP_READY_FILE` exists. On a first install it removes the new file
   even if a stale `.previous` file exists. Revert your `load_module` and
   `markdown_filter` edits, run `nginx -t`, and restart NGINX before treating
   the rollback as complete. Only then remove `$BACKUP_READY_FILE` and then
   `STATE_FILE`. Do not reload or restart until the test succeeds. The running
   master has not loaded the new file.

   Cleanup removes `$BACKUP_READY_FILE` before `STATE_FILE`, so an interruption
   keeps the state value available. If only `$BACKUP_READY_FILE` remains,
   confirm `MODULE_SO` is the intended working module, remove the marker, then
   retry.

   If an attempt stops partway, reconcile from `STATE_FILE` and
   `$BACKUP_READY_FILE` rather than from current files. With state `0`, remove
   `MODULE_SO` even if a stale `.previous` exists, revert the loader
   configuration edits, run `nginx -t`, and restart NGINX before clearing
   `$BACKUP_READY_FILE` and `STATE_FILE`, then retry Step 4. With state `1` and
   `$BACKUP_READY_FILE` present, the fresh backup committed, so restore
   `.previous` over `MODULE_SO`, revert your configuration edits, run
   `nginx -t`, and restart NGINX before treating the rollback as complete.
   Then clear `$BACKUP_READY_FILE` and `STATE_FILE`, and retry Step 4. With
   state `1` and no `$BACKUP_READY_FILE`, the backup phase did not complete, so
   preserve the intact current `MODULE_SO`. Clear `STATE_FILE` only after
   those steps, then retry Step 4. Cleanup runs only after `nginx -t` and the
   service action succeed, so a retry after an incomplete backup starts from
   the intact working module and creates a fresh backup.

   For a non-systemd server, test with the same options, apply the same
   `STATE_FILE` / `$BACKUP_READY_FILE` state and restore logic, remove the
   backup and both state files after the service action succeeds, and run
   `sudo "$NGINX_BIN" "${NGINX_ARGS[@]}" -s reload` for a first install.
   Stop and start the same installed master when replacing an already present
   module.

7. Verify a location that has `markdown_filter on` through the running
   server. Send both Accept values. Expect `Content-Type: text/markdown` for
   `Accept: text/markdown`, HTML for `Accept: text/html`, and `Vary: Accept` or
   `Vary: *` on both responses.

   ```bash
   curl -sD - -o /dev/null -H "Accept: text/markdown" http://127.0.0.1/
   curl -sD - -o /dev/null -H "Accept: text/html" http://127.0.0.1/
   ```

   Replace the URL with the configured location. Do not start the standalone
   `/usr/local/nginx/sbin/nginx` binary.

### Build Requirements

| Component | Minimum Version | Purpose |
|-----------|----------------|---------|
| **Rust Toolchain** | 1.98.1+ | Building the Rust converter (pinned baseline) |
| **Cargo** | 1.98.1+ | Rust package manager (included with Rust) |
| **cbindgen** | 0.29.4 | Generating C header files from Rust |
| **NGINX** | 1.24.0+ | Web server (source code required for module compilation) |
| **GCC/Clang** | GCC 4.8+ or Clang 3.4+ | C compiler for NGINX module |
| **Make** | 3.81+ | Build automation |
| **PCRE** | 8.0+ | Regular expression library (NGINX dependency) |
| **zlib** | 1.2.0+ | gzip/deflate support and NGINX dependency |
| **libbrotlidec** | 1.0.10, 1.1.1, or 1.2.1+ | Brotli decoder library (required for the C-side streaming Brotli path. CVE-2026-111497 affects 1.0.3 through 1.2.0. Official Linux modules bundle 1.2.1. The Rust converter always includes Brotli decoding) |
| **OpenSSL** | 1.0.2+ | SSL/TLS support (optional, for HTTPS) |

**Development Headers Required:**
- PCRE development headers (`pcre-devel` or `libpcre3-dev`)
- zlib development headers (`zlib-devel` or `zlib1g-dev`)
- Brotli decoder development headers (`brotli-devel` or `libbrotli-dev`) —
  required for the C-side streaming Brotli path (`NGX_MARKDOWN_BROTLI_STREAMING=on`).
  The Rust converter always includes Brotli decoding, so a build without the
  C-side library still supports the Brotli encoding through the bounded
  full-buffer decoder. The capability gate reports the actual build state
- OpenSSL development headers (`openssl-devel` or `libssl-dev`) — optional

Official Linux modules and the Homebrew formula bundle the Brotli decoder, so
the host needs no Brotli package. A custom build links the host library at
build time and runtime, so it must provide a release with the CVE-2026-111497
fix. The fixed releases are 1.0.10, 1.1.1, and 1.2.1 and later.

### Platform-Specific Prerequisites

#### Ubuntu / Debian

```bash
# Update package list
sudo apt-get update

# Install build essentials
sudo apt-get install -y build-essential

# Install NGINX dependencies
sudo apt-get install -y libpcre3 libpcre3-dev zlib1g zlib1g-dev libssl-dev pkg-config
# Optional, for Brotli streaming (official release artifacts enable it)
sudo apt-get install -y libbrotli-dev

# Install Rust (if not already installed)
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
source $HOME/.cargo/env

# Install cbindgen
cargo install cbindgen --version 0.29.4 --locked

# Download NGINX source (example for 1.24.0)
cd /tmp
wget https://nginx.org/download/nginx-1.24.0.tar.gz
tar -xzf nginx-1.24.0.tar.gz
```

#### Ubuntu-native NGINX package

If your host uses the NGINX package from the Ubuntu archive, install
`nginx-module-markdown-for-agents-ubuntu`, not the nginx.org module package.
The two channels have different binary compatibility signatures. A module
built for one channel does not load on the other. See
[UBUNTU-LTS-NGINX-COMPATIBILITY.md](UBUNTU-LTS-NGINX-COMPATIBILITY.md) for
the native package procedure. The project supports and release-blocks Ubuntu
24.04 with native NGINX 1.24.0 on amd64 and arm64.

#### CentOS / RHEL / Rocky Linux

```bash
# Install development tools
sudo yum groupinstall -y "Development Tools"

# Install NGINX dependencies
sudo yum install -y pcre pcre-devel zlib zlib-devel openssl openssl-devel pkgconf-pkg-config
# Optional, for Brotli streaming (official release artifacts enable it)
sudo yum install -y brotli-devel

# Install Rust (if not already installed)
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
source $HOME/.cargo/env

# Install cbindgen
cargo install cbindgen --version 0.29.4 --locked

# Download NGINX source (example for 1.24.0)
cd /tmp
wget https://nginx.org/download/nginx-1.24.0.tar.gz
tar -xzf nginx-1.24.0.tar.gz
```

#### macOS

```bash
# Install Xcode Command Line Tools
xcode-select --install

# Install Homebrew (if not already installed)
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# Install dependencies
brew install pcre openssl pkgconf
# Optional, for Brotli streaming (official release artifacts enable it)
brew install brotli

# Install Rust (if not already installed)
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
source $HOME/.cargo/env

# For Apple Silicon (M1/M2/M3), ensure ARM64 toolchain
rustup target add aarch64-apple-darwin

# Install cbindgen
cargo install cbindgen --version 0.29.4 --locked

# Download NGINX source (example for 1.24.0)
cd /tmp
curl -O https://nginx.org/download/nginx-1.24.0.tar.gz
tar -xzf nginx-1.24.0.tar.gz
```

#### Verify Prerequisites

```bash
# Check Rust version
rustc --version  # Should be 1.98.1 or higher

# Check Cargo version
cargo --version

# Check cbindgen installation
cbindgen --version

# Check GCC/Clang version
gcc --version    # or clang --version

# Check Make version
make --version
```

### Step 1: Clone the Repository

```bash
git clone https://github.com/cnkang/nginx-markdown-for-agents.git
cd nginx-markdown-for-agents
```

### Step 2: Build the Rust Library

The Rust converter must be built before compiling the NGINX module.

#### Option A: Using the Makefile (Recommended)

```bash
# Build release version and copy headers (recommended)
make

# Or run the steps separately:
# make rust-lib
# make copy-headers
```

#### Option B: Manual Build

```bash
cd components/rust-converter

# Build release version for the current platform triple.
# The module configure script only accepts target/<triple>/release/ archives,
# so pass the platform triple explicitly (or run `make rust-lib`, which does
# this and also copies the header):
cargo build --release --target "$(rustc -vV | sed -n 's/^host: //p')"

# Generate C header file
cbindgen --config cbindgen.toml --crate nginx-markdown-converter --output include/markdown_converter.h

# Copy header to nginx-module directory
cp include/markdown_converter.h ../nginx-module/src/

cd ..
```

#### Platform-Specific Rust Build Notes

**macOS (Apple Silicon):**
```bash
cd components/rust-converter
cargo build --target aarch64-apple-darwin --release
cd ..
```

**macOS (Intel):**
```bash
cd components/rust-converter
cargo build --target x86_64-apple-darwin --release
cd ..
```

**Linux (cross-compilation):**
```bash
rustup target add x86_64-unknown-linux-gnu
cargo build --target x86_64-unknown-linux-gnu --release
```

#### Verify Rust Build

```bash
# Check that the library was created (path depends on target architecture)
find components/rust-converter/target -path '*/release/libnginx_markdown_converter.a' -maxdepth 4

# Check that the header was generated
ls -lh components/nginx-module/src/markdown_converter.h
```

### Step 3: Build the NGINX Module

#### Prepare NGINX Source

```bash
# Navigate to NGINX source directory
cd /tmp/nginx-1.24.0

# Set module path (adjust to your actual path)
export MODULE_PATH=/path/to/nginx-markdown-for-agents/components/nginx-module
```

#### Configure as a Dynamic Module (Recommended)

Dynamic modules load/unload without recompiling NGINX.

The default shown below matches the Rust library's Cargo default features. If
you built Rust with a different final feature set, export the matching
comma-separated `NGX_MARKDOWN_RUST_FEATURES` value before `./configure`. Use
`NGX_MARKDOWN_RUST_FEATURES=none` with `cargo build --no-default-features`.
The module configuration consumes this explicit contract instead of probing
the LLVM LTO archive with the system `nm`.

```bash
export NGX_MARKDOWN_RUST_FEATURES=default
./configure \
    --prefix=/usr/local/nginx \
    --with-compat \
    --add-dynamic-module=$MODULE_PATH \
    --with-http_ssl_module \
    --with-pcre
```

#### Configure as a Static Module

Static modules compile directly into the NGINX binary.

```bash
export NGX_MARKDOWN_RUST_FEATURES=default
./configure \
    --prefix=/usr/local/nginx \
    --add-module=$MODULE_PATH \
    --with-http_ssl_module \
    --with-pcre
```

#### Common Configuration Options

| Option | Description |
|--------|-------------|
| `--prefix=/path` | Installation directory (default: `/usr/local/nginx`) |
| `--with-http_ssl_module` | Enable HTTPS support |
| `--with-pcre` | Enable PCRE for regex support |
| `--with-debug` | Enable debug logging (useful for development) |
| `--with-cc-opt="-O2"` | Additional compiler flags |

**Example with custom paths:**
```bash
./configure \
    --prefix=/opt/nginx \
    --add-dynamic-module=$MODULE_PATH \
    --with-http_ssl_module \
    --with-pcre=/usr/local/pcre \
    --with-zlib=/usr/local/zlib \
    --with-openssl=/usr/local/openssl
```

#### Compile

```bash
# Compile (use a parallelism value appropriate for your platform)
# Linux example:
make -j$(nproc)

# macOS example:
# make -j$(sysctl -n hw.ncpu)
```

#### Verify Module Compilation

```bash
# For dynamic modules, check that the .so file was created
ls -lh objs/ngx_http_markdown_filter_module.so

# For static modules, check that NGINX binary was created
ls -lh objs/nginx
```

### Step 4: Install

**Standalone path only:** this step and Steps 5 through 7 install and start a
separate NGINX under `/usr/local/nginx`. For an existing NGINX server, use
[Build for an Existing NGINX Server](#build-for-an-existing-nginx-server)
instead. Do not run `make install` or start `/usr/local/nginx/sbin/nginx` for
an existing installation.

```bash
# From the NGINX source directory
sudo make install

# For dynamic modules, copy the .so to the modules directory
sudo mkdir -p /usr/local/nginx/modules
sudo cp objs/ngx_http_markdown_filter_module.so /usr/local/nginx/modules/
```

### Step 5: Configure NGINX

Create or edit `/usr/local/nginx/conf/nginx.conf`:

```nginx
# Load the module at the top of nginx.conf (dynamic module only)
load_module modules/ngx_http_markdown_filter_module.so;

http {
    # Enable markdown filter
    markdown_filter on;

    # Safe defaults
    markdown_limits conversion_memory=10m conversion_timeout=5s parser_timeout=5s;
    markdown_error_policy pass;  # Fail-open: return original HTML on conversion error

    server {
        listen 80;

        location / {
            root /usr/share/nginx/html;
            index index.html;
        }
    }
}
```

### Step 6: Test and Start

```bash
# Test configuration syntax
sudo /usr/local/nginx/sbin/nginx -t

# Start NGINX (or reload if already running)
sudo /usr/local/nginx/sbin/nginx
# sudo /usr/local/nginx/sbin/nginx -s reload
```

### Step 7: Verify

```bash
# Verify markdown conversion
curl -sD - -o /dev/null -H "Accept: text/markdown" http://localhost/

# Expected: Content-Type: text/markdown; charset=utf-8
```

---

## 7. Compatibility Matrix

> **Canonical source:** [`tools/release-matrix.json`](../../tools/release-matrix.json) is the canonical, machine-readable source of truth for platform support. The table below is a human-readable snapshot. Always consult the JSON file for automation and CI.

### Support Tiers

- **Supported** (legacy label **Full**) — The project blocks release until CI passes, the artifact exists, and installation succeeds for the target.
- **Best-Effort** — The project may build an artifact, but the row is not release-blocking.
- **Source Only** — No pre-built binary. Build from source using the [Manual Source Build](#6-secondary-manual-source-build) instructions.

### Minimum Supported Version

The minimum supported NGINX version is **1.24.0**. Older versions are out of scope due to differences in the dynamic module ABI.

If your NGINX version is >= 1.24.0 but not listed in the matrix below, use the [Manual Source Build](#6-secondary-manual-source-build) instructions. They compile the module for your version.

<!-- BEGIN AUTO-GENERATED MATRIX -->
| NGINX Version | OS Type | Architecture | Support Tier |
|---------------|---------|--------------|--------------|
| 1.24.0 | glibc | aarch64 | Supported |
| 1.24.0 | glibc | x86_64 | Supported |
| 1.24.0 | musl | aarch64 | Supported |
| 1.24.0 | musl | x86_64 | Supported |
| 1.26.3 | glibc | aarch64 | Supported |
| 1.26.3 | glibc | x86_64 | Supported |
| 1.26.3 | musl | aarch64 | Supported |
| 1.26.3 | musl | x86_64 | Supported |
| 1.26.3 | unlisted | unlisted | Source Only |
| 1.28.3 | glibc | aarch64 | Supported |
| 1.28.3 | glibc | x86_64 | Supported |
| 1.28.3 | musl | aarch64 | Supported |
| 1.28.3 | musl | x86_64 | Supported |
| 1.28.3 | unlisted | unlisted | Source Only |
| 1.30.7 | glibc | aarch64 | Supported |
| 1.30.7 | glibc | x86_64 | Supported |
| 1.30.7 | musl | aarch64 | Supported |
| 1.30.7 | musl | x86_64 | Supported |
| 1.30.8 | glibc | aarch64 | Supported |
| 1.30.8 | glibc | x86_64 | Supported |
| 1.30.8 | musl | aarch64 | Supported |
| 1.30.8 | musl | x86_64 | Supported |
| 1.30.9 | glibc | aarch64 | Supported |
| 1.30.9 | glibc | x86_64 | Supported |
| 1.30.9 | musl | aarch64 | Supported |
| 1.30.9 | musl | x86_64 | Supported |
| 1.31.9 | glibc | aarch64 | Supported |
| 1.31.9 | glibc | x86_64 | Supported |
| 1.31.9 | musl | aarch64 | Supported |
| 1.31.9 | musl | x86_64 | Supported |
| 1.31.10 | glibc | aarch64 | Supported |
| 1.31.10 | glibc | x86_64 | Supported |
| 1.31.10 | musl | aarch64 | Supported |
| 1.31.10 | musl | x86_64 | Supported |
| 1.31.11 | glibc | aarch64 | Supported |
| 1.31.11 | glibc | x86_64 | Supported |
| 1.31.11 | musl | aarch64 | Supported |
| 1.31.11 | musl | x86_64 | Supported |
<!-- END AUTO-GENERATED MATRIX -->

<!-- BEGIN:release-matrix:installation-matrix -->

## Package Targets by Platform

These tables list targets from the release matrix. Check the release assets for published packages.

### deb-package

| NGINX | Channel | OS | libc | Arch | Tier | State |
|-------|---------|-----|------|------|------|-------|
| 1.28.3 | stable | ubuntu-26.04 | glibc | arm64 | supported | pending |
| 1.28.3 | stable | ubuntu-26.04 | glibc | amd64 | supported | pending |
| 1.28.3 | stable | debian12 | glibc | arm64 | supported | verified |
| 1.28.3 | stable | debian12 | glibc | amd64 | supported | verified |
| 1.26.3 | stable | debian12 | glibc | arm64 | supported | verified |
| 1.26.3 | stable | debian12 | glibc | amd64 | supported | verified |
| 1.24.0 | stable | ubuntu-24.04 | glibc | arm64 | supported | pending |
| 1.24.0 | stable | ubuntu-24.04 | glibc | amd64 | supported | pending |
| 1.24.0 | stable | debian12 | glibc | arm64 | supported | verified |
| 1.24.0 | stable | debian12 | glibc | amd64 | supported | verified |

### docker-image

| NGINX | Channel | OS | libc | Arch | Tier | State |
|-------|---------|-----|------|------|------|-------|
| 1.26.3 | stable | debian12 | glibc | arm64 | supported | verified |
| 1.26.3 | stable | debian12 | glibc | amd64 | supported | verified |
| 1.26.3 | stable | alpine3.20 | musl | arm64 | supported | verified |
| 1.26.3 | stable | alpine3.20 | musl | amd64 | supported | verified |

### dynamic-module

| NGINX | Channel | OS | libc | Arch | Tier | State |
|-------|---------|-----|------|------|------|-------|
| 1.31.11 | mainline | linux | glibc | arm64 | supported | verified |
| 1.31.11 | mainline | linux | musl | arm64 | supported | verified |
| 1.31.11 | mainline | linux | glibc | amd64 | supported | verified |
| 1.31.11 | mainline | linux | musl | amd64 | supported | verified |
| 1.31.10 | mainline | linux | glibc | arm64 | supported | verified |
| 1.31.10 | mainline | linux | musl | arm64 | supported | verified |
| 1.31.10 | mainline | linux | glibc | amd64 | supported | verified |
| 1.31.10 | mainline | linux | musl | amd64 | supported | verified |
| 1.31.9 | mainline | linux | glibc | arm64 | supported | verified |
| 1.31.9 | mainline | linux | musl | arm64 | supported | verified |
| 1.31.9 | mainline | linux | glibc | amd64 | supported | verified |
| 1.31.9 | mainline | linux | musl | amd64 | supported | verified |
| 1.30.9 | stable | linux | glibc | arm64 | supported | verified |
| 1.30.9 | stable | linux | musl | arm64 | supported | verified |
| 1.30.9 | stable | linux | glibc | amd64 | supported | verified |
| 1.30.9 | stable | linux | musl | amd64 | supported | verified |
| 1.30.8 | stable | linux | glibc | arm64 | supported | verified |
| 1.30.8 | stable | linux | musl | arm64 | supported | verified |
| 1.30.8 | stable | linux | glibc | amd64 | supported | verified |
| 1.30.8 | stable | linux | musl | amd64 | supported | verified |
| 1.30.7 | stable | linux | glibc | arm64 | supported | verified |
| 1.30.7 | stable | linux | musl | arm64 | supported | verified |
| 1.30.7 | stable | linux | glibc | amd64 | supported | verified |
| 1.30.7 | stable | linux | musl | amd64 | supported | verified |
| 1.28.3 | stable | linux | glibc | arm64 | supported | verified |
| 1.28.3 | stable | linux | musl | arm64 | supported | verified |
| 1.28.3 | stable | linux | glibc | amd64 | supported | verified |
| 1.28.3 | stable | linux | musl | amd64 | supported | verified |
| 1.26.3 | stable | linux | glibc | arm64 | supported | verified |
| 1.26.3 | stable | linux | musl | arm64 | supported | verified |
| 1.26.3 | stable | linux | glibc | amd64 | supported | verified |
| 1.26.3 | stable | linux | musl | amd64 | supported | verified |
| 1.24.0 | stable | linux | glibc | arm64 | supported | verified |
| 1.24.0 | stable | linux | musl | arm64 | supported | verified |
| 1.24.0 | stable | linux | glibc | amd64 | supported | verified |
| 1.24.0 | stable | linux | musl | amd64 | supported | verified |

### homebrew-formula

| NGINX | Channel | OS | libc | Arch | Tier | State |
|-------|---------|-----|------|------|------|-------|
| 1.26.3 | stable | macos | darwin | arm64 | experimental | pending |

### rpm-package

| NGINX | Channel | OS | libc | Arch | Tier | State |
|-------|---------|-----|------|------|------|-------|
| 1.28.3 | stable | almalinux9 | glibc | arm64 | supported | verified |
| 1.28.3 | stable | almalinux9 | glibc | amd64 | supported | verified |
| 1.26.3 | stable | almalinux9 | glibc | arm64 | supported | verified |
| 1.26.3 | stable | almalinux9 | glibc | amd64 | supported | verified |
| 1.24.0 | stable | almalinux9 | glibc | arm64 | supported | verified |
| 1.24.0 | stable | almalinux9 | glibc | amd64 | supported | verified |

### source

| NGINX | Channel | OS | libc | Arch | Tier | State |
|-------|---------|-----|------|------|------|-------|
| 1.28.3 | stable | any | n/a | any | best-effort | pending |
| 1.26.3 | stable | any | n/a | any | best-effort | pending |
<!-- END:release-matrix:installation-matrix -->

---

## 8. Release Artifact Naming

Pre-built binaries follow this naming convention:

```text
ngx_http_markdown_filter_module-<nginx_version>-<os_type>-<arch>.tar.gz
```

### Component Explanations

| Component | Values | Example |
|-----------|--------|---------|
| `nginx_version` | Exact NGINX version (semver) | `1.26.3` |
| `os_type` | `glibc` or `musl` | `glibc` |
| `arch` | `x86_64` or `aarch64` | `x86_64` |

**Example:** `ngx_http_markdown_filter_module-1.26.3-glibc-x86_64.tar.gz`

### Exact Version Match Requirement

NGINX dynamic modules require an **exact version match**. A module built for NGINX 1.26.2 will **not** load on NGINX 1.26.3. The NGINX module ABI ties to the exact patch version. Approximate version matching is not supported.

### Determining the Correct Artifact

Use these commands to identify the correct artifact for your system:

```bash
# NGINX version
nginx -v 2>&1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+'

# Architecture
uname -m

# libc type
ldd --version 2>&1 | head -1
# musl: shows "musl libc"
# glibc: shows "ldd (GNU libc)" or similar
```

For example, if `nginx -v` reports `1.26.3`, `uname -m` reports `x86_64`, and `ldd --version` shows GNU libc, the correct artifact is:

```text
ngx_http_markdown_filter_module-1.26.3-glibc-x86_64.tar.gz
```

---

## 9. Operator Verification

This section describes how to confirm the module is working at each stage, using only standard Linux/Alpine tools.

### Module States and Observable Indicators

| Module State | Observable Indicator | Verification Method |
|-------------|---------------------|---------------------|
| **Installation successful** | `.so` file exists in modules directory, `nginx -t` passes | File check + config test |
| **Module loaded** | NGINX starts without errors, log confirms initialization | Log inspection |
| **Conversion pipeline hit** | `Accept: text/markdown` request returns `Content-Type: text/markdown` | Conversion curl |
| **Policy passed but fail-open** | Conversion attempted but failed; original HTML returned with `Content-Type: text/html` | Error log + HTML passthrough curl |

### Verification Commands

#### 1. Config Test (`nginx -t`)

Confirms the module binary is loadable and the configuration is syntactically valid:

```bash
sudo nginx -t
```

Expected output:

```text
nginx: the configuration file /etc/nginx/nginx.conf syntax is ok
nginx: configuration file /etc/nginx/nginx.conf test is successful
```

#### 2. Conversion Curl

Confirms the full conversion pipeline is working — the module intercepts the response and converts HTML to Markdown:

```bash
curl -sD - -o /dev/null -H "Accept: text/markdown" http://localhost/
```

Expected response headers:

```text
HTTP/1.1 200 OK
Content-Type: text/markdown; charset=utf-8
Vary: Accept
```

#### 3. HTML Passthrough Curl

Confirms that requests without `Accept: text/markdown` pass through unchanged
under the default `markdown_accept strict` policy:

```bash
curl -sD - -o /dev/null -H "Accept: text/html" http://localhost/
```

Expected response headers:

```text
HTTP/1.1 200 OK
Content-Type: text/html
```

#### 4. Log Inspection

Confirms the module initialized in worker processes:

```bash
grep "markdown:" /var/log/nginx/error.log
```

Look for initialization messages such as:

```text
[info] markdown: converter initialized in worker process (pid: ...)
```

#### 5. Metrics Endpoint (When Enabled)

If you configure a metrics endpoint location, confirm that the frozen Prometheus
families are present:

```bash
# Prometheus text exposition format 0.0.4
curl --fail-with-body \
  -H "Accept: text/plain; version=0.0.4" \
  http://localhost/markdown-metrics
```

Look for `nginx_markdown_requests_total`,
`nginx_markdown_conversion_attempts_total`, and
`nginx_markdown_conversion_deliveries_total`. The complete catalog is in
[`prometheus-metrics.md`](prometheus-metrics.md).

### Understanding Fail-Open Behavior

The default configuration uses `markdown_error_policy pass` (fail-open). This means:

- If the module attempts a conversion and the conversion **fails** (for example timeout, converter error), it returns the original HTML response with `Content-Type: text/html`. Replayable failures are pre-commit errors and full-buffer conversion. Post-commit streaming errors cannot replay the upstream body. They terminate the response instead of returning the original HTML.
- This is **distinct** from requests that were never eligible for conversion (for example wrong `Content-Type`, non-200 status, missing `Accept: text/markdown` header). Those are "skipped" requests, not "fail-open."
- To detect fail-open events, inspect the NGINX error log for conversion failure messages.

---

## 10. Troubleshooting

This section contains structured Standard Operating Procedures (SOPs) for common installation, loader, and runtime failures. SOPs 1–6 use the same error categories as the install script's structured output. SOPs 7–9 cover runtime and configuration issues. Source-build-only failures are in [Build Troubleshooting](#build-troubleshooting-source-builds).

### Standard Operating Procedures

#### SOP 1: Module Not Loaded

**Category:** `config`

**Symptom:**
NGINX fails to start or the module has no effect. The error log shows:

```text
unknown directive "markdown_filter"
```

or:

```text
dlopen() "/usr/lib/nginx/modules/ngx_http_markdown_filter_module.so" failed
```

**Root Cause:**
The `load_module` directive is missing from `nginx.conf`, or the path to the `.so` file is incorrect. This can happen when the install script's auto-wiring was incomplete or the module file moved after installation.

**Resolution:**

> If your NGINX uses a custom `--conf-path` or `--modules-path`, replace the default paths below with the values from `nginx -V`.

1. Determine your modules directory from `nginx -V`.
   Verify that the module file exists in that directory.
   ```bash
   # Find the modules path (varies by platform)
   MODULES_PATH=$(nginx -V 2>&1 | sed -n 's/.*--modules-path=\([^ ]*\).*/\1/p')

   # If extraction fails, probe common locations
   if [ -z "$MODULES_PATH" ]; then
       for p in /usr/lib/nginx/modules /etc/nginx/modules /usr/local/nginx/modules; do
           [ -d "$p" ] && MODULES_PATH="$p" && break
       done
   fi
   if [ -z "$MODULES_PATH" ]; then
       echo "ERROR: Could not determine modules directory."
       echo "Run 'nginx -V' and look for --modules-path= in the output,"
       echo "then set it manually, e.g.: MODULES_PATH=/usr/lib/nginx/modules"
   else
       echo "Modules directory: $MODULES_PATH"
       ls -lh "${MODULES_PATH}/ngx_http_markdown_filter_module.so"
   fi
   ```
   If `MODULES_PATH` is empty, resolve the path first (see the error message above) before continuing with the steps below.
2. If the file is missing, repeat the authenticated release-bound sequence in
   [signed installer](#4-secondary-install-script).
3. If the file exists, confirm the `load_module` directive is present at the top of `nginx.conf` (before the `http {}` block):
   ```bash
   # If your NGINX uses a custom --conf-path, replace /etc/nginx/nginx.conf accordingly
   grep -n 'load_module' /etc/nginx/nginx.conf
   ```
4. If missing, add it manually:
   ```nginx
   load_module modules/ngx_http_markdown_filter_module.so;
   ```
5. Test and restart. A reload loads a newly added `load_module` entry, but it
   keeps an already-loaded module binary mapped, so restart whenever you
   replaced the file at a loaded path:
   ```bash
   sudo nginx -t && sudo systemctl restart nginx
   # Without systemd:
   # sudo nginx -s stop
   # while sudo test -e /run/nginx.pid; do sleep 0.2; done
   # sudo nginx
   ```

---

#### SOP 2: NGINX Version / ABI Mismatch

**Category:** `version_mismatch`

**Symptom:**
The install script exits with an error such as:

```text
ERROR: NGINX version 1.25.4 is not in the supported matrix
```

or NGINX refuses to load the module with:

```text
module is not binary compatible
```

**Root Cause:**
NGINX dynamic modules require an exact version match. A module built for NGINX 1.26.2 will not load on NGINX 1.26.3. The pre-built binary does not exist for your exact NGINX version.

Another common variant is a **stale previously-installed module** that `load_module` still loads. In that case `nginx -t` can fail with:

```text
module ".../ngx_http_markdown_filter_module.so" version 1024000 instead of 1028003
```

This means your current NGINX binary ABI changed, but an old module binary is
still enabled in config.

**Resolution:**

1. Check your exact NGINX version:
   ```bash
   nginx -v 2>&1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+'
   ```
2. Compare against the [Compatibility Matrix](#7-compatibility-matrix) or the canonical source:
   ```bash
   curl -sL https://raw.githubusercontent.com/cnkang/nginx-markdown-for-agents/main/tools/release-matrix.json | python3 -m json.tool
   ```
3. If your version is not in the matrix but is >= 1.24.0, build from source. Use the [Manual Source Build](#6-secondary-manual-source-build) instructions.
4. If your version is below 1.24.0, upgrade NGINX to a supported version.
5. If you see `version ... instead of ...`, disable stale module loader snippets before retry:
   ```bash
   sudo find /etc/nginx -type f -name '*.conf' -exec grep -l 'ngx_http_markdown_filter_module.so' {} +
   # For each matched file:
   #   sudo mv <file>.conf <file>.conf.disabled
   # or comment out the load_module line in that file.
   sudo nginx -t
   ```
6. Re-run the installer only after cleanup, using the authenticated
   release-bound sequence in [signed installer](#4-secondary-install-script).
7. For automated cleanup during reinstall, set
   `AUTO_DISABLE_STALE_MODULE=1` on the verified installer invocation from
   [Secondary: Install Script](#4-secondary-install-script).
   This mode renames matched loader snippets to `*.disabled` before exiting with
   `version_mismatch` when no prebuilt binary exists for your exact NGINX version.

---

#### SOP 3: Architecture Not Supported

**Category:** `arch_unsupported`

**Symptom:**
The install script exits with an error such as:

```text
ERROR: Architecture "s390x" is not supported. Supported: x86_64, aarch64
```

**Root Cause:**
Pre-built binaries are only available for `x86_64` and `aarch64` architectures. Other architectures (for example `s390x`, `ppc64le`, `armv7l`) are not in the release matrix.

**Resolution:**

1. Confirm your architecture:
   ```bash
   uname -m
   ```
2. If the output is not `x86_64` or `aarch64`, pre-built binaries are not available.
3. Build from source using the [Manual Source Build](#6-secondary-manual-source-build) instructions. The Rust compiler and NGINX source build support a wide range of architectures.

---

#### SOP 4: libc Incompatibility

**Category:** `config`

**Symptom:**
NGINX fails to load the module with errors such as:

```text
dlopen() ... failed (Error relocating ... symbol not found)
```

or the install script reports a libc detection mismatch.

**Root Cause:**
The user installed a glibc-linked binary on a musl-based system (for example Alpine Linux), or the reverse. The two C standard library implementations are not ABI-compatible.

**Resolution:**

> If your NGINX uses a custom `--conf-path` or `--modules-path`, replace the default paths below with the values from `nginx -V`.

1. Determine your system's libc type:
   ```bash
   ldd --version 2>&1 | head -1
   ```
   - **glibc**: output contains "GNU libc" or "GLIBC"
   - **musl**: output contains "musl libc"
2. On Alpine or other musl-based systems, an alternative check:
   ```bash
   apk info musl 2>/dev/null && echo "musl" || echo "not musl"
   ```
3. Inspect the installed module's dynamic dependencies.
   Use them to verify that the module matches your libc.
   ```bash
   # Use the modules path from nginx -V (see SOP 1 step 1 for multi-path probe)
   MODULES_PATH=$(nginx -V 2>&1 | sed -n 's/.*--modules-path=\([^ ]*\).*/\1/p')
   if [ -z "$MODULES_PATH" ]; then
       for p in /usr/lib/nginx/modules /etc/nginx/modules /usr/local/nginx/modules; do
           [ -d "$p" ] && MODULES_PATH="$p" && break
       done
   fi
   if [ -z "$MODULES_PATH" ]; then
       echo "ERROR: Could not determine modules directory."
       echo "Run 'nginx -V' and look for --modules-path= in the output,"
       echo "then set it manually, e.g.: MODULES_PATH=/usr/lib/nginx/modules"
   else
       ldd "${MODULES_PATH}/ngx_http_markdown_filter_module.so"
   fi
   ```
   If `MODULES_PATH` is empty, resolve the path first (see the error message above) before continuing with the steps below.
   - **glibc**: output references `libc.so.6` and `/lib/x86_64-linux-gnu/` (or similar)
   - **musl**: output references `ld-musl-*.so.1` or shows "statically linked"
4. Re-run the install script — it auto-detects the libc type from `nginx -V`
   metadata. Use the authenticated release-bound sequence in [signed installer](#4-secondary-install-script).
5. If the auto-detection fails, build from source using the [Manual Source Build](#6-secondary-manual-source-build) instructions to make sure that the build uses native libc linkage.

---

#### SOP 5: Network Download Failure

**Category:** `network`

**Symptom:**
The install script fails with errors such as:

```text
ERROR: Failed to download module binary from GitHub
```

or:

```text
curl: (6) Could not resolve host: github.com
```

**Root Cause:**
The system cannot reach GitHub to download the pre-built binary or checksum file. This is typically caused by network restrictions, proxy configuration, DNS resolution failures, or air-gapped environments.

**Resolution:**

1. Test connectivity to GitHub:
   ```bash
   curl -sI https://github.com
   ```
2. If behind a proxy, configure the proxy environment variables:
   ```bash
   export https_proxy=http://your-proxy:port
   export http_proxy=http://your-proxy:port
   ```
3. Test DNS resolution:
   ```bash
   nslookup github.com
   ```
4. If the system is air-gapped, manually download the binary, signed
   manifest, and signature on a connected machine. The release public key
   lives in the git repository (`packaging/nginx-markdown-for-agents-release.asc`).
   The release also publishes a copy, but that copy is not a trust anchor.
   Transfer the repository copy along with the other files, and confirm the
   key's fingerprint through an independently authenticated channel before
   importing it.
   Use manual download only for air-gapped or troubleshooting scenarios. Prefer the [Linux package path](PACKAGE_INSTALLATION.md#linux-quick-start) for normal installations. Use the [install script](#4-secondary-install-script) for automatic loader wiring on a supported nginx.org build.
   ```bash
   set -euo pipefail
   # Set these values for the exact tarball selected for extraction.
   # For Alpine, set OS_TYPE=musl. Keep the verified archive for extraction.
   RELEASE_TAG="<published-release-tag>"
   NGINX_VERSION="<nginx-version>"
   OS_TYPE="<glibc-or-musl>"
   ARCH="<arch>"
   ARCHIVE="ngx_http_markdown_filter_module-${NGINX_VERSION}-${OS_TYPE}-${ARCH}.tar.gz"
   ARCHIVE_PATH="$PWD/${ARCHIVE}"
   # The release also publishes a copy of the key; use the repository copy
   # and authenticate the fingerprint independently.
   TMP_RELEASE_KEY_PATH="$(mktemp)"
   trap 'rm -f "$TMP_RELEASE_KEY_PATH"' EXIT
   wget -O "$TMP_RELEASE_KEY_PATH" \
     "https://raw.githubusercontent.com/cnkang/nginx-markdown-for-agents/${RELEASE_TAG}/packaging/nginx-markdown-for-agents-release.asc"
   BASE_URL="https://github.com/cnkang/nginx-markdown-for-agents/releases/download/${RELEASE_TAG}"
   wget -O "$ARCHIVE_PATH" "${BASE_URL}/${ARCHIVE}"
   wget -O SHA256SUMS "${BASE_URL}/SHA256SUMS"
   wget -O SHA256SUMS.asc "${BASE_URL}/SHA256SUMS.asc"
   # Copy of the canonical value in docs/guides/GPG_KEY_MANAGEMENT.md;
   # independently authenticate any replacement before changing this value.
   TRUSTED_FINGERPRINT=15C792438EAA762B421E60D21E8D41E7D19A8A75
   gpg --import "$TMP_RELEASE_KEY_PATH"
   VALIDSIG="$(gpg --status-fd=1 --verify SHA256SUMS.asc SHA256SUMS 2>/dev/null \
     | awk '$2 == "VALIDSIG" { print toupper($3); exit }')"
   [[ "$VALIDSIG" == "$TRUSTED_FINGERPRINT" ]] || exit 1
   CHECKSUM_LINE="$(awk -v file="$ARCHIVE" \
     '$2 == file { print; count++ } END { exit count == 1 ? 0 : 1 }' SHA256SUMS)"
   printf '%s\n' "${CHECKSUM_LINE}" | sha256sum -c -
   ```
   Run this block in the current shell without a subshell or directory change. It leaves `NGINX_VERSION`, `OS_TYPE`, `ARCH`, `ARCHIVE`, and `ARCHIVE_PATH` in place. The trap removes only `TMP_RELEASE_KEY_PATH` on exit.
5. For an air-gapped host, the shell variables and `ARCHIVE_PATH` from the connected machine do not transfer. Transfer the verified `$ARCHIVE` file, set `ARCHIVE_PATH` on the target to its transferred path, then install manually or use the [Manual Source Build](#6-secondary-manual-source-build) instructions.

---

#### SOP 6: Checksum Verification Failure

**Category:** `checksum`

**Symptom:**
The install script fails with an error such as:

```text
ERROR: SHA-256 checksum verification failed
```

or:

```text
The release does not provide a usable signed `SHA256SUMS` manifest/signature, or the downloaded artifact does not match the signed manifest.
```

**Root Cause:**
The SHA-256 hash of the downloaded binary does not match the expected checksum from the release. Possible causes: a corrupted download, an incomplete transfer, a network intermediary modifying the file, or a tampered artifact.

**Resolution:**

1. Remove the cached download and repeat the authenticated release-bound
   sequence in [signed installer](#4-secondary-install-script).
2. If the failure persists, do not substitute a standalone checksum file or
   bypass the signed manifest. Repeat the authenticated release-bound sequence
   from [signed installer](#4-secondary-install-script), and report the
   release-gate failure if verification of the signed manifest still fails.
3. If the checksum still fails, try downloading from a different network or machine to rule out a network intermediary.
4. If the issue persists, report it on the project's GitHub issue tracker. The release artifact can require re-publication.
5. Do not bypass verification for a published release. If the release lacks an
   independently authenticated fingerprint or digest, withhold installation and
   report the release-gate failure. The install-script emergency switch cannot
   establish provenance.

---

#### SOP 7: Content Negotiation Not Triggering

**Symptom:**
Requests that must return Markdown are returning HTML instead. The response has `Content-Type: text/html` even though the client sends `Accept: text/markdown`.

**Root Cause:**
The module only converts a response when all eligibility requirements are met. If any requirement is not satisfied, it passes the original response through unchanged.

The eligibility requirements are:

1. **HTTP status 200** — the upstream response must have status code `200 OK`. Redirects (3xx), client errors (4xx), and server errors (5xx) are not eligible.
2. **Upstream `Content-Type: text/html`** — the upstream response must have `Content-Type: text/html` (with any charset parameter). Other content types (for example `application/json`, `text/plain`) are not eligible.
3. **Request `Accept` includes `text/markdown`** — the client request must include `text/markdown` in the `Accept` header. Without this, the module does not activate.
4. **Response size within the body-size limit** — the upstream response body
   must not exceed the effective `markdown_limits conversion_memory=<size>`
   limit. `markdown_limits streaming_buffer=<size>` only bounds the streaming
   working and replay budget. It does not change the response-body eligibility
   limit.

**Resolution:**

1. Confirm that the module loads and `markdown_filter on` activates:
   ```bash
   grep -r 'markdown_filter' /etc/nginx/
   ```
   Make sure that `markdown_filter on;` is set in the relevant context.
2. Verify the request includes the correct `Accept` header:
   ```bash
   curl -sD - -o /dev/null -H "Accept: text/markdown" http://localhost/
   ```
3. Check the upstream response status and Content-Type:
   ```bash
   curl -sD - -o /dev/null http://localhost/
   ```
   Confirm the status is `200` and `Content-Type` is `text/html`.
4. Check the response size against the effective response-size limits:
   ```bash
   curl -sI http://localhost/ | grep -i content-length
   ```
5. Inspect the NGINX error log for eligibility skip reasons:
   ```bash
   tail -50 /var/log/nginx/error.log | grep "markdown"
   ```

---

#### SOP 8: Upstream Response Not Eligible

**Symptom:**
The module loads and `markdown_filter on` is set, but specific pages are not converting. Other pages can convert correctly.

**Root Cause:**
The upstream response for those pages does not meet the eligibility criteria. Common reasons:

- **Status code is not 200** — the upstream returns a redirect (301, 302), a client error (403, 404), or a server error (500, 502). Only `200 OK` responses are eligible.
- **Content-Type is not `text/html`** — the upstream returns `application/json`, `text/plain`, `application/xml`, or another non-HTML content type.

**Resolution:**

1. Check the upstream response headers for the affected page:
   ```bash
   curl -sD - -o /dev/null http://localhost/path/to/page
   ```
2. Verify the status code is `200 OK`. If the upstream returns a redirect, the final response after following redirects can have a different status.
3. Verify the `Content-Type` header is `text/html`:
   ```bash
   curl -sI http://localhost/path/to/page | grep -i content-type
   ```
4. If the upstream returns a different content type, the module correctly skips conversion. Conversion only applies to HTML content.
5. If the upstream returns a non-200 status, resolve the upstream issue first. For example, fix the redirect chain or resolve the 404.

---

#### SOP 9: Compression / Decompression Issues

**Symptom:**
The module fails to convert responses that the upstream compressed. The error log can show conversion failures. Alternatively, the response passes through as HTML despite meeting all other eligibility requirements.

**Root Cause:**
The upstream server sends a compressed response (gzip, brotli, or deflate). The module supports automatic gzip, Brotli, and deflate decompression. Conversion failures can happen when the module's built-in decompression is not enabled or not handling the encoding correctly. It can also happen when NGINX's own compression interacts with the module's pipeline.

**Resolution:**

1. Check if the upstream is sending compressed responses:
   ```bash
   curl -sD - -o /dev/null -H "Accept-Encoding: gzip" http://localhost/path/to/page | grep -i content-encoding
   ```
2. As a workaround, disable upstream compression.
   Strip the `Accept-Encoding` header in the NGINX proxy configuration.
   ```nginx
   location / {
       proxy_set_header Accept-Encoding "";
       proxy_pass http://upstream;
   }
   ```
   This forces the upstream to send uncompressed responses, which the module can convert directly.
3. Reload NGINX after the configuration change:
   ```bash
   sudo nginx -t && sudo nginx -s reload
   ```
4. For details on the module's built-in automatic decompression support (gzip, brotli, deflate), see [`docs/features/DECOMPRESSION.md`](../features/DECOMPRESSION.md).

---

## 11. Environment-Specific Notes

### Bare-Metal Linux (glibc)

For an existing glibc Linux NGINX installation, start with the signed package
in the [Linux quick start](PACKAGE_INSTALLATION.md#linux-quick-start). For
Ubuntu archive NGINX, use the
[Ubuntu-native package](PACKAGE_INSTALLATION.md#linux-quick-start). For
nginx.org NGINX on Ubuntu 26.04, use the
[signed DEB](PACKAGE_INSTALLATION.md#download-and-install) with `SOURCE=deb`.
For other nginx.org builds, select the matching signed DEB or RPM there.

Use the [signed installer](#4-secondary-install-script) as a Secondary option
when you want automatic loader wiring on a supported nginx.org build. Its
[verified Usage block](#4-secondary-install-script) downloads, verifies, runs,
and cleans up the installer in one authenticated sequence. Do not rerun an
installer from a deleted working directory. The installer runs with `sudo`
and detects glibc. Do not execute a mutable branch copy. The published v0.9.5
installer rejects the Rust coreutils `basename` path on Ubuntu 26.04. Use
`SOURCE=deb` there.

### Alpine Linux (musl)

The install script auto-detects musl-based systems. The module root path can differ between distributions:

- Debian/Ubuntu: `/usr/lib/nginx/modules`
- Alpine: `/usr/lib/nginx/modules` or `/etc/nginx/modules`

The install script handles this automatically through `nginx -V` metadata. Make sure that you use the `musl` variant of the pre-built binary (the install script selects this for you).

### Docker Containers

When running the install script inside a Docker container, the root check is unnecessary. Set the `SKIP_ROOT_CHECK=1` environment variable:

```bash
SKIP_ROOT_CHECK=1 bash tools/install.sh
```

If you fetch `tools/install.sh` remotely during image build, pin and verify its digest.
The example [`tools/build_release/Dockerfile.install-example`](../../tools/build_release/Dockerfile.install-example)
expects `INSTALL_SHA256` and checks the script before execution. It also drops
to the image's `nginx` user for runtime, listens on unprivileged port `8080`,
and moves the NGINX PID and temporary paths to `/tmp`.

For a fully self-contained Docker build, use the [Docker Source Build](#5-secondary-docker-source-build) method instead.

### macOS

macOS has no pre-built binary path in `tools/install.sh`, so use either:
- [Manual Source Build](#6-secondary-manual-source-build), or
- Homebrew tap installation (see [4.1 Convenience: Homebrew Tap (macOS)](#41-convenience-homebrew-tap-macos)).

For Apple Silicon (M1/M2/M3), make sure that you build the Rust library for the correct target:

```bash
cd components/rust-converter
cargo build --target aarch64-apple-darwin --release
```

### CI Verification

The [`install-verify.yml`](../../.github/workflows/install-verify.yml) CI workflow runs weekly and exercises a representative subset of the platform matrix defined in `tools/release-matrix.json`. The subset contains the lower bound, the latest stable, and the latest upstream version per libc/arch. It does not cover every matrix entry.

---

## Build Troubleshooting (source builds)

This section covers problems that occur during a source build. For installation, loader, and runtime failures, use [Troubleshooting](#10-troubleshooting) and [OPERATIONS.md](OPERATIONS.md).

### Issue: "markdown_converter.h: No such file or directory"

**Cause:** C header file not generated or not copied to the nginx-module directory.

**Solution:**
```bash
cd components/rust-converter
cbindgen --config cbindgen.toml --crate nginx-markdown-converter --output include/markdown_converter.h
cp include/markdown_converter.h ../nginx-module/src/
```

### Issue: "undefined reference to markdown_converter_new"

**Cause:** Rust library not linked correctly or not built.

**Solution:**
```bash
# Rebuild Rust library
cd components/rust-converter
cargo clean
cargo build --release --target "$(rustc -vV | sed -n 's/^host: //p')"

# Verify library exists
find target -path '*/release/libnginx_markdown_converter.a' -maxdepth 4

# Reconfigure and rebuild NGINX
cd /tmp/nginx-1.24.0
make clean
./configure --add-dynamic-module=$MODULE_PATH
make
```

### Issue: Architecture Mismatch (macOS)

**Error:** `ld: warning: ignoring file ... building for macOS-arm64 but attempting to link with file built for macOS-x86_64`

**Cause:** Rust library built for wrong architecture.

**Solution:**
```bash
uname -m  # arm64 or x86_64

# For Apple Silicon (M1/M2/M3)
cd components/rust-converter
cargo build --target aarch64-apple-darwin --release

# For Intel Macs
cd components/rust-converter
cargo build --target x86_64-apple-darwin --release
```

### Issue: "PCRE library not found"

**Cause:** PCRE development headers not installed.

**Solution:**
```bash
# Ubuntu/Debian
sudo apt-get install libpcre3-dev

# CentOS/RHEL
sudo yum install pcre-devel

# macOS
brew install pcre
```

### Issue: Rust Compilation Fails

**Error:** `error: failed to compile nginx-markdown-converter`

**Solution:**
```bash
# Update Rust toolchain
rustup update

# Check Rust version (must be 1.98.1, the pinned toolchain; MSRV 1.98)
rustc --version

# Clean and rebuild
cd components/rust-converter
cargo clean
cargo build --release --verbose --target "$(rustc -vV | sed -n 's/^host: //p')"
```

### Issue: Module Not Loading

**Symptom:** NGINX starts but module does not work.

**Solution:**
```bash
# Check NGINX error log
sudo tail -100 /var/log/nginx/error.log

# Ensure load_module directive is present and path is correct
# In nginx.conf:
load_module modules/ngx_http_markdown_filter_module.so;

# Verify module file exists
ls -lh /usr/lib/nginx/modules/ngx_http_markdown_filter_module.so

# Reload NGINX
sudo nginx -s reload
```

### Issue: Conversion Not Happening

**Symptom:** Requests return HTML instead of Markdown.

**Possible Causes:**

1. Module disabled — make sure that `markdown_filter on;` is set.
2. `Accept` header missing — make sure that the request includes `Accept: text/markdown`.
3. Response not eligible — status code must be 200, `Content-Type` must be `text/html`, response size must be within `markdown_limits conversion_memory=<size>`.
4. Check NGINX error log for details:
   ```bash
   sudo tail -f /var/log/nginx/error.log
   ```

### Issue: Conversion Timeout

**Error Log:** `markdown: conversion timeout exceeded`

**Solution:**
```nginx
# Increase timeout in nginx.conf
markdown_limits conversion_timeout=60s;  # Increase beyond the 30s default

# Or increase max size if large pages are timing out
markdown_limits conversion_memory=20m;  # Unified override; path-specific limits still win
```

### Issue: High Memory Usage

**Symptom:** NGINX worker processes consuming excessive memory.

**Solution:**
```nginx
# Reduce max response size
markdown_limits conversion_memory=5m;

# Disable conversion for large pages
location /large-content {
    markdown_filter off;
}
```

### Issue: "unknown directive markdown_filter"

**Cause:** Module not loaded or not compiled correctly.

**Solution:**
```bash
# For dynamic modules, ensure load_module is present
load_module modules/ngx_http_markdown_filter_module.so;

# For static modules, verify module was compiled
nginx -V 2>&1 | grep markdown

# Rebuild if necessary
```

### Issue: Configuration Test Fails

**Error:** `nginx: configuration file test failed`

**Solution:**
```bash
# Run configuration test with verbose output
sudo nginx -t

# Check error log for specific error
sudo tail -50 /var/log/nginx/error.log

# Common issues:
# - Syntax errors in nginx.conf
# - Invalid directive values
# - Missing semicolons
```

### Issue: Slow Response Times

**Solution:**

1. Optimize resource limits:
   ```nginx
   markdown_limits conversion_memory=5m conversion_timeout=3s parser_timeout=3s;
   ```

2. Disable for specific paths:
   ```nginx
   location /heavy-pages {
       markdown_filter off;
   }
   ```

3. Use fail-open strategy:
   ```nginx
   markdown_error_policy pass;  # Return original HTML on timeout (pre-commit / full-buffer only; post-commit streaming timeouts terminate the response).  Pre-commit pass also fails closed when the replay buffer can no longer reproduce the consumed upstream bytes.
   ```

---

## Getting Help

If you encounter issues not covered in this guide:

1. Check the error log: `/var/log/nginx/error.log`
2. Enable debug logging: `error_log /path/to/log debug;`
3. Review configuration: `nginx -t -c /path/to/nginx.conf`
4. Check the project issue tracker on GitHub
5. Consult the maintained guides under `docs/`

---

## Additional Resources

- [Project README](../../README.md)
- [Documentation Index](../README.md)
- [Configuration Guide](CONFIGURATION.md)
- [Installation Diagnostics (doctor)](doctor.md)
- [Build Instructions (Development)](BUILD_INSTRUCTIONS.md)
- [System Architecture](../architecture/SYSTEM_ARCHITECTURE.md)
- [NGINX Documentation](https://nginx.org/en/docs/)
- [Rust Documentation](https://doc.rust-lang.org/)


## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0.0-rc.3 | 2026-12-19 | Hermes | Aligned the Bare-Metal Linux section with the package-first Linux path. |
| 1.0.0-rc.3 | 2026-12-18 | Hermes | Made Linux package installation the primary path and renumbered the install tiers. |
| 1.0.0-rc.1 | 2026-11-25 | Hermes | Recorded the candidate identity; v0.9.4 remains the published release. |
| 0.9.4 | 2026-11-22 | Codex | Recorded the published v0.9.4 release and refreshed install examples. |
| 0.9.3 | 2026-11-02 | Hermes | Recorded the v0.9.3 release and Ubuntu-native install path. |
| 0.9.2 | 2026-10-08 | Hermes | Unified the release date to 2026-10-08 and refreshed the support matrix for Ubuntu 26.04 |
| 0.9.2 | 2026-10-03 | Codex | Align documentation with current implementation and release publication state |
| 0.9.2 | 2026-09-30 | Kang | Release finalization: publication note flipped to the published v0.9.2 release |
| 0.9.2 | 2026-09-21 | Hermes | Language review: confirmed passive-voice and semicolon findings rewritten in the active voice |
| 0.9.2 | 2026-09-19 | Kang | Release finalization: publication note and RELEASE_TAG guidance prepared for the v0.9.2 candidate |
| 0.9.2 | 2026-09-17 | Hermes | Reinstall example blocks define RELEASE_TAG and INSTALLER inline so each block runs on its own |
| 0.9.2 | 2026-08-24 | Kang | DEB/RPM download commands now save responses to their intended artifact file names with curl -o options; AUTO_DISABLE_STALE_MODULE is passed through sudo env alongside VERSION |
| 0.9.1 | 2026-07-28 | Codex | Clarified that Linux package commands require published tag assets and checksums; release-candidate matrix entries are not downloadable packages. |
| 0.9.1 | 2026-07-17 | Codex | Verified installation guides, curl command patterns, and dynamic package naming for the upcoming v0.9.1 release. |
| 0.8.3 | 2026-06-26 | Kang | 0.8.x release-line closeout: updated DEB/RPM and SOP manual-download examples to VERSION=0.8.3; refreshed release-line version references to current patch |
| 0.8.2 | 2026-06-21 | Kang | 0.8.x patch-line closeout: updated DEB/RPM install examples to VERSION=0.8.2 with replace-with-target-version note; refreshed SOP manual-download examples to reference v0.8.2 |
| 0.6.3 | 2026-05-14 | Kang | Version bump to 0.6.3 and refresh release matrix for release |
| 0.6.2 | 2026-05-08 | Kang | Unified version narrative to 0.6.2 current release line |
| 0.5.0 | 2026-04-21 | docs-standardization | Standardized formatting, added mermaid diagrams where applicable, verified directive accuracy against code, added update tracking section |
