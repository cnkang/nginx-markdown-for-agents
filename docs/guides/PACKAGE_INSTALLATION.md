# Package Installation Guide

This guide covers installing DEB and RPM artifacts produced by the release
workflows. These are community-maintained dynamic-module packages, not
official NGINX repository packages.

This is the canonical operator procedure for package installation. For the
release-engineering contract behind the artifacts, see
[PACKAGE_DISTRIBUTION.md](PACKAGE_DISTRIBUTION.md). For source builds and
other installation methods, see [INSTALLATION.md](INSTALLATION.md).

[Start on Linux](#linux-quick-start) with an existing NGINX installation.

## Repository Publishing Status

GitHub Releases are the current distribution channel for DEB and RPM package
artifacts, but asset availability is tag-specific.
The project plans public APT/YUM repositories but has not launched them yet.
They are not part of the current GA channel.

Bare package-manager installation commands only work after an operator
publishes and configures a real APT or YUM repository. Until then, download the
matching package artifact, `SHA256SUMS`, and `SHA256SUMS.asc` from the same
GitHub Release. `SHA256SUMS` detects transfer corruption. It is not an
authenticated trust anchor.

> **Availability check:** A compatibility-matrix entry does not make a DEB or
> RPM package downloadable. Before using the
> commands below, confirm that the selected GitHub Release contains the exact
> package, `SHA256SUMS`, and `SHA256SUMS.asc`. The release signing-key
> fingerprint appears in [GPG_KEY_MANAGEMENT.md](./GPG_KEY_MANAGEMENT.md).
> Import the key through an independently authenticated channel and verify
> against that authoritative fingerprint. Do not treat a same-release key
> file, key ID, or checksum as project authenticity on its own. If you cannot
> authenticate the key through an independent channel, use the
> [Manual Source Build](./INSTALLATION.md#6-secondary-manual-source-build).

## Select the Matching Artifact

Package filenames include the module version, target NGINX version, and CPU
architecture. The target NGINX version must match the installed NGINX ABI.

Use the stable release for production. For 1.0 staging, select the
published prerelease in [INSTALLATION.md](INSTALLATION.md#2-shortest-success-path).
Use the tag without its leading `v` in package filenames. Debian encodes
prerelease versions so they sort below the final release. Read the installed
version with `dpkg-query -W -f='${Version}' nginx-module-markdown-for-agents`.

### Platform Availability

| Platform | Format | Source |
|----------|--------|--------|
| glibc-based Linux with an nginx.org package (Debian, RHEL, AlmaLinux, Amazon Linux) | DEB/RPM | `release-packages.yml` (GitHub Releases) |
| Ubuntu 24.04 LTS and Ubuntu 26.04 LTS with the Ubuntu package | Native DEB | `release-packages.yml` `ubuntu-native` job (GitHub Releases) |
| musl-based Linux (Alpine, etc.) | Dynamic-module tarball | `release-packages.yml` `musl-build` job (GitHub Releases) — pair it with an ABI-compatible NGINX binary per the compatibility matrix; `release-binaries.yml` remains as the manual rebuild tool only |

The release pipeline builds DEB and RPM packages on glibc-based build images.
Those packages target glibc-based distributions only. For musl-based
environments (Alpine Linux, and so on), use the pre-built dynamic-module
tarball or build from source. The tarball comes from the musl-build job of the
release-packages workflow. It is a loadable module artifact, not a static
server binary. Pair it with an ABI-compatible NGINX executable. See the
compatibility matrix in PACKAGE_COMPATIBILITY.md.

DEB format for nginx.org builds:

```text
nginx-module-markdown-for-agents_<VERSION>_nginx-<NGINX_VERSION>_<ARCH>.deb
```

DEB format for Ubuntu-native builds:

```text
nginx-module-markdown-for-agents-ubuntu_<VERSION>_ubuntu-<SUITE>_nginx-<PACKAGE_REVISION>_<ARCH>.deb
```

Read [UBUNTU-LTS-NGINX-COMPATIBILITY.md](UBUNTU-LTS-NGINX-COMPATIBILITY.md)
before you install the Ubuntu-native package. It is not the nginx.org
package.

RPM format:

```text
nginx-module-markdown-for-agents-<VERSION>-nginx<NGINX_VERSION>-1.<ARCH>.rpm
```

Architecture mapping:

| Platform | DEB Arch | RPM Arch |
|----------|----------|----------|
| x86_64 | amd64 | x86_64 |
| arm64 | arm64 | aarch64 |

## Linux quick start

Use this procedure for a first installation on a running NGINX server.
For an existing module, see [Upgrade](#upgrade). Run `nginx -v` and check
the package source before you choose a command. You need Bash, curl, GnuPG,
awk, sha256sum and sudo. Run the commands in the same Bash session.

### DEB Artifacts (Ubuntu, Debian)

Check `apt-cache policy nginx` and `dpkg-query -W nginx`. Choose **one**
package source. The same NGINX version can have different module ABIs.

- For NGINX from nginx.org on Debian or Ubuntu, run `SOURCE=deb`.
- For Ubuntu archive NGINX on 24.04 or 26.04, run `SOURCE=ubuntu`.
  If `nginx -v` ends in `(Ubuntu)`, skip the generic installer.
  The [Ubuntu-native DEB](UBUNTU-LTS-NGINX-COMPATIBILITY.md#3-install-the-ubuntu-native-package)
  matches the Ubuntu suite, full installed revision and architecture.
- For Debian archive NGINX or a custom build, use the
  [source build](INSTALLATION.md#6-secondary-manual-source-build).

Continue with [Download and install](#download-and-install).

### RPM Artifacts (AlmaLinux, Amazon Linux, RHEL)

Check `rpm -qi nginx`. For NGINX from nginx.org, run `SOURCE=rpm`.
Then use the same verification procedure below.

### Download and install

Confirm the signing **subkey** fingerprint for your release through an
independently authenticated channel before running this block. See
[GPG key management](GPG_KEY_MANAGEMENT.md). The script fetches the public
key from the tagged repository. The key download alone cannot establish trust.
You can set `RELEASE_KEY_PATH` to an authenticated local file instead.

APT hooks can restart NGINX during installation. If a Markdown loader already
exists, [review the Ubuntu migration steps](UBUNTU-LTS-NGINX-COMPATIBILITY.md#3-install-the-ubuntu-native-package) first.

Set `SOURCE` above first. The block detects the NGINX version and architecture.
Edit `VERSION=0.9.5` in the block to select the module release without its leading `v`.
For example, nginx.org 1.28.3 on amd64 uses
`nginx-module-markdown-for-agents_0.9.5_nginx-1.28.3_amd64.deb`.
If the release lacks an exact match, stop and check its asset list.

```bash
(
set -euo pipefail
VERSION=0.9.5
TRUSTED_FINGERPRINT="${TRUSTED_FINGERPRINT-15C792438EAA762B421E60D21E8D41E7D19A8A75}"
[[ "$TRUSTED_FINGERPRINT" =~ ^[A-Fa-f0-9]{40}$ ]] || exit 1
as_root() {
    if (( EUID == 0 )); then "$@"; else sudo "$@"; fi
}
NGINX_BUILD="$(nginx -v 2>&1)"
if [[ "$NGINX_BUILD" == *" (Ubuntu)" && "${SOURCE:-}" != ubuntu ]]; then
    echo 'Ubuntu archive NGINX detected. Run SOURCE=ubuntu and repeat this block.' >&2
    exit 1
fi
NGINX_VERSION="$(printf '%s\n' "$NGINX_BUILD" | awk -F'[/[:space:]]+' '/^nginx version: nginx\// {print $4}')"
[[ "$NGINX_VERSION" =~ ^[0-9]+[.][0-9]+[.][0-9]+$ ]] || exit 1
case "${SOURCE:-}" in
  deb)
    ARCH="$(dpkg --print-architecture)"
    PKG="nginx-module-markdown-for-agents_${VERSION}_nginx-${NGINX_VERSION}_${ARCH}.deb" ;;
  ubuntu)
    ARCH="$(dpkg --print-architecture)"
    SUITE="$(. /etc/os-release && [[ "${ID:-}" == ubuntu ]] && printf '%s' "$VERSION_ID")"
    REV="$(dpkg-query -W -f='${Version}' nginx)"
    [[ "$NGINX_BUILD" == *"nginx version: nginx/${REV%%-*} (Ubuntu)" ]] || {
        echo "Expected Ubuntu archive NGINX matching $REV" >&2
        exit 1
    }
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
    PKG="nginx-module-markdown-for-agents-ubuntu_${VERSION}_ubuntu-${SUITE}_nginx-${REV}_${ARCH}.deb" ;;
  rpm)
    ARCH="$(uname -m)"
    PKG="nginx-module-markdown-for-agents-${VERSION}-nginx${NGINX_VERSION}-1.${ARCH}.rpm" ;;
  *) echo 'Set SOURCE=deb, SOURCE=ubuntu or SOURCE=rpm first.' >&2; exit 1 ;;
esac

BASE_URL="https://github.com/cnkang/nginx-markdown-for-agents/releases/download/v${VERSION}"
WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT
GNUPGDIR="$WORKDIR/gnupg"
mkdir -m 700 "$GNUPGDIR"
if [[ -z "${RELEASE_KEY_PATH:-}" ]]; then
    RELEASE_KEY_PATH="$WORKDIR/release.asc"
    curl -fsSL -o "$RELEASE_KEY_PATH" \
      "https://raw.githubusercontent.com/cnkang/nginx-markdown-for-agents/v${VERSION}/packaging/nginx-markdown-for-agents-release.asc"
fi
gpg --batch --homedir "$GNUPGDIR" --import "$RELEASE_KEY_PATH"
cd "$WORKDIR"
curl -fsSLO "$BASE_URL/SHA256SUMS" -O "$BASE_URL/SHA256SUMS.asc"
VALIDSIG="$(gpg --batch --homedir "$GNUPGDIR" --status-fd=1 \
    --verify SHA256SUMS.asc SHA256SUMS | awk '$2 == "VALIDSIG" { print toupper($3) }')"
[[ "$VALIDSIG" == "$(printf '%s' "$TRUSTED_FINGERPRINT" | tr '[:lower:]' '[:upper:]')" ]] || { echo "Unexpected signer" >&2; exit 1; }
CHECKSUM_LINE="$(awk -v file="$PKG" '$2 == file { print; count++ }
    END { exit count == 1 ? 0 : 1 }' SHA256SUMS)" || {
    echo "Expected exactly one signed checksum for $PKG" >&2
    exit 1
}
curl -fsSLO "$BASE_URL/$PKG"
printf '%s\n' "$CHECKSUM_LINE" | sha256sum -c -
case "$SOURCE" in
  ubuntu) as_root apt install "./$PKG" && as_root nginx -t ;;
  deb) as_root apt install "./$PKG" ;;
  rpm) as_root rpm -Uvh "./$PKG" ;;
esac
)
```

### Serve your first Markdown page

**Ubuntu archive NGINX** — [Verify the active loader](UBUNTU-LTS-NGINX-COMPATIBILITY.md#3-install-the-ubuntu-native-package)
before enabling the filter. Keep a working operator loader even if
`50-mod-markdown.conf` is absent. Skip the following `load_module` example.
Continue with `markdown_filter on;`.

For nginx.org packages, add **one** line at the top of
`/etc/nginx/nginx.conf`, before `events`. Skip this step if the module
already loads.

```nginx
# DEB from nginx.org
load_module /usr/lib/nginx/modules/ngx_http_markdown_filter_module.so;
# For RPM, use this line instead of the DEB line.
# load_module /usr/lib64/nginx/modules/ngx_http_markdown_filter_module.so;
```

Add this directive inside an existing `location` that serves HTML.
Keep its `root` or `proxy_pass` directive.

```nginx
markdown_filter on;
```

## Verify Installation

For a first install, validate the configuration and reload the running server.
Replace the URL with a public HTML page in that location.

```bash
sudo nginx -t && sudo nginx -s reload
URL=http://localhost/
curl -fsSi -H 'Accept: text/markdown' "$URL"
curl -fsSi -H 'Accept: text/html' "$URL"
```

Expect `Content-Type: text/markdown`, `Vary: Accept` and a Markdown body
for the first request. The second should return `Content-Type: text/html`.
If either check fails, review the loader paths below and [troubleshooting](#troubleshooting).

## Enable Module

`load_module` is a **main-context** directive: it belongs at the top level of
`nginx.conf`, before the `events` and `http` blocks. It is invalid inside
`http`, `server`, or `location`, and `conf.d/` is the wrong place for it.

A relative module path in `load_module` resolves against the NGINX **prefix**
(not against `--modules-path`). Whether the relative form works depends on
which nginx package you installed. Inspect both values on your host:

```bash
nginx -V 2>&1 | tr ' ' '\n' | grep -E 'modules-path|prefix='
```

Each package family installs the `.so` where that family expects it, and the
directive form below is the one that resolves there:

| Family | Module directory | Loader snippet | How it becomes active |
| --- | --- | --- | --- |
| DEB — distribution package (Debian/Ubuntu) | `/usr/lib/nginx/modules` | `/usr/share/nginx/modules-available/mod-markdown.conf` | Symlink it into `/etc/nginx/modules-enabled/`, which `nginx.conf` includes at the top level |
| DEB — nginx.org package | `/usr/lib/nginx/modules` | `/usr/share/nginx/modules-available/mod-markdown.conf` | No `modules-enabled` directory and no module include: add the directive (absolute path) to the top level of `/etc/nginx/nginx.conf` |
| RPM — nginx.org package (RHEL/Fedora/Alma/Rocky) | `/usr/lib64/nginx/modules` | `/usr/share/nginx/modules/mod-markdown.conf` | No automatic include: add the directive to the top level of `/etc/nginx/nginx.conf`, or `include /usr/share/nginx/modules/*.conf;` there |
| Alpine — distribution package | `/usr/lib/nginx/modules` | `/etc/nginx/modules/*.conf` | `nginx.conf` includes that directory at the top level. Drop the directive in as a file |
| Alpine — nginx.org package/image | `/usr/lib/nginx/modules` | — | No module include: add the directive to the top level of `/etc/nginx/nginx.conf` |
| Arch/Omarchy — distribution package | `/usr/lib/nginx/modules` | `/etc/nginx/modules.d/*.conf` | `nginx.conf` includes that directory at the top level. Drop the directive in as a file |
| Source build / custom prefix | `<prefix>/modules` (or the configured `--modules-path`) | — | Add the directive to the top level of your `nginx.conf` |

The project's packages install the module only in the compiled modules
directory. The shipped snippets therefore use a path that resolves on their
package family. The DEB snippet uses the absolute path
`/usr/lib/nginx/modules/...`. Distribution module packages also copy the `.so`
into the prefix directory, so their own snippets can use a relative path. The
RPM snippet uses a relative path. The nginx.org package ships
`/etc/nginx/modules` as a symlink to `/usr/lib64/nginx/modules`.

Use only one loader mechanism. If you followed the
[quick start](#serve-your-first-markdown-page), skip these alternatives.

For a distribution DEB with a top-level `modules-enabled` include, first
check whether the package already enabled the snippet. If the link is absent
and no manual directive loads the module, create the link.

```bash
sudo ln -s /usr/share/nginx/modules-available/mod-markdown.conf \
    /etc/nginx/modules-enabled/50-mod-markdown.conf
```

For an nginx.org RPM, you can use the shipped snippet instead of a direct
`load_module` line. Enable the snippet and add
`include /usr/share/nginx/modules/mod-markdown.conf;` before `events` if
no existing include loads it.

```bash
sudo sed -i 's|^#load_module |load_module |' \
    /usr/share/nginx/modules/mod-markdown.conf
```

This project checked real packages instead of assuming the directory layout
and include behavior above. Debian 12 (nginx 1.22.1) has `include
/etc/nginx/modules-enabled/*.conf;` at line 5. Its `libnginx-mod-http-geoip2`
package installs the `.so` into both `/usr/lib/nginx/modules` and
`/usr/share/nginx/modules`. Ubuntu 24.04 with the nginx.org repository (nginx
1.30.4) has no `modules-enabled` and no module include. Its
`/etc/nginx/modules` is a symlink to `/usr/lib/nginx/modules`. Rocky Linux 9
with the nginx.org repository (nginx 1.30.4) has no module include. Its
`/etc/nginx/modules` symlinks to `/usr/lib64/nginx/modules`. Alpine 3.21
(nginx 1.26.3) has `include
/etc/nginx/modules/*.conf;` at line 15. The nginx.org Alpine image (nginx
1.30.4) has no module include. Arch has `include modules.d/*.conf;` at line
13.
Re-check your own host with the command above: distributions change this between
releases.

Then configure the filter in `http`, `server`, or `location` context:

```nginx
location / {
    markdown_filter on;
}
```

For a first installation, validate the configuration with `markdown_filter on;` before reloading.
NGINX rejects that directive if the module did not load.
For an [upgrade](#upgrade), restart instead.

```bash
sudo nginx -t && sudo nginx -s reload
```

Loading the module does not change any response on its own: conversion stays
opt-in per location through `markdown_filter on;`.

## Upgrade

In the [download block](#download-and-install), replace `VERSION=0.9.5`
with the target module version, without the leading `v`. Confirm the signing
subkey fingerprint for that release. Run the block to verify the signed
manifest and package checksum before installation. Restart NGINX after
installation. A reload keeps the previously loaded module.

## Rollback

For Ubuntu archive NGINX, follow the [Ubuntu rollback procedure](UBUNTU-LTS-NGINX-COMPATIBILITY.md#7-roll-back).
Prepare a single package loader before APT can restart NGINX.
For other packages, use the following steps.

In the [download block](#download-and-install), replace `VERSION=0.9.5`
with the previous module version, without the leading `v`. Confirm that
release's signing subkey fingerprint and check for a matching NGINX build.
For an RPM downgrade, change `rpm -Uvh` to `rpm -Uvh --oldpackage` in the block.
Run the block to verify and install the previous package. Restart NGINX
to load it.

## Troubleshooting

| Symptom | Cause | Solution |
|---------|-------|----------|
| `module is not binary compatible` | Package built for a different NGINX version | Install the artifact whose filename matches your NGINX version |
| `cannot open shared object file` | `load_module` path does not match package family | Use `/usr/lib/nginx/modules/...` for DEB and `/usr/lib64/nginx/modules/...` for RPM |
| Checksum verification fails | Package and `SHA256SUMS` came from different releases or the download is corrupt | Re-download both files from the same GitHub Release |
| Bare APT/YUM install fails | Public package repositories are not published yet | Use the GitHub Release artifact workflow above |


## Automated Diagnostics

Use [`nginx-markdown-doctor`](./doctor.md) for automated installation
verification after installing a package:

```bash
bash tools/doctor/nginx-markdown-doctor.sh
```
