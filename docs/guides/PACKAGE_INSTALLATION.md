# Package Installation Guide

> On v0.9.5 and v1.0.0-rc.3, streamed Brotli responses can return incomplete
> Markdown with HTTP 200. Follow the [mitigation](../releases/1.0.0-rc.4-release-notes.md#mitigation-for-v095-and-v100-rc3)
> before enabling traffic or rolling back.

This guide covers installing DEB, Ubuntu-native DEB, and RPM artifacts
produced by the release workflows. These are community-maintained
dynamic-module packages, not official NGINX repository packages.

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

Use this procedure to install a signed package on a running Linux NGINX
server. For an upgrade, see [Upgrade](#upgrade). Run the commands in one Bash
session. The first path needs Bash, curl, GnuPG, awk, sha256sum, and sudo.

### 1. Choose the package path

Run `nginx -v`, then confirm the installed package source. The same NGINX
version can come from nginx.org, a distribution archive, or a local source
build, and those builds have different ABIs. `apt-cache policy nginx` is a
starting point only. Read the source lines under the installed version marked
`***`, not the `Candidate:` line. If the installed version has no repository
line and shows only `/var/lib/dpkg/status`, treat its origin as unconfirmed.
Confirm the origin from your repository configuration, package manager
history, or installer records. If you cannot confirm it, use the
[source build](INSTALLATION.md#6-secondary-manual-source-build) for the exact
installed NGINX instead of selecting a prebuilt package.

| What you see | Package source | Path |
| --- | --- | --- |
| `nginx -v` ends in `(Ubuntu)` | Ubuntu archive NGINX on 24.04 or 26.04 | Set `SOURCE=ubuntu` and install the Ubuntu-native DEB. Skip the generic installer. |
| The installed version comes from a confirmed Debian archive mirror | Debian archive NGINX | Use the [source build](INSTALLATION.md#6-secondary-manual-source-build). The `SOURCE=deb` block expects an nginx.org package. |
| The installed version comes from a confirmed nginx.org repository | nginx.org DEB on Debian or Ubuntu | Set `SOURCE=deb` and install the signed DEB. |
| `rpm -qi nginx` shows nginx.org | nginx.org RPM on RHEL, AlmaLinux, or Amazon Linux | Set `SOURCE=rpm` and install the signed RPM. |
| `nginx -V` shows a musl build, or you run Alpine | musl-based system | Use the release dynamic-module tarball for the exact NGINX version. Verify it with the [manual tarball checks](INSTALLATION.md#sop-5-network-download-failure), then follow [Enable Module](#enable-module) for the Alpine loader rows. If no tarball matches, [build from source](INSTALLATION.md#6-secondary-manual-source-build). |
| `nginx -V` shows a custom prefix or a self-compiled build | Self-compiled NGINX | Use the [source build](INSTALLATION.md#6-secondary-manual-source-build). |
| `nginx` comes from the macOS Homebrew tap | macOS | See the [Homebrew tap](INSTALLATION.md#41-convenience-homebrew-tap-macos) or the source build. |

The Ubuntu-native package depends on the Ubuntu NGINX ABI. Read
[UBUNTU-LTS-NGINX-COMPATIBILITY.md](UBUNTU-LTS-NGINX-COMPATIBILITY.md)
before installation. It is not the nginx.org package.

### 2. Confirm the signing fingerprint

The download block verifies release packages against the signing-subkey
fingerprint `15C792438EAA762B421E60D21E8D41E7D19A8A75`. Confirm this value
through an independently authenticated channel before you trust a package.

The repository contains the public key at
`packaging/nginx-markdown-for-agents-release.asc`. Get that file from a
checkout or another channel you trust. The project does not publish a separate
live keyserver or APT/YUM repository URL today. Inspect the key and compare
the signing-subkey fingerprint with the published value:

```bash
gpg --show-keys --with-fingerprint --with-subkey-fingerprint packaging/nginx-markdown-for-agents-release.asc
```

The output lists the primary key fingerprint
`7A3743687FEEE0313128355038724643EA12C02A` and the signing-subkey fingerprint
`15C792438EAA762B421E60D21E8D41E7D19A8A75`. The download block checks that
`SHA256SUMS.asc` names the signing-subkey fingerprint. A key downloaded from
the same release is not an independent trust anchor. If you cannot obtain the
key through an authenticated channel, do not treat it as proof of identity.

Set `RELEASE_KEY_PATH` to an authenticated local public-key file when one is
available. The block uses the tagged repository key when you omit it.

### Download and install

Set `SOURCE` in the same shell session before you run the Appendix A block:

```bash
# nginx.org DEB on Debian or Ubuntu
SOURCE=deb
# Ubuntu-native DEB
# SOURCE=ubuntu
# nginx.org RPM
# SOURCE=rpm
```

The Appendix A block sets `VERSION=0.9.5` without the leading `v`. Change that
line inside the block to install another release.

- **DEB from nginx.org** — `SOURCE=deb`. This covers Debian and Ubuntu hosts
  whose NGINX comes from nginx.org.
- **Ubuntu-native DEB** — `SOURCE=ubuntu`. Use this when `nginx -v` ends in
  `(Ubuntu)`. APT hooks can restart NGINX. If a Markdown loader already
  exists, review the [Ubuntu migration steps](UBUNTU-LTS-NGINX-COMPATIBILITY.md#3-install-the-ubuntu-native-package)
  first.
- **RPM from nginx.org** — `SOURCE=rpm`. This covers RHEL, AlmaLinux, Amazon
  Linux, and compatible systems whose NGINX comes from nginx.org.
- **Alpine or another musl host** — skip the Appendix A package block and
  continue with the steps below. Select the exact
  `ngx_http_markdown_filter_module-<nginx_version>-musl-<arch>.tar.gz` for
  the installed NGINX version and architecture. Verify that same file against
  the signed `SHA256SUMS` manifest and checksum with the
  [manual tarball checks](INSTALLATION.md#sop-5-network-download-failure).
  Package-only checks do not verify the tarball. Set `NGINX_VERSION` and
  `ARCH` to the installed values and `OS_TYPE=musl` in that block. It checks
  `SHA256SUMS.asc` against the trusted signing-subkey fingerprint and verifies
  the exact archive checksum before extraction. Run that SOP 5 block in the
  current shell without a subshell or directory change. It leaves
  `NGINX_VERSION`, `ARCH`, `ARCHIVE`, and `ARCHIVE_PATH` in place. Its trap
  removes only `TMP_RELEASE_KEY_PATH`. Reuse `ARCHIVE_PATH` to name the
  verified archive, then extract it into `/usr/lib/nginx/modules`, for example.
  On an air-gapped target, the connected machine's shell variables and
  `ARCHIVE_PATH` do not transfer. Set `ARCHIVE_PATH` on the target to the
  transferred verified archive before extraction:

  ```bash
  # On an air-gapped target, set ARCHIVE_PATH to the transferred archive first.
  # Otherwise, ARCHIVE_PATH from the SOP 5 block names the verified archive.
  sudo mkdir -p /usr/lib/nginx/modules
  sudo tar -xzf "$ARCHIVE_PATH" -C /usr/lib/nginx/modules
  ```

  Then follow the Alpine loader rows in [Enable Module](#enable-module).
  Appendix A does not install the tarball.

For the DEB, Ubuntu-native DEB, and RPM paths, run the verified download,
signature, checksum, and install block in
[Appendix A](#appendix-a-verified-package-installation-block).

The block detects the NGINX version and architecture, downloads `SHA256SUMS`
and `SHA256SUMS.asc`, verifies the detached signature against the pinned
fingerprint, requires exactly one checksum entry for the selected package, and
stops before installation when any check fails.

### Serve your first Markdown page

**Ubuntu archive NGINX** — the Ubuntu-native DEB creates a loader before APT
hooks run. [Verify the active loader](UBUNTU-LTS-NGINX-COMPATIBILITY.md#3-install-the-ubuntu-native-package)
before enabling the filter. Keep one working operator loader even if
`50-mod-markdown.conf` is absent. Skip the following `load_module` example.

For nginx.org packages, add one `load_module` line at the top of
`/etc/nginx/nginx.conf`, before `events`. Skip this step if the module
already loads.

```nginx
# DEB from nginx.org
load_module /usr/lib/nginx/modules/ngx_http_markdown_filter_module.so;
# For RPM, use this line instead of the DEB line.
# load_module /usr/lib64/nginx/modules/ngx_http_markdown_filter_module.so;
```

Add `markdown_filter on;` inside an existing HTML `location`. Keep its `root`
or `proxy_pass` directive. The later loader reference covers other package
layouts and one-loader rules.

For a first install, validate the configuration before reloading:

```bash
sudo nginx -t && sudo nginx -s reload
```

## Verify Installation

Complete the first-install reload or [upgrade restart](#upgrade) before
testing. Choose a public HTML page eligible for conversion. The following
example assumes `markdown_filter on;` and `markdown_accept strict;`.

```bash
URL=http://localhost/
curl -fsSi -H 'Accept: text/markdown' "$URL"
curl -fsSi -H 'Accept: text/html' "$URL"
```

Expect `Content-Type: text/markdown` and a Markdown body for the first request.
The second request returns `Content-Type: text/html`. For both responses,
`Vary` must include `Accept` or be `*`. A `Vary` value such as `Vary: Accept`
or `Vary: Accept-Encoding, Accept` passes this check. `Vary: *` also prevents
shared-cache reuse and passes this check. If either check fails, review the
loader paths below and [troubleshooting](#troubleshooting).

For bot targeting, repeat both requests with a matching User-Agent and
a nonmatching User-Agent from your map. Use the table at the origin and
through each cache. It assumes the upstream returns eligible HTML for
both Accept values. With `markdown_filter on;`, use the matched rows.

| `markdown_accept` | User-Agent selector | `Accept: text/markdown` | `Accept: text/html` |
| --- | --- | --- | --- |
| `strict` | Matched | Markdown | HTML |
| `strict` | Unmatched | HTML | HTML |
| `force` | Matched | Markdown | Markdown |
| `force` | Unmatched | HTML | HTML |

Unmatched requests skip the module and do not require `Vary: Accept`.
For bot targeting, verify that the cache forwards and keys on the selector
as well as `Accept`. Follow the [edge verification procedure](DEPLOYMENT_EXAMPLES.md#edge-verification)
to test both request orders after a purge. Apply the expected formats above
for your policy.

## Go Live and Tune

Start with one public HTML page. Confirm the expected responses at
the origin, then add any CDN or cache in front of NGINX.

1. Set `markdown_streaming` first. `auto` uses bounded streaming for eligible
   responses and full-buffer conversion otherwise. `off` uses full-buffer
   conversion for every response. Read [PERFORMANCE_TUNING.md](PERFORMANCE_TUNING.md).
2. Set `markdown_cache_validation`. Use `full` only when you need a
   Markdown-derived ETag. It requires full-buffer conversion. `ims_only` is
   the default. Read [CACHE_AWARE_RESPONSES.md](../features/CACHE_AWARE_RESPONSES.md).
3. Tune `markdown_limits` after the engine and cache policy. Change one bound
   at a time and check the Prometheus metrics listed in
   [PERFORMANCE_TUNING.md](PERFORMANCE_TUNING.md).
4. Roll out to a small traffic share with [ROLLOUT_COOKBOOK.md](ROLLOUT_COOKBOOK.md).
   Use [OPERATIONS.md](OPERATIONS.md) for monitoring and incident runbooks.

For a CDN in front of NGINX, read [CDN and Shared Caches](DEPLOYMENT_EXAMPLES.md#cdn-and-shared-caches).
The CDN must forward `Accept` and must cache HTML and Markdown separately.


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

For Ubuntu archive NGINX, follow the [Ubuntu loader checks](UBUNTU-LTS-NGINX-COMPATIBILITY.md#3-install-the-ubuntu-native-package)
before installation.

For both Ubuntu archive and nginx.org DEB packages on Ubuntu, APT hooks
such as `needrestart` can restart NGINX
before the post-installation check. Schedule a maintenance window, back up
your configuration and check the host's automatic restart policy first.
A pre-installation test cannot validate a loader added by the package.

In the [download block](#download-and-install), replace `VERSION=0.9.5`
with the target module version, without the leading `v`. Confirm the signing
subkey fingerprint for that release. Run the block to verify the signed
manifest and package checksum before installation.

After an upgrade or rollback, run `nginx -t` with the service executable and
its effective options. If validation fails, do not stop or restart a
running service. If a hook restarted NGINX, check its state and logs.
Restore the matching package and configuration before testing again.
Restart NGINX only after validation succeeds. A reload can retain the old module.

On Linux, compare the module device and inode in the new master's
`/proc/<pid>/maps` with the installed file. Investigate a mismatch or a
`(deleted)` mapping before serving traffic. On new connections, run the
[checks for the route's configuration](#verify-installation).

### Verify cached Markdown before restoring traffic

1. For each affected route, select a stable public URL that the origin and
   its shared caches and CDNs can serve. Identify the expected responses
   for each [Accept and User-Agent combination](#verify-installation).
   Keep the input and request headers fixed for each combination.
2. On an isolated instance with the same build and configuration, set
   `markdown_streaming off;`. For each combination that should return
   Markdown, confirm a complete, successful conversion. Record the decoded
   body length and SHA-256 separately for each URL and header combination.
3. Test every combination directly at the upgraded origin with its intended
   streaming setting. Require a successful transfer, HTTP 200 and the
   expected content type. Compare each decoded Markdown body's length and
   SHA-256 with its own reference. Stop on any mismatch.
4. Purge affected entries from all shared caches and CDNs. Repeat the
   [route-specific checks](#verify-installation) through each layer.
   Compare each decoded body with the corresponding origin response on
   the first and subsequent requests. Confirm cache hits where applicable.
   Keep traffic drained until all checks pass.

## Rollback

Before downgrading to v0.9.5 or v1.0.0-rc.3, set `markdown_streaming off;`
on affected Brotli routes in both the active and saved configurations.
Test the active configuration with the service executable and its effective
options. If the test fails, do not reload or proceed with a normal downgrade.
If the candidate module cannot load, use the
[offline recovery procedure](VERSION_ROLLBACK-1.0.0-rc.4.md#if-the-candidate-module-cannot-load)
instead. For other errors, correct the problem and repeat the test.

After a successful test, reload and confirm success before package hooks
can restart NGINX. Keep streaming off when you restore the saved
configuration. Before restoring traffic, [purge and verify affected caches](VERSION_ROLLBACK-1.0.0-rc.4.md#before-restoring-traffic).

For Ubuntu archive NGINX, follow the [Ubuntu rollback procedure](UBUNTU-LTS-NGINX-COMPATIBILITY.md#7-roll-back).
Prepare a single package loader before APT can restart NGINX.
For other packages, use the following steps.

In the [download block](#download-and-install), replace `VERSION=0.9.5`
with the previous module version, without the leading `v`. Confirm that
release's signing subkey fingerprint and check for a matching NGINX build.
For an RPM downgrade, change `rpm -Uvh` to `rpm -Uvh --oldpackage` in the block.
Run the block to verify and install the previous package.
Restore its matching configuration and follow the [restart checks](#upgrade).

## Uninstall

1. For a musl tarball only, first run `sudo nginx -T` with the service's
   effective `-c` and `-p` options. Record the absolute path from its
   `load_module` directive as `MODULE_SO`, resolving a relative path against
   the NGINX prefix. Then, for every package type, remove `markdown_filter`
   and the other `markdown_*` directives from the configuration. Remove the
   `load_module` line or disable the package loader snippet.
2. Run `sudo nginx -t` and restart NGINX. Confirm that the configuration no
   longer references the module.
3. Remove the package with the package manager for its family:
   - DEB from nginx.org: `sudo apt remove nginx-module-markdown-for-agents`
   - Ubuntu-native DEB: `sudo apt remove nginx-module-markdown-for-agents-ubuntu`
   - RPM: `sudo rpm -e nginx-module-markdown-for-agents`
   - musl tarball: after disabling its NGINX loader and restarting NGINX in
     Step 2, remove the file at the path recorded in Step 1:
     `sudo rm -- "$MODULE_SO"`
4. Run `sudo nginx -t` once more.


## Troubleshooting

| Symptom | Cause | Solution |
|---------|-------|----------|
| `module is not binary compatible` | Package built for a different NGINX version | Install the artifact whose filename matches your NGINX version |
| `cannot open shared object file` | `load_module` path does not match package family | Use `/usr/lib/nginx/modules/...` for DEB and `/usr/lib64/nginx/modules/...` for RPM |
| Checksum verification fails | Package and `SHA256SUMS` came from different releases or the download is corrupt | Re-download both files from the same GitHub Release |
| Bare APT/YUM install fails | Public package repositories are not published yet | Use the GitHub Release artifact workflow above |


This table covers package download, verification, and installation
errors. For module loading and runtime failures, use
[INSTALLATION.md section 10](INSTALLATION.md#10-troubleshooting) and
[OPERATIONS.md](OPERATIONS.md).


## Automated Diagnostics

Use [`nginx-markdown-doctor`](./doctor.md) for automated installation
verification after installing a package:

```bash
bash tools/doctor/nginx-markdown-doctor.sh
```

---

## Appendix A: Verified package installation block

Use this block after you select `SOURCE` and confirm the signing fingerprint.
It runs in a subshell, verifies the signed manifest and the selected package
checksum, installs the package, and stops on any verification failure.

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
