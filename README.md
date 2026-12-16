# NGINX Markdown for Agents

[![Latest Release](https://img.shields.io/github/v/release/cnkang/nginx-markdown-for-agents?sort=semver)](https://github.com/cnkang/nginx-markdown-for-agents/releases) [![NGINX](https://img.shields.io/badge/NGINX-%3E%3D1.24.0-009639?logo=nginx&logoColor=white)](https://github.com/cnkang/nginx-markdown-for-agents/blob/main/docs/guides/INSTALLATION.md) [![CI](https://github.com/cnkang/nginx-markdown-for-agents/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/cnkang/nginx-markdown-for-agents/actions/workflows/ci.yml) [![Security Scanning](https://github.com/cnkang/nginx-markdown-for-agents/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/cnkang/nginx-markdown-for-agents/actions/workflows/codeql.yml) [![License](https://img.shields.io/github/license/cnkang/nginx-markdown-for-agents)](https://github.com/cnkang/nginx-markdown-for-agents/blob/main/LICENSE) [![Quality Gate Status](https://sonarcloud.io/api/project_badges/measure?project=cnkang_nginx-markdown-for-agents&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=cnkang_nginx-markdown-for-agents)

English | [Simplified Chinese](README_zh-CN.md)

> HTML in. Markdown out.
> When the client asks for it, or when you decide to serve it.

**Linux** · [Install and test Markdown on an existing site](#quick-start)

> Current release line: v0.9.5, published 2026-12-15 as the latest public
> stable release. v0.9.5 is a compatibility maintenance release that keeps
> the 20 active directives and their defaults, HTTP representation, metrics,
> diagnostics, reason codes, and FFI ABI version 3 unchanged. v0.9.2 is the
> final planned breaking release before v1.0. Use release-tag downloads.

> The project published 1.0.0-rc.3 as a prerelease on 2026-12-15. The stable
> default remains v0.9.5.

> Release publication requires CI build, load, and request evidence for each
> `verified` compatibility row, bound to the approved release commit and its
> workflow run. Check each target's state in the matrix. See the
> [0.9.5 release notes](docs/releases/0.9.5-release-notes.md) and the
> [RC.3 release notes](docs/releases/1.0.0-rc.3-release-notes.md).

The v0.9.5 release prepares module artifacts for the patched NGINX stable
1.30.9 and mainline 1.31.11 builds and refreshes the Ubuntu-native package
revisions. The v0.9.4 release moved error handling, configuration merge, large
responses, streaming failure and cache tests, and module benchmark threshold
decisions to Rust. The existing test and performance commands still work.

NGINX Markdown for Agents adds a machine-friendly Markdown representation to
HTML pages that you already serve. Clients that send `Accept: text/markdown`
receive Markdown. Browsers and other clients keep receiving the original HTML.

The module performs conversion at the NGINX edge. It does not require an
application rewrite, a second content API, or a separate scraping service.
It can also target selected bots through User-Agent matching.

## What it does

| Request | Result |
|---------|--------|
| `Accept: text/markdown` | Markdown with `Content-Type: text/markdown` |
| `Accept: text/html` | Original HTML |
| Matched User-Agent with `markdown_accept force` | Markdown without changing the upstream `Accept` header |

The module removes browser-oriented noise before an agent consumes a page.
This can reduce token use and make the page structure easier to interpret.
The same URL can continue to serve HTML to browsers.

## Quick Start

### 1. Install the module

**Linux** — Run `nginx -v`. On Debian and Ubuntu, also check
`apt-cache policy nginx` for the installed package source. Follow the
[Linux quick start](docs/guides/PACKAGE_INSTALLATION.md#linux-quick-start) to verify and install the matching package.

| Installed NGINX | Run in Bash |
|---|---|
| nginx.org on Debian or Ubuntu | `SOURCE=deb` |
| Ubuntu archive on 24.04 or 26.04 | `SOURCE=ubuntu` |
| nginx.org on RHEL or compatible systems | `SOURCE=rpm` |

If `nginx -v` ends in `(Ubuntu)`, use `SOURCE=ubuntu` with the
[signed DEB instructions](docs/guides/PACKAGE_INSTALLATION.md#download-and-install).
Skip the generic installer and the manual `load_module` line.
Ubuntu and nginx.org builds can have different ABIs at the same version.
For other environments, see the [Installation Guide](docs/guides/INSTALLATION.md#2-shortest-success-path).

For macOS, the project Homebrew tap provides a release-tag package:

```bash
brew tap cnkang/nginx-markdown
brew install cnkang/nginx-markdown/nginx-markdown-module
```

Dynamic modules must match the exact NGINX version they load into. Check
`nginx -v` before selecting a package or building from source.

### 2. Enable Markdown on a location

[Load the module](docs/guides/PACKAGE_INSTALLATION.md#serve-your-first-markdown-page)
`ngx_http_markdown_filter_module.so` only once.
Add this directive inside an existing HTML location. Keep its `root` or `proxy_pass`.

```nginx
markdown_filter on;
```

For a first install, check the configuration and reload the running server. Restart NGINX after a module upgrade.

```bash
sudo nginx -t && sudo nginx -s reload
```

Replace the URLs below with an HTML page in that location.

### 3. Verify both representations

```bash
curl -sD - -o /dev/null -H "Accept: text/markdown" http://localhost/
curl -sD - -o /dev/null -H "Accept: text/html" http://localhost/
```

The first request returns `Content-Type: text/markdown`. The second
request keeps the upstream HTML response. Use the
[installation troubleshooting guide](docs/guides/INSTALLATION.md#10-troubleshooting)
when the result differs.

If you use Cloudflare, [cache HTML and Markdown separately](docs/guides/DEPLOYMENT_EXAMPLES.md#cloudflare-cdn)
and verify both formats through the CDN.

## 0.9.2 configuration essentials

0.9.2 freezes the public configuration at 20 active directives. Removed
directives fail `nginx -t` with NGINX's standard `unknown directive` error.
Use the [migration guide](docs/guides/MIGRATION-0.9.2.md) to replace them.
Configure behavior explicitly so `nginx -T` shows your selected settings.

```nginx
http {
    markdown_cache_validation ims_only;
    markdown_streaming auto;
    markdown_limits conversion_memory=64m conversion_timeout=30s
        parser_timeout=10s max_inflight=64;

    server {
        listen 80;

        location /docs/ {
            markdown_filter on;
            markdown_accept strict;
            proxy_pass http://backend;
        }
    }
}
```

- `markdown_streaming off` selects full-buffer conversion. `auto` prefers
  streaming for every response that clears the eligibility gates. Eligible
  responses that cannot stream use the full-buffer engine. Ineligible responses
  pass through unchanged. `force` requests streaming after the same checks pass.
- `markdown_limits` bounds conversion memory, time, decompression, streaming
  buffers, and concurrent work.
- `markdown_accept strict` is a safe default for staged rollout. Use
  `force` only when that behavior is intentional.
- `markdown_error_policy` controls whether conversion errors pass through or
  return a configured status.

See the [Configuration Reference](docs/guides/CONFIGURATION.md) for the full
directive table. Use the [0.9.2 migration guide](docs/guides/MIGRATION-0.9.2.md)
before changing an existing 0.9.1 configuration.

## Target selected bots

Many AI crawlers send browser-style `Accept` headers. Use NGINX `map` to select
known User-Agent values, then set `markdown_accept force` for that location.
The module does not rewrite the `Accept` header sent to the upstream.

```nginx
http {
    map $http_user_agent $markdown_for_bot {
        default       off;
        "~*ClaudeBot" on;
        "~*GPTBot"    on;
        "~*Googlebot" on;
    }

    server {
        listen 80;

        location /docs/ {
            markdown_filter $markdown_for_bot;
            markdown_accept force;
            proxy_pass http://backend;
        }
    }
}
```

```bash
curl -sS -D - -o /dev/null \
    -A "ClaudeBot/1.0" -H "Accept: text/html" http://localhost/docs/
```

The [bot-targeted example](examples/nginx-configs/06-bot-targeted-conversion.conf)
contains a larger User-Agent map. Status, content-type, size, and other
eligibility checks still apply.

## What changed in 0.9.3

0.9.3 is a compatibility maintenance release. An existing 0.9.2 configuration
keeps working without a change. The release does not add, remove, or rename a
directive.

- 0.9.3 targeted stable 1.30.6 and mainline 1.31.8 for glibc and musl,
  on amd64 and arm64. A row becomes supported when the release workflow
  records build, load, and request evidence for it.
- NGINX 1.30.5 and 1.31.6 dynamic-module targets and their Debian 12 and
  AlmaLinux 9 package targets move from supported to best-effort. These rows
  no longer block releases. NGINX 1.30.4 remained supported and release-blocking
  for performance baselines at that time.
- The project supports Ubuntu 24.04 LTS and Ubuntu 26.04 LTS native NGINX on
  amd64 and arm64 through the `nginx-module-markdown-for-agents-ubuntu` package.
  That package depends on the Ubuntu ABI. An ABI-changing security update cannot
  leave the module loaded against an incompatible binary.
- A new promotion path ties a supported row to a recorded evidence file. The
  weekly discovery job still adds a new version as best-effort and pending.

Read the [0.9.3 release notes](docs/releases/0.9.3-release-notes.md). The
[Ubuntu compatibility guide](docs/guides/UBUNTU-LTS-NGINX-COMPATIBILITY.md)
covers the distro build, and the
[compatibility support policy](docs/guides/COMPATIBILITY-SUPPORT-POLICY.md)
defines the support contracts.

## What changed in 0.9.2

0.9.2 is a breaking release. Read the
[release notes](docs/releases/0.9.2-release-notes.md) before upgrading.

- Profiles, OTel, per-path metrics, shadow mode, and retired directives no
  longer exist in the active configuration. The
  [migration guide](docs/guides/MIGRATION-0.9.2.md) maps removed settings to
  replacements. Run `nginx -t` after migration.
- The convergence removed runtime dynamic configuration files, watchers,
  dry-run promotion, and last-known-good snapshots. Move desired values to static
  directives and apply them through a validated reload or restart.
- Diagnostics uses read-only JSON schema v3 and accepts only `GET` and `HEAD`.
  Its built-in access boundary is loopback-only. Prometheus metrics use the
  frozen v1 contract.
- The internal C/Rust FFI ABI advances to v3. Rebuild the module and converter
  together. The FFI is an internal surface and has no cross-version guarantee.

Use the [upgrade guide](docs/guides/UPGRADE-TO-0.9.2.md) for binary replacement,
configuration migration, service restart, and post-upgrade checks. Use the
[rollback guide](docs/guides/VERSION_ROLLBACK-0.9.2.md) when you need to
downgrade.

## Capabilities

| Capability | Summary |
|------------|---------|
| Content negotiation | Return Markdown on request or for selected bots |
| HTML passthrough | Leave browser and non-eligible responses unchanged |
| Compression handling | Process gzip, deflate, and Brotli upstream responses |
| Bounded conversion | Use full-buffer or bounded streaming conversion |
| Cache-aware responses | Support ETags and conditional requests for variants |
| Output controls | Sanitize links, prune noise, and add optional metadata |
| Failure and observability | Configure error policy, diagnostics, and Prometheus metrics |

## Platform support

Release tooling generates the matrix below from the release policy source. It lists the
tested NGINX versions, platforms, artifacts, and support tiers. See the
[package compatibility guide](docs/guides/PACKAGE_COMPATIBILITY.md) for
installation-specific details.

The support matrix describes the current release qualification. The
published v0.9.5 release contains the 1.30.9 and 1.31.11 packages. Use only
assets present in a release.

<!-- BEGIN:release-matrix:support-matrix -->

| NGINX | Channel | OS | libc | Arch | Artifact | Tier | State | Blocking |
|-------|---------|-----|------|------|----------|------|-------|----------|
| 1.31.11 | mainline | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.31.11 | mainline | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.31.11 | mainline | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.31.11 | mainline | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.31.10 | mainline | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.31.10 | mainline | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.31.10 | mainline | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.31.10 | mainline | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.31.9 | mainline | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.31.9 | mainline | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.31.9 | mainline | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.31.9 | mainline | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.30.9 | stable | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.30.9 | stable | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.30.9 | stable | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.30.9 | stable | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.30.8 | stable | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.30.8 | stable | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.30.8 | stable | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.30.8 | stable | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.30.7 | stable | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.30.7 | stable | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.30.7 | stable | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.30.7 | stable | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.28.3 | stable | ubuntu-26.04 | glibc | arm64 | deb-package | supported | pending | Yes |
| 1.28.3 | stable | ubuntu-26.04 | glibc | amd64 | deb-package | supported | pending | Yes |
| 1.28.3 | stable | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.28.3 | stable | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.28.3 | stable | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.28.3 | stable | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.28.3 | stable | debian12 | glibc | arm64 | deb-package | supported | verified | Yes |
| 1.28.3 | stable | debian12 | glibc | amd64 | deb-package | supported | verified | Yes |
| 1.28.3 | stable | any | n/a | any | source | best-effort | pending | No |
| 1.28.3 | stable | almalinux9 | glibc | arm64 | rpm-package | supported | verified | Yes |
| 1.28.3 | stable | almalinux9 | glibc | amd64 | rpm-package | supported | verified | Yes |
| 1.26.3 | stable | macos | darwin | arm64 | homebrew-formula | experimental | pending | No |
| 1.26.3 | stable | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.26.3 | stable | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.26.3 | stable | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.26.3 | stable | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.26.3 | stable | debian12 | glibc | arm64 | deb-package | supported | verified | Yes |
| 1.26.3 | stable | debian12 | glibc | arm64 | docker-image | supported | verified | Yes |
| 1.26.3 | stable | debian12 | glibc | amd64 | deb-package | supported | verified | Yes |
| 1.26.3 | stable | debian12 | glibc | amd64 | docker-image | supported | verified | Yes |
| 1.26.3 | stable | any | n/a | any | source | best-effort | pending | No |
| 1.26.3 | stable | alpine3.20 | musl | arm64 | docker-image | supported | verified | Yes |
| 1.26.3 | stable | alpine3.20 | musl | amd64 | docker-image | supported | verified | Yes |
| 1.26.3 | stable | almalinux9 | glibc | arm64 | rpm-package | supported | verified | Yes |
| 1.26.3 | stable | almalinux9 | glibc | amd64 | rpm-package | supported | verified | Yes |
| 1.24.0 | stable | ubuntu-24.04 | glibc | arm64 | deb-package | supported | pending | Yes |
| 1.24.0 | stable | ubuntu-24.04 | glibc | amd64 | deb-package | supported | pending | Yes |
| 1.24.0 | stable | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.24.0 | stable | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.24.0 | stable | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.24.0 | stable | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.24.0 | stable | debian12 | glibc | arm64 | deb-package | supported | verified | Yes |
| 1.24.0 | stable | debian12 | glibc | amd64 | deb-package | supported | verified | Yes |
| 1.24.0 | stable | almalinux9 | glibc | arm64 | rpm-package | supported | verified | Yes |
| 1.24.0 | stable | almalinux9 | glibc | amd64 | rpm-package | supported | verified | Yes |
<!-- END:release-matrix:support-matrix -->

## Documentation

| Need | Canonical documentation |
|------|-------------------------|
| Install or build | [Installation](docs/guides/INSTALLATION.md), [Build Instructions](docs/guides/BUILD_INSTRUCTIONS.md) |
| Configure directives | [Configuration Reference](docs/guides/CONFIGURATION.md) |
| Deploy and operate | [Deployment Examples](docs/guides/DEPLOYMENT_EXAMPLES.md), [Operations](docs/guides/OPERATIONS.md) |
| Upgrade or roll back | [0.9.5 upgrade](docs/guides/UPGRADE-TO-0.9.5.md), [0.9.5 rollback](docs/guides/VERSION_ROLLBACK-0.9.5.md), [0.9.4 upgrade](docs/guides/UPGRADE-TO-0.9.4.md), [0.9.4 rollback](docs/guides/VERSION_ROLLBACK-0.9.4.md), [0.9.2 migration](docs/guides/MIGRATION-0.9.2.md) |
| 1.0.0-rc.3 prerelease | [Upgrade](docs/guides/UPGRADE-TO-1.0.0-rc.3.md), [Migration](docs/guides/MIGRATION-1.0.0-rc.3.md), [Rollback](docs/guides/VERSION_ROLLBACK-1.0.0-rc.3.md) |
| Understand features | [Features index](docs/features/README.md), [Decompression](docs/features/DECOMPRESSION.md), [Streaming](docs/features/STREAMING_COMPATIBILITY.md) |
| Understand architecture | [Architecture index](docs/architecture/README.md), [System Architecture](docs/architecture/SYSTEM_ARCHITECTURE.md) |
| Validate or contribute | [Testing index](docs/testing/README.md), [Harness index](docs/harness/README.md) |
| Prepare a release | [Same-SHA qualification reuse](docs/guides/RELEASE-QUALIFICATION-REUSE.md) |
| Contribute or report a vulnerability | [Contributing](CONTRIBUTING.md), [Security policy](SECURITY.md) |

## Development and validation

Run the smallest relevant check for the change:

```bash
make test
make test-rust
make test-nginx-unit
make test-e2e-rust
```

Documentation and repository-contract changes also require:

```bash
make docs-check
make harness-check
```

After a successful release preflight, a tag for the same full commit SHA can
reuse the fuzz and short-soak qualifications. The gate first validates the
source run, artifact, attestation, and records. Package builds, compatibility evidence, RC
and performance gates still run. Missing or mismatched evidence falls back to
the long checks. See the [qualification reuse guide](docs/guides/RELEASE-QUALIFICATION-REUSE.md).

Before submitting a change, run the complete local gate set and push profile:

```bash
make test-all
make pre-push-check
```

`test-all` reports platform-dependent skips explicitly. Runtime E2E and
coverage have separate targets: `test-all-e2e` and `test-all-coverage`.

Runtime integration and native E2E checks require a real NGINX binary. Set
`NGINX_BIN=/absolute/path/to/nginx` when NGINX is not on `PATH`. See the
[testing documentation](docs/testing/README.md) for the full test matrix.

Building from source requires Rust 1.98.1 (MSRV 1.98, pinned in
`rust-toolchain.toml`).

## Earlier releases

The 0.9.1 line is the immediate compatibility baseline for 0.9.2. Use the
[0.9.2 migration guide](docs/guides/MIGRATION-0.9.2.md) for that upgrade.
For 0.9.0 and older releases, use the [CHANGELOG](CHANGELOG.md) and the
versioned migration guides. This README intentionally does not duplicate
historical release logs.

## Roadmap

- Keep the frozen Prometheus and diagnostics contracts compatible with external
  monitoring systems.
- Expand official APT and YUM distribution channels.
- Extend `nginx-markdown-doctor` and runtime monitoring guidance.

## License

BSD 2-Clause "Simplified" License. See [LICENSE](LICENSE).

## Document updates

| Version | Date | Change |
|---------|------|--------|
| 1.0.0-rc.3 | 2026-12-15 | Published the RC.3 prerelease and recorded its qualification, observation, and post-publication verification. |
| 1.0.0-rc.1 | 2026-11-25 | Recorded the candidate identity and the release-state documents for the 1.0 line. |
| 0.9.5 | 2026-12-15 | Published the v0.9.5 compatibility maintenance release and recorded its post-publication verification. |
| 0.9.4 | 2026-11-23 | Added same-SHA release preflight qualification reuse guidance. |
| 0.9.2 | 2026-10-08 | Unified the release date to 2026-10-08 and the published release status, and added the Ubuntu 26.04 default-repository NGINX 1.28.3 support rows |
| 0.9.2 | 2026-10-03 | Update release target, simplify migration guidance, and document complete validation |
| 0.9.2 | 2026-09-30 | Finalized the entry point for the v0.9.2 stable release (publication date and status). |
| 0.9.2 | 2026-09-01 | Reorganized the entry point around the 0.9.2 contract and linked canonical guides. |

Older README changes are available in the Git history.
