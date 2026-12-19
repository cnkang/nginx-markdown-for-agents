# Package Compatibility Guide

This document is the canonical compatibility reference for
nginx-markdown-for-agents prebuilt packages (.deb and .rpm). It explains the
NGINX dynamic module compatibility model, supported environments, and
troubleshooting guidance for version mismatch errors.

---

## Supported Scope

Release workflows target selected official nginx.org stable releases and
selected mainline releases for prebuilt packages. Availability is tag-specific:
a build-matrix entry does not guarantee that the project published a package.
The build compiles the module against the exact NGINX source version specified
in the build matrix and is not a universal shared library.

Key points:

- The project supports both nginx.org stable and selected mainline releases,
  as shown in the build matrix below.
- Each prebuilt package targets a specific NGINX version and CPU architecture.
- Users with unsupported NGINX versions must build from source (see below).

### Package Dependency Scope

The package manager dependency pins the exact upstream NGINX version. The DEB
metadata uses the closed interval `nginx (>= ${NGINX_VERSION})` plus `nginx (<<
next-patch)`. Distro revisions of the pinned version stay installable. A plain
NGINX patch upgrade no longer satisfies the dependency. This keeps the module
and NGINX versions in lock step. The RPM metadata
additionally requires the `nginx-rX.Y.Z` capability published by the official
nginx.org NGINX package, alongside an epoch-flexible floor (`nginx >= X.Y.Z`).
Omitting the epoch is deliberate: RPM's dependency comparison treats an omitted
epoch as epoch 0. A package whose epoch is higher satisfies the floor even when
its version component is below X.Y.Z — the floor is not version-scoped across
epochs. The `%pre` scriptlet performs the exact-version check at install time.

RPM therefore rejects a same-version package that does not provide the expected
NGINX package ABI capability before installation. **The project verifies runtime
compatibility only for the exact NGINX builds listed in the build matrix
below**. NGINX checks the binary compatibility signature at load time. The
signature covers the version number and the configure options that affect the
ABI. A module for another build therefore fails with `module is not binary
compatible`, even when the version string looks the same. Install the package
only on the NGINX build that matches the artifact filename.

---

## NGINX Dynamic Module Compatibility Model

### Binary Compat Signature

NGINX validates every dynamic module at load time using a **Binary
Compatibility Signature**. This signature derives from:

1. The NGINX version number (for example `1.26.3`).
2. The set of `./configure` options used to build NGINX.
3. Internal ABI markers that reflect struct layouts and API contracts.

When you add `load_module modules/ngx_http_markdown_filter_module.so;` to your
`nginx.conf` and run `nginx -t`, NGINX compares the module's compiled
signature against its own. If they do not match, NGINX refuses to load the
module and logs an error.

### The `--with-compat` Flag and Its Limitations

The `--with-compat` configure option reduces the set of options that
contribute to the binary compatibility signature. This makes it easier for
third-party modules to be compatible across different configure-option
combinations of the **same** NGINX version.

However, `--with-compat` does **not**:

- Guarantee cross-version compatibility (for example a module built for 1.26.3
  will not load on 1.24.0).
- Eliminate all signature differences (some options still affect the
  signature even with `--with-compat`).
- Make modules universally portable across different NGINX builds.

In summary: `--with-compat` reduces configure-option differences but does
not guarantee universality. The module must still compile against the
exact NGINX version it will run on.

---

## Build Matrix

The module is built and verified for multiple NGINX releases and platforms. For the complete, detailed compatibility breakdown, see the [Platform Compatibility Matrix](#platform-compatibility-matrix) at the bottom of this document.

### Artifact Naming

Each package filename encodes the full version and platform information to
prevent accidental use of an incompatible package:

- **DEB (nginx.org)**: `nginx-module-markdown-for-agents_{version}_nginx-{nginx_version}_{arch}.deb`
- **DEB (Ubuntu native)**: `nginx-module-markdown-for-agents-ubuntu_{version}_ubuntu-{suite}_nginx-{package_revision}_{arch}.deb`
- **RPM**: `nginx-module-markdown-for-agents-{version}-nginx{nginx_version}-1.{arch}.rpm`

Filename template:

```
nginx-module-markdown-for-agents_<VERSION>_nginx-1.26.3_amd64.deb
nginx-module-markdown-for-agents_<VERSION>_nginx-1.26.3_arm64.deb
nginx-module-markdown-for-agents-<VERSION>-nginx1.26.3-1.x86_64.rpm
nginx-module-markdown-for-agents-<VERSION>-nginx1.26.3-1.aarch64.rpm
```

Always select the package that matches both your NGINX version and CPU
architecture. Before downloading, verify that the selected GitHub Release
contains the exact package and `SHA256SUMS`. Otherwise build from source.

The NGINX version embedded in the artifact name is the version tested by the
release pipeline. After upgrading NGINX, install the package built for the new
NGINX version before reloading the module. Then run `nginx -t` to verify that
the module still loads with the active NGINX binary.

### Musl dynamic-module release path

The compatibility matrix in this document lists `release-packages.yml` as the
owner workflow of the musl dynamic-module rows. The `release-binaries.yml`
workflow remains the manual rebuild tool for existing releases. For the 0.9.2
release cycle the `musl-build` job of `release-packages.yml` builds the musl
tarballs **before** publication (tag + `workflow_dispatch` triggers).
`release-binaries.yml` never
runs on release publication. Both workflows consume the same
`tools/release-matrix.json` rows. The matrix rows are the single source of truth
for which musl versions and architectures ship.

### Checksum signature ownership

`release-packages.yml` is the publishing workflow and owns the detached
`SHA256SUMS.asc` signature. Its `integrity-signature` job runs on a tag push
inside the protected `release-signing` environment before publication.
`release-binaries.yml` builds and verifies archives only. It uploads workflow
artifacts and never signs or publishes release assets. A `SHA256SUMS.asc` on a
GitHub Release always comes from the canonical publication path.

---

## Unsupported Environments

The following NGINX variants are **not supported** by prebuilt packages:

| Environment | Reason |
|-------------|--------|
| Distribution-provided NGINX that has no project artifact | Compiled with different configure options, so the signature differs |
| Distribution-provided NGINX with a new package revision | The revision can change the ABI. Rebuild or reinstall the module |
| Vendor-patched NGINX | Modified source may alter ABI or internal structs |
| OpenResty | Includes LuaJIT patches and additional modules that change the binary signature |
| Tengine | Fork with significant internal changes incompatible with upstream ABI |
| Custom-compiled NGINX | Unknown configure options produce unpredictable signatures |

Ubuntu 24.04 LTS and Ubuntu 26.04 LTS have a dedicated native artifact family.
See [UBUNTU-LTS-NGINX-COMPATIBILITY.md](UBUNTU-LTS-NGINX-COMPATIBILITY.md).

For every other environment in the table, build the module from source against
your specific NGINX source tree and configuration. See the "Building from
Source" section below.

### How to Identify Your NGINX Source

Run `nginx -V` and inspect the output:

```bash
nginx -V 2>&1 | head -5
```

- **nginx.org official**: Version line shows `nginx/1.26.x` with no
  distribution suffix. The `--prefix` is typically `/etc/nginx`.
- **Distribution-provided**: Version line may include a suffix like
  `(Ubuntu)`, package provenance identifies a distribution build, or an
  explicitly documented configure marker identifies distribution-specific
  paths. `--conf-path` alone is not a reliable discriminator.
- **OpenResty**: Version line shows `openresty/...` or includes
  `--with-luajit`.
- **Tengine**: Version line shows `Tengine/...`.

---

## Version Mismatch Error Troubleshooting

### Common Error Messages

When the module's binary compatibility signature does not match the running
NGINX binary, you will see errors like:

```text
nginx: [emerg] module "/usr/lib/nginx/modules/ngx_http_markdown_filter_module.so"
  version 1026003 instead of 1024000 in /etc/nginx/nginx.conf:1
```

```text
nginx: [emerg] module "/usr/lib/nginx/modules/ngx_http_markdown_filter_module.so"
  is not binary compatible in /etc/nginx/nginx.conf:1
```

### Diagnosis Steps

1. **Check your NGINX version**:

   ```bash
   nginx -v
   ```

   Compare the reported version against the package filename. They must
   match exactly (for example package built for `nginx-1.26.3` requires NGINX
   `1.26.3`).

2. **Check your architecture**:

   ```bash
   uname -m
   ```

   Ensure you installed the correct architecture variant (`amd64`/`x86_64`
   or `arm64`/`aarch64`).

3. **Check for `--with-compat`**:

   ```bash
   nginx -V 2>&1 | grep -- '--with-compat'
   ```

   Official nginx.org builds do not strictly require `--with-compat` because
   the package compiles against the exact version. Its absence on a
   non-official build is a warning signal, not proof of incompatibility. A
   custom build may still match the required source and version.

4. **Verify NGINX source**:

   Confirm you are running an nginx.org official build, not a
   distribution-provided or vendor-patched variant (see "How to Identify
   Your NGINX Source" above).

### Resolution

| Situation | Action |
|-----------|--------|
| Wrong NGINX version | Install the nginx.org stable version matching the package, or download the package matching your version |
| Wrong architecture | Download the correct architecture variant |
| Distribution-provided NGINX | Switch to nginx.org official packages, or build the module from source |
| OpenResty / Tengine / custom | Build the module from source against your NGINX source tree |

---

## Building from Source

If your environment is not covered by the prebuilt packages, you can compile
the module from source against your local NGINX installation.

### Prerequisites

- NGINX source tree matching your installed NGINX version
- C compiler (gcc or clang)
- Rust toolchain (edition 2024, MSRV 1.98)
- Standard build tools (make, pkg-config)

### Steps

1. **Obtain the NGINX source** matching your installed version:

   ```bash
   nginx -v  # note the version number
   # Download matching source from https://nginx.org/en/download.html
   tar xzf nginx-<version>.tar.gz
   ```

2. **Clone the module source** (before entering the NGINX source tree, so
   the module lives outside it):

   ```bash
   git clone https://github.com/cnkang/nginx-markdown-for-agents.git
   ```

3. **Configure NGINX with the module**:

   ```bash
   cd nginx-<version>
   ./configure --with-compat --add-dynamic-module=../nginx-markdown-for-agents
   ```

   Use `--with-compat` to maximize compatibility with your existing NGINX
   binary. If your NGINX was built with specific configure options, replicate
   them here (check `nginx -V` output).

4. **Build the module**:

   ```bash
   make modules
   ```

5. **Install the module**:

   ```bash
   sudo cp objs/ngx_http_markdown_filter_module.so /usr/lib/nginx/modules/
   ```

6. **Enable and verify**:

   Add to `nginx.conf` (top-level, before the `http` block):

   ```nginx
   load_module modules/ngx_http_markdown_filter_module.so;
   ```

   Then verify and restart only when the test succeeds (the copy replaced a
   loaded module binary). A failed `nginx -t` must leave the running service
   alone:

   ```bash
   sudo nginx -t && sudo systemctl restart nginx
   ```

7. **Confirm the module is active**:

   ```bash
   curl -sD - -o /dev/null -H "Accept: text/markdown" http://localhost/
   ```

   A successful response includes `Content-Type: text/markdown` in the
   headers when the module is processing eligible responses.

---

## References

- [NGINX Dynamic Modules documentation](https://nginx.org/en/docs/ngx_core_module.html#load_module)
- [FFI ABI Compatibility Assumptions](../architecture/FFI_ABI_COMPATIBILITY.md)
- [Installation Guide](../guides/INSTALLATION.md)

---

> **Current qualification:** This matrix describes the current qualification
> line, not the published v0.9.5 asset inventory. For a published v0.9.5
> install, use only assets present in that release. The 1.30.8 and 1.31.10
> packages are not in v0.9.5. The published v0.9.5 release does include the
> Ubuntu-native packages for Ubuntu 24.04 and 26.04, even while their matrix
> rows remain `pending`.

<!-- BEGIN:release-matrix:compatibility-matrix -->

## Platform Compatibility Matrix

| NGINX Version | Channel | OS | libc | Arch | Artifact | Required Test Level | Tier | State | Blocking | Workflow |
|---------------|---------|-----|------|------|----------|---------------------|------|-------|----------|----------|
| 1.31.11 | mainline | linux | glibc | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.31.11 | mainline | linux | musl | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.31.11 | mainline | linux | glibc | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.31.11 | mainline | linux | musl | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.31.10 | mainline | linux | glibc | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.31.10 | mainline | linux | musl | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.31.10 | mainline | linux | glibc | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.31.10 | mainline | linux | musl | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.31.9 | mainline | linux | glibc | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.31.9 | mainline | linux | musl | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.31.9 | mainline | linux | glibc | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.31.9 | mainline | linux | musl | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.30.9 | stable | linux | glibc | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.30.9 | stable | linux | musl | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.30.9 | stable | linux | glibc | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.30.9 | stable | linux | musl | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.30.8 | stable | linux | glibc | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.30.8 | stable | linux | musl | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.30.8 | stable | linux | glibc | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.30.8 | stable | linux | musl | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.30.7 | stable | linux | glibc | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.30.7 | stable | linux | musl | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.30.7 | stable | linux | glibc | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.30.7 | stable | linux | musl | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.28.3 | stable | ubuntu-26.04 | glibc | arm64 | deb-package | smoke-test | supported | pending | Yes | `.github/workflows/release-packages.yml` |
| 1.28.3 | stable | ubuntu-26.04 | glibc | amd64 | deb-package | smoke-test | supported | pending | Yes | `.github/workflows/release-packages.yml` |
| 1.28.3 | stable | linux | glibc | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.28.3 | stable | linux | musl | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.28.3 | stable | linux | glibc | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.28.3 | stable | linux | musl | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.28.3 | stable | debian12 | glibc | arm64 | deb-package | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.28.3 | stable | debian12 | glibc | amd64 | deb-package | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.28.3 | stable | any | n/a | any | source | native-smoke | best-effort | pending | No | `.github/workflows/ci.yml` |
| 1.28.3 | stable | almalinux9 | glibc | arm64 | rpm-package | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.28.3 | stable | almalinux9 | glibc | amd64 | rpm-package | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.26.3 | stable | macos | darwin | arm64 | homebrew-formula | formula-gate | experimental | pending | No | `.github/workflows/homebrew-formula-gate.yml` |
| 1.26.3 | stable | linux | glibc | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.26.3 | stable | linux | musl | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.26.3 | stable | linux | glibc | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.26.3 | stable | linux | musl | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.26.3 | stable | debian12 | glibc | arm64 | deb-package | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.26.3 | stable | debian12 | glibc | arm64 | docker-image | functional-check | supported | verified | Yes | `.github/workflows/official-nginx-docker.yml` |
| 1.26.3 | stable | debian12 | glibc | amd64 | deb-package | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.26.3 | stable | debian12 | glibc | amd64 | docker-image | functional-check | supported | verified | Yes | `.github/workflows/official-nginx-docker.yml` |
| 1.26.3 | stable | any | n/a | any | source | ci-only | best-effort | pending | No | `.github/workflows/ci.yml` |
| 1.26.3 | stable | alpine3.20 | musl | arm64 | docker-image | functional-check | supported | verified | Yes | `.github/workflows/official-nginx-docker.yml` |
| 1.26.3 | stable | alpine3.20 | musl | amd64 | docker-image | functional-check | supported | verified | Yes | `.github/workflows/official-nginx-docker.yml` |
| 1.26.3 | stable | almalinux9 | glibc | arm64 | rpm-package | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.26.3 | stable | almalinux9 | glibc | amd64 | rpm-package | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.24.0 | stable | ubuntu-24.04 | glibc | arm64 | deb-package | smoke-test | supported | pending | Yes | `.github/workflows/release-packages.yml` |
| 1.24.0 | stable | ubuntu-24.04 | glibc | amd64 | deb-package | smoke-test | supported | pending | Yes | `.github/workflows/release-packages.yml` |
| 1.24.0 | stable | linux | glibc | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.24.0 | stable | linux | musl | arm64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.24.0 | stable | linux | glibc | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.24.0 | stable | linux | musl | amd64 | dynamic-module | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.24.0 | stable | debian12 | glibc | arm64 | deb-package | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.24.0 | stable | debian12 | glibc | amd64 | deb-package | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.24.0 | stable | almalinux9 | glibc | arm64 | rpm-package | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |
| 1.24.0 | stable | almalinux9 | glibc | amd64 | rpm-package | smoke-test | supported | verified | Yes | `.github/workflows/release-packages.yml` |

### Tier Definitions

- **supported**: The project commits to this row and blocks release until CI passes, the artifact exists, and installation succeeds. Pending evidence does not prove support. Compatibility-floor maintenance rows carry the same commitment for the platforms they cover.
- **experimental**: Available, not guaranteed, CI non-blocking, noted in release notes.
- **best-effort**: The project may produce an artifact for the listed platform but the row is not a release gate. Availability is not guaranteed and the row does not block the release. Source-only rows use this tier when they are not part of the prebuilt-package surface.
- **unsupported**: No artifacts, no commitment.

### Verification State

- **pending**: The project has not recorded the required CI or installation evidence for the current candidate. This state does not count as verified. A supported pending row blocks release until its evidence passes.
<!-- END:release-matrix:compatibility-matrix -->

## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0.0-rc.3 | 2026-12-18 | Hermes | Updated the qualification note to v0.9.5 and explained pending Ubuntu-native rows. |
| 1.0.0-rc.1 | 2026-12-02 | Hermes | Recorded the candidate identity and current qualification matrix. v0.9.4 remains the published asset set. |
| 0.9.4 | 2026-11-22 | Codex | Regenerated the compatibility matrix for the v0.9.4 release. |
| 0.9.3 | 2026-11-02 | Hermes | Regenerated the compatibility matrix for the v0.9.3 release. |
| 0.9.2 | 2026-10-08 | Hermes | Added the Ubuntu 26.04 default-repository NGINX 1.28.3 rows to the platform compatibility matrix |
| 0.9.2 | 2026-09-21 | Hermes | Language review: confirmed passive-voice and semicolon findings rewritten in the active voice |
| 0.9.2 | 2026-09-17 | Hermes | Checksum-signature ownership clarified: release-packages.yml signs, release-binaries.yml never does |
| 0.9.1 | 2026-07-28 | Codex | Clarified that compatibility-matrix coverage does not imply a published package asset; made artifact names version-neutral templates. |
| 0.9.1 | 2026-07-17 | Kang | Consolidated build matrix references to prevent version conflicts with dynamic support matrix for v0.9.1. |
| 0.8.3 | 2026-06-26 | Kang | Updated artifact naming examples to 0.8.3 |
| 0.7.0 | 2026-05-18 | Kiro | Initial compatibility guide for prebuilt package release |
