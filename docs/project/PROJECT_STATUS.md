# NGINX Markdown for Agents - Project Status

## Status Snapshot

This project is a production-oriented NGINX filter module backed by a Rust
HTML-to-Markdown converter (through FFI). It performs HTTP content negotiation
and returns Markdown when clients request `Accept: text/markdown`.

The repository also includes a repo-owned harness for spec resolution, agent
routing, risk overlays, and harness-specific validation. Public docs and tools
track that harness rather than private local steering files.

## Current Assessment

v1.0.0-rc.3 is the latest published prerelease and v0.9.5
is the current stable release and rollback baseline until GA.
Routine 0.9.x releases have ended. The Brotli fix will ship on the
1.0 line. The [security reporting policy](../../SECURITY.md) remains unchanged.

The project includes
bounded full-buffer conversion by default (`markdown_streaming off`) with
explicit streaming opt-in. It provides Rust-first architecture modules for
Accept negotiation, conditional requests, decision logic, and header plan
application. The project enforces a unified decompression budget through
`markdown_limits` (conversion_memory, parser_budget, decompressed_size,
conversion_timeout, parser_timeout). The project also ships a read-only runtime
diagnostics endpoint and static configuration with validated reload/restore
procedures. The delivery surface includes a DEB/RPM packaging pipeline,
Kubernetes deployment examples, and FFI ABI layout verification.

CI adds supply-chain hardening, supplemental static security checks, and
report-oriented supply-chain visibility. A repo-owned harness governs agent
workflows. The project has implemented and tested the core feature set. The
codebase includes unit, integration, E2E, fuzz-oriented validation entrypoints,
and harness-specific validation entrypoints, along with documentation covering
installation, configuration, operations, architecture, and contributor-facing
harness maintenance.

### 1.0 Preparation

**Status:** preparing `1.0.0-rc.4` for independent qualification. Two capabilities landed for the 1.0 line.

- `make compatibility-contract-check` compares a candidate against frozen
  manifests of the published release tags. It catches a breaking change that a
  coordinated edit of the implementation and the current inventory would hide.
- `packaging/scripts/release_version.py` maps a SemVer release identity onto the
  Debian and RPM package versions, so a prerelease sorts below its final
  release in both families.

The Week 1 record is in
[1.0.0-week1-results.md](../development/1.0.0-week1-results.md), and the release
verdict is in
[1.0.0-rc1-readiness.md](../development/1.0.0-rc1-readiness.md). The 1.0.0
stable release remains open.

### Current Release Line 1.0.0-rc.4

**Status:** Release candidate. Publication pending.

The 1.0.0-rc.4 artifacts will become available after publication. See the
[Brotli mitigation](../releases/1.0.0-rc.4-release-notes.md) and
[qualification requirements](../development/1.0.0-rc.4-qualification.md).
GA remains **NO-GO** pending independent validation, a new observation
window after publication and maintainer approval.

### Published Release Line 1.0.0-rc.3

**Status:** Release candidate. Published as a prerelease on 2026-12-15. Not a
stable release.

The project published the 1.0.0-rc.3 artifacts on 2026-12-15 from tag
`v1.0.0-rc.3` at `7de44d63` with 82 assets. The third candidate provides
artifacts for NGINX stable 1.30.9 and mainline 1.31.11 and refreshes the
Ubuntu-native package targets. See the
[RC.3 release notes](../releases/1.0.0-rc.3-release-notes.md) and the
[RC.3 qualification record](../development/1.0.0-rc.3-qualification.md).
Exact-SHA qualification runs `49516441555` and `49528981907` passed, the tag
run `49574306899` passed, and post-publication verification passed for all 82
assets. The [GA assessment](../development/1.0.0-ga-readiness.md) separates
calendar time from tag dispatches and records a streaming Brotli blocker.
The [December 24 lifecycle run](../evidence/1.0.0-rc.3/post-publication/lifecycle/README.md)
passed all ten native targets and 495 assertions across amd64 and arm64.

### Published Release Line 1.0.0-rc.2

**Status:** Release candidate. Published on 2026-12-14. Not a stable release.
Superseded by RC.3.

See the [RC.2 artifacts](https://github.com/cnkang/nginx-markdown-for-agents/releases/tag/v1.0.0-rc.2).
The second candidate carries installer and dependency fixes and updated
release evidence checks. See the
[RC.2 release notes](../releases/1.0.0-rc.2-release-notes.md).

The published candidate is frozen at `fe484b4a`. Independent verification
passes for all 64 checksums, the detached signature, the 18 DEB and 14 RPM
embedded signatures, the release manifest, the source bundle, and the
candidate-bound SBOM index. The ten-target operator lifecycle passed on five
native and five emulated targets. The observation ledger covers 2026-12-14 and
2026-12-15 (2 covered days of a 21-30 day window).

The [GA assessment](../development/1.0.0-ga-readiness.md) records the
Brotli truncation that disqualified RC.3. Its observation dates are historical.

### Published Release Line 0.9.5

**Status:** Stable release, published 2026-12-15. This is the latest stable
release.

The project published `v0.9.5` from tag commit `b703031a` with 66 assets. It
provides module artifacts for nginx.org 1.30.9 and 1.31.11 and the Ubuntu
security-pocket revisions `1.24.0-2ubuntu7.23` and `1.28.3-2ubuntu1.16`. It is
a compatibility-only maintenance release with no runtime source change. See
the [0.9.5 release notes](../releases/0.9.5-release-notes.md), the
[v0.9.5 plan](v0.9.5-compatibility-release-plan.md), and the
[post-publication verification](../evidence/0.9.5/post-publication/README.md).
Run `49450325467` supplied target evidence but failed metadata validation.
Final-metadata run `49526954560` and tag run `49571067397` passed at
`b703031a` with 48 release-blocking rows.

### Published Release Line 1.0.0-rc.1

**Status:** Release candidate. Published on 2026-12-04. Not a stable release.

The project publishes the 1.0.0-rc.1 release candidate as a prerelease. v0.9.4 was the current stable release at that time.

The 1.0.0-rc.1 candidate freezes the public contract against the published
v0.9.2 and v0.9.4 releases. It carries the release identity and packaging path
for a prerelease. Release qualification, the protected signing path, and the
approved candidate SHA are part of the publication record. The release notes are
[1.0.0-rc.1-release-notes.md](../releases/1.0.0-rc.1-release-notes.md).

### Published Release Line 0.9.3

**Status:** Stable release, published 2026-11-02. 0.9.2 was the previous
release (2026-10-08).

0.9.3 is a compatibility maintenance release. It makes the current nginx.org
stable and mainline releases supported and release blocking. It also adds
Ubuntu 24.04 and Ubuntu 26.04 native NGINX to the supported surface. It does
not change a directive, a default value, or a frozen contract. Use the v0.9.3 tag,
package assets, and checksums from the
[release](https://github.com/cnkang/nginx-markdown-for-agents/releases/tag/v0.9.3).
See the
[0.9.3 release notes](../releases/0.9.3-release-notes.md) and the
[compatibility support policy](../guides/COMPATIBILITY-SUPPORT-POLICY.md).

### Published Release Line 0.9.4

**Status:** Stable release. The release date is 2026-11-22. Superseded by v0.9.5 on 2026-12-15. v0.9.3 preceded
it on 2026-11-02. The 0.9.4 release provides matching module artifacts
for nginx.org 1.30.7 and 1.31.9 and the Ubuntu revisions in
[USN-9182-1](https://ubuntu.com/security/notices/USN-9182-1): Ubuntu 24.04
`1.24.0-2ubuntu7.21` and Ubuntu 26.04 `1.28.3-2ubuntu1.14`. Compatibility
verification is bound to the release commit and workflow run, including
build, load, and Markdown request checks. Use the v0.9.4 tag, package assets,
and checksums from the
[release](https://github.com/cnkang/nginx-markdown-for-agents/releases/tag/v0.9.4).
See the [0.9.4 release notes](../releases/0.9.4-release-notes.md) and the
[compatibility support policy](../guides/COMPATIBILITY-SUPPORT-POLICY.md).

### Published Release Line 0.9.2

**Status:** Stable release, published 2026-10-08. 0.9.1 was the previous
release (2026-07-29).
0.9.2 is the final pre-1.0 breaking release. The public configuration surface
shrank to 20 active directives. The command table dropped the seven highlighted
retired names, a subset of the removal inventory. The retired profile/conflict
FFI snapshots are gone. The bundled FFI ABI sits at version 3. See the removal
inventory in the [0.9.2 release notes](../releases/0.9.2-release-notes.md). Use
the v0.9.2 tag, package assets, and checksums from the release.

#### 0.9.2 (previous release)

- **OTel removal**: The experimental OTel directives and implementation are
  absent from the 0.9.2 production surface. ADR-0027 records conditions for a
  possible future redesign.
- **Metrics freeze**: The ten-family v1 contract replaces the production
  metrics endpoint (`requests_total`, `conversion_attempts_total`,
  `conversion_deliveries_total`, `conversion_duration_seconds`,
  `input_bytes_total`, `output_bytes_total`,
  `streaming_events_total`, `conversion_peak_memory_bytes`,
  `decompression_events_total`, `build_info`).
  This replaces the legacy multi-format, per-path, shadow, and debug families.
- **Directive convergence and ABI 3**: The release freezes 20 active directives
  and drops the seven removed names from the command table. The runtime
  dynconf subsystem and custom selectors are gone, and the bundled Rust/C FFI
  ABI moves to version 3.
- **Release-gates-check-092**: Additive on 091, adds public-surface drift
  check, version consistency gate (0.9.2), and reason-code registry
  completeness gate.
- **Reason-code registry normalization**: one declarative lowercase registry
  now drives Rust, C, logs, metrics, diagnostics, and generated projections.
  The project removed the former C-only uppercase mirror.
- **README consistency verification**: the release check confirmed that the
  English and Chinese READMEs agree on version, directives, and default values.

### Historical release records

The project keeps release-specific implementation recaps before the current
0.9.x line in the [release notes](../releases/) and [CHANGELOG](../../CHANGELOG.md).
This status document intentionally records the current release state and
verification posture rather than duplicating the historical project ledger.

### Repository Harness Updates

- `docs/harness/` is the public entrypoint for spec routing, risk packs, and
  harness checks.
- `tools/harness/check_harness_sync.py` and Make targets
  `make harness-check` / `make harness-check-full` provide executable
  validation instead of prose-only workflow rules.
- The project still supports optional local adapter inputs, but public
  repository validation no longer depends on private local assets being present.
- The harness now records short-lived execution memory in a user-local state
  carrier instead of tracked repository docs.

Earlier release-specific changes remain available in the linked release notes
and changelog. This current-status page deliberately omits those details.

This assessment rests on:

- Implementation of core features and runtime configurability
- Test coverage across unit, integration, E2E, and property-based tests
- Documentation suite covering installation, configuration, operations, and architecture
- CI/CD pipeline with automated builds and security scanning
- Shared-memory metrics aggregation across workers in the module implementation
- Further decomposition of the NGINX module into focused config wiring/core/handlers, request-state, payload buffering/replay, conversion/output, lifecycle, and metrics helper units
- Shared native-build helper logic for Rust/NGINX verification scripts, including aligned macOS deployment-target handling
- Delegated runtime validations now reuse an exported module-enabled `NGINX_BIN` only when it has a reusable runtime layout. Otherwise they fall back to self-building their own native NGINX runtime
- The GitHub Actions `runtime-regressions` job now retains the validated IMS runtime and reuses its `NGINX_BIN` for chunked and large-response checks. This avoids rebuilding native NGINX three times
- Canonical E2E coverage splits ownership across two directories. Compatibility wrapper scripts and suite entrypoints stay under `tools/e2e/`. Migrated fixtures, requests, and assertions live under `tools/e2e-harness/`. The `make test-e2e` target delegates to a focused proxy/TLS, chunked, and large-response suite instead of maintaining a second full inline runner. Native and not-yet-migrated scenarios stay in the inline runner until they move to `tools/e2e/`
- The Rust converter now keeps the public `ffi.rs` and `metadata.rs` entrypoints. It pushes ABI decoding, memory handling, export wiring, metadata traversal, and URL resolution into focused submodules
- `cargo-fuzz` targets and nightly fuzz workflow for parser, FFI, and security-validator paths
- A separate non-blocking Darwin/macOS smoke workflow validates native Rust build plus real-nginx runtime checks on GitHub-hosted macOS
- Release artifacts and installation tooling

## Implemented Features

### Rust Converter (`components/rust-converter/`)

- HTML parsing and HTML-to-Markdown conversion
- Output normalization and deterministic output behavior
- Charset detection and entity decoding
- YAML front matter generation
- Token estimation for LLM context management
- ETag generation for cache-aware responses
- FFI boundary with panic safety and memory management
- Security-oriented input sanitization (XSS, XXE, SSRF prevention)
- Enhanced element handling: form elements, embedded content, media elements, and image maps preserve meaningful content for AI agents
- Property-based tests for correctness and resilience
- Cooperative timeout mechanism
- `cargo-fuzz` targets for parser, FFI, and security-validator paths
- Internal FFI and metadata helper modules for a smaller public surface per file

### NGINX Module (`components/nginx-module/`)

- Directive parsing and configuration structure
- Content negotiation based on `Accept` header
- Response buffering and conversion decision flow
- Response header updates (`Content-Type`, `Vary`, `ETag`)
- HEAD request handling
- Conditional request support (If-None-Match)
- Range request bypass logic
- Fail-open / fail-closed strategy handling
- Error classification and logging
- Metrics collection and endpoint
- Shared-memory metrics aggregation across workers
- Automatic upstream decompression (gzip, brotli, deflate)
- Authentication-aware caching (Cache-Control: private)
- Variable-driven configuration support
- Bounded streaming preferred under `markdown_streaming auto` for every response that clears the eligibility gates
- Forwarded header trust control with `markdown_trusted_proxies` directive

## Test Coverage

The project includes tests at multiple levels:

### Rust Tests

- Unit tests for all core modules (converter, parser, security, and so on)
- Integration tests for FFI boundary and lifecycle management
- Property-based tests for invariants and edge cases
- Timeout and error handling tests
- YAML front matter and ETag generation tests
- Security tests for XSS, XXE, and SSRF prevention

Run with: `cargo test --all` or `make test-rust`

### NGINX Module Tests

- Unit tests for major components (30+ test targets)
- Standalone tests that do not require system NGINX
- Mock-based tests for filter chain behavior
- Configuration parsing and merge tests
- Header manipulation and cache-control tests
- Metrics collection and endpoint tests
- Shared metrics aggregation and latency-bucket formatting coverage

Run with: `make test-nginx-unit` or `make -C components/nginx-module/tests unit`

### Integration Tests

- NGINX runtime integration with real module loading
- End-to-end proxy chain validation with TLS backend
- Content negotiation and variant handling
- Compression and decompression flows
- Authentication and caching behavior
- Range-request bypass and shared metrics aggregation in the runtime integration script
- Delegated `If-Modified-Since`, chunked native smoke, and large-response native regression checks

Run with: `make test-nginx-integration` and `make test-e2e`

### CI/CD Pipeline

- Automated builds for multiple platforms (macOS, Linux)
- Security scanning with CodeQL plus fuzz-oriented validation coverage
- Release artifact generation and validation
- Docker image builds and testing

## Production Readiness

### Current State

The project includes:

- HTML-to-Markdown conversion with deterministic output
- Resource limits, timeouts, and configurable failure strategies
- ETag generation, conditional requests, and Vary header support
- Input sanitization and XSS/XXE/SSRF prevention
- Metrics endpoint, structured logging, and error classification
- Cross-worker shared metrics aggregation with averages and latency buckets
- Installation script, Docker examples, and configuration templates
- Documentation for installation, configuration, and operations

### Deployment Considerations

When deploying:

1. **Start incrementally**: Enable on one location or path first
2. **Monitor behavior**: Use the metrics endpoint to track conversions
3. **Set appropriate limits**: Configure `markdown_limits` (for example `conversion_memory=<size> conversion_timeout=<time>`)
4. **Choose failure mode**: Select `markdown_error_policy` based on requirements
5. **Test caching**: Verify cache behavior with your CDN or caching layer
6. **Review security**: Ensure authentication policies match your security model

See [DEPLOYMENT_EXAMPLES.md](../guides/DEPLOYMENT_EXAMPLES.md) for configuration patterns.

## Current Focus and Roadmap

### Published Release Line (0.9.x)

The 0.9.x line is the latest stable line. The current stable release is 0.9.4,
dated 2026-11-22. It is a compatibility maintenance release. It keeps the
0.9.2 contracts. 0.9.3 was the previous release (2026-11-02). The project
released v0.9.2 on 2026-10-08. The latest published release is the 1.0.0-rc.2
prerelease.

0.9.2 is a breaking surface-freeze release built on the 0.9.1
streaming-decompression and zero-copy foundation. It consolidates the
configuration surface to the 20-directive active contract. It removes profile
presets, dynconf, custom selectors, and per-path metrics. It freezes the
observability surface: ten v1 metric families, reason registry, and diagnostics
JSON v3. It advances the bundled FFI boundary to ABI 3 and ships the musl
dynamic-module build.

#### 0.9.1 (previous release)

The [0.9.1 release notes](../releases/0.9.1-release-notes.md) and the
[CHANGELOG](../../CHANGELOG.md) describe 0.9.1. They cover hybrid zero-copy
streaming, streaming decompression, the performance evidence gate, harness
rules 56-62, and FFI ABI v1.

#### 0.9.0 (previous breaking release)

Details for 0.9.0 (Config V2 directives, profile system, and the
0.8.x→0.9.0 migration mapping) are in the
[0.9.0 release notes](../releases/0.9.0-release-notes.md),
[MIGRATION-0.9.0.md](../guides/MIGRATION-0.9.0.md), and the
[CHANGELOG](../../CHANGELOG.md).

The [0.8.x release notes](../releases/) and the
[CHANGELOG](../../CHANGELOG.md) record historical architecture and patch
details.

### Near-Term
- Expand streaming rollout samples across mixed traffic profiles
- Increase automated evidence collection for release-gate checks
- Continue operator-facing diagnostics hardening for drift/degradation cases

### Future Exploration
- Additional Markdown flavors and output formats
- Expanded observability integrations beyond built-in shared metrics and the
  removed OTel tracing proposal

## Known Limitations

The following limitations appear in the documentation:

1. **Full-Buffer Default**: Unset and `off` select bounded full-buffer conversion, with
   `markdown_streaming off|auto|force`. `off` explicitly selects full-buffer
   conversion. A request that is not eligible for conversion bypasses conversion
   and passes through unchanged. A response that is eligible for conversion but
   cannot stream falls back to full-buffer, and a capability fallback does so
   regardless of policy.
2. **HTML Input**: Requires HTML input (uncompressed or automatically decompressed)
3. **Conversion Fidelity**: Some complex HTML structures may not convert perfectly to Markdown
4. **Performance Overhead**: Large documents incur conversion overhead (mitigated by caching)

These limitations are acceptable for current use cases. Future releases may
address them.

## Documentation Status

The project includes documentation covering:

### User Guides
- [BUILD_INSTRUCTIONS.md](../guides/BUILD_INSTRUCTIONS.md) - Building from source
- [INSTALLATION.md](../guides/INSTALLATION.md) - Installation and setup
- [CONFIGURATION.md](../guides/CONFIGURATION.md) - Configuration reference
- [DEPLOYMENT_EXAMPLES.md](../guides/DEPLOYMENT_EXAMPLES.md) - Production deployment patterns
- [OPERATIONS.md](../guides/OPERATIONS.md) - Operations and troubleshooting

### Architecture Documentation
- [SYSTEM_ARCHITECTURE.md](../architecture/SYSTEM_ARCHITECTURE.md) - System design overview
- [CONFIG_BEHAVIOR_MAP.md](../architecture/CONFIG_BEHAVIOR_MAP.md) - Directive behavior mapping
- [ADR/](../architecture/ADR/) - Architecture decision records

### Feature Documentation
- [DECOMPRESSION.md](../features/DECOMPRESSION.md)
- [CACHE_AWARE_RESPONSES.md](../features/CACHE_AWARE_RESPONSES.md)
- [CONTENT_NEGOTIATION.md](../features/CONTENT_NEGOTIATION.md)
- [COOPERATIVE_TIMEOUT.md](../features/COOPERATIVE_TIMEOUT.md)
- [TOKEN_ESTIMATOR.md](../features/TOKEN_ESTIMATOR.md)
- [YAML_FRONT_MATTER.md](../features/YAML_FRONT_MATTER.md)
- [SECURITY_MODEL.md](../features/SECURITY_MODEL.md)
- Additional features under [docs/features/](../features/)

### Testing Documentation
- [Testing README](../testing/README.md) - Test suite overview
- Test execution guides for unit, integration, and E2E tests
- Performance testing references

### Project Documentation
- [README.md](../../README.md) - Project overview (English)
- [README_zh-CN.md](../../README_zh-CN.md) - Project overview (Simplified Chinese)
- [CHANGELOG.md](../../CHANGELOG.md) - Version history
- [CONTRIBUTING.md](../../CONTRIBUTING.md) - Contribution guidelines
- This status document

## Verification and Testing

### Quick Verification

To verify the current state of the project:

```bash
# Clone and build
git clone https://github.com/cnkang/nginx-markdown-for-agents.git
cd nginx-markdown-for-agents
make test

# Run comprehensive tests
make test-rust              # Rust converter tests
make test-nginx-unit        # NGINX module unit tests
make test-nginx-integration # Integration tests (requires nginx)
make test-e2e               # End-to-end tests (requires nginx)
make test-rust-fuzz-smoke   # Short fuzz smoke checks (requires nightly + cargo-fuzz)
```

### Continuous Integration

The project uses GitHub Actions for automated testing:

- **CI Workflow**: Builds and tests on multiple platforms
- **Security Scanning**: CodeQL and nightly fuzz validation coverage
- **Release Automation**: Automated artifact generation and publishing

View the latest CI status: [GitHub Actions](https://github.com/cnkang/nginx-markdown-for-agents/actions)

## Platform Support

### Supported Platforms
- macOS (Apple Silicon and Intel)
- Linux (x86_64 and aarch64)
- NGINX 1.24.0 and later
- Rust 1.98.1 is the repository's pinned build toolchain. Rust 1.98 is the
  public source-build MSRV

### Docker Support
- Official NGINX base images
- Source build examples
- Installation script integration

See `examples/docker/` for Docker build examples.

<!-- BEGIN:release-matrix:status-matrix -->

## Release Matrix Summary

### Tier Distribution

| Tier | Count |
|------|-------|
| supported | 56 |
| experimental | 1 |
| best-effort | 2 |

### Release-Blocking Entries

| Entry | Workflow |
|-------|----------|
| 1.24.0 linux glibc arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.24.0 linux glibc amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.24.0 linux musl arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.24.0 linux musl amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.26.3 linux glibc arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.26.3 linux glibc amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.26.3 linux musl arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.26.3 linux musl amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.28.3 linux glibc arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.28.3 linux glibc amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.28.3 linux musl arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.28.3 linux musl amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.30.7 linux glibc arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.30.7 linux glibc amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.30.7 linux musl arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.30.7 linux musl amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.30.8 linux glibc arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.30.8 linux glibc amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.30.8 linux musl arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.30.8 linux musl amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.30.9 linux glibc arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.30.9 linux glibc amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.30.9 linux musl arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.30.9 linux musl amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.31.9 linux glibc arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.31.9 linux glibc amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.31.9 linux musl arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.31.9 linux musl amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.31.10 linux glibc arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.31.10 linux glibc amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.31.10 linux musl arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.31.10 linux musl amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.31.11 linux glibc arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.31.11 linux glibc amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.31.11 linux musl arm64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.31.11 linux musl amd64 dynamic-module | `.github/workflows/release-packages.yml` |
| 1.24.0 almalinux9 glibc amd64 rpm-package | `.github/workflows/release-packages.yml` |
| 1.24.0 almalinux9 glibc arm64 rpm-package | `.github/workflows/release-packages.yml` |
| 1.24.0 debian12 glibc amd64 deb-package | `.github/workflows/release-packages.yml` |
| 1.24.0 debian12 glibc arm64 deb-package | `.github/workflows/release-packages.yml` |
| 1.24.0 ubuntu-24.04 glibc amd64 deb-package | `.github/workflows/release-packages.yml` |
| 1.24.0 ubuntu-24.04 glibc arm64 deb-package | `.github/workflows/release-packages.yml` |
| 1.26.3 almalinux9 glibc amd64 rpm-package | `.github/workflows/release-packages.yml` |
| 1.26.3 almalinux9 glibc arm64 rpm-package | `.github/workflows/release-packages.yml` |
| 1.26.3 alpine3.20 musl amd64 docker-image | `.github/workflows/official-nginx-docker.yml` |
| 1.26.3 alpine3.20 musl arm64 docker-image | `.github/workflows/official-nginx-docker.yml` |
| 1.26.3 debian12 glibc amd64 deb-package | `.github/workflows/release-packages.yml` |
| 1.26.3 debian12 glibc amd64 docker-image | `.github/workflows/official-nginx-docker.yml` |
| 1.26.3 debian12 glibc arm64 deb-package | `.github/workflows/release-packages.yml` |
| 1.26.3 debian12 glibc arm64 docker-image | `.github/workflows/official-nginx-docker.yml` |
| 1.28.3 almalinux9 glibc amd64 rpm-package | `.github/workflows/release-packages.yml` |
| 1.28.3 almalinux9 glibc arm64 rpm-package | `.github/workflows/release-packages.yml` |
| 1.28.3 debian12 glibc amd64 deb-package | `.github/workflows/release-packages.yml` |
| 1.28.3 debian12 glibc arm64 deb-package | `.github/workflows/release-packages.yml` |
| 1.28.3 ubuntu-26.04 glibc amd64 deb-package | `.github/workflows/release-packages.yml` |
| 1.28.3 ubuntu-26.04 glibc arm64 deb-package | `.github/workflows/release-packages.yml` |
<!-- END:release-matrix:status-matrix -->

## Summary

**NGINX Markdown for Agents** has v0.9.4 as its latest published release on the
0.9.x line. The release date is 2026-11-22. 0.9.3 was the previous stable release. The project
provides
HTML-to-Markdown conversion through NGINX content negotiation with a
bounded full-buffer default, explicit streaming opt-in, bounded-memory
processing, and a repo-owned validation harness. Release readiness remains tied
to the current release matrix and the evidence-producing gates described in
the active release documentation.

### Key Components
- Core feature implementation
- Test coverage (unit, integration, E2E, property-based)
- Documentation for users, operators, and developers
- Deployment tooling and examples
- CI/CD pipeline with security scanning
- Multi-platform support (macOS, Linux, Docker)

### Current State
The team has implemented and tested the core feature set. Publication requires
the merged SHA to pass the performance-baseline check,
SonarCloud scan, and full release gates. Local verification alone does not
prove that release assets exist. The focus is on operational validation,
performance optimization, and community feedback integration.
### Getting Started
- **Evaluate**: Read the [README](../../README.md) and [DEPLOYMENT_EXAMPLES](../guides/DEPLOYMENT_EXAMPLES.md)
- **Install**: Follow the [INSTALLATION](../guides/INSTALLATION.md) guide
- **Configure**: Use the [CONFIGURATION](../guides/CONFIGURATION.md) reference
- **Operate**: Consult the [OPERATIONS](../guides/OPERATIONS.md) guide
- **Contribute**: See [CONTRIBUTING](../../CONTRIBUTING.md) for guidelines

For questions, issues, or feature requests, use the [GitHub issue tracker](https://github.com/cnkang/nginx-markdown-for-agents/issues).

## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0.0-rc.1 | 2026-12-01 | Hermes | Recorded the Week 2 final closeout: authenticated install digests, Gate 3 verifier mount, target qualification and promotion, and effective matrix updates |
| 1.0.0-rc.1 | 2026-11-25 | Hermes | Recorded the candidate identity, the release-time validator changes, and the repository settings evidence |
| 1.0.0-rc.1 | 2026-11-23 | Kang | Added the cross-release compatibility contract gate, its frozen v0.9.2 and v0.9.4 anchors, and the prerelease package version mapping |
| 0.9.4 | 2026-11-22 | Codex | Recorded v0.9.4 release status and synchronized release documentation |
| 0.9.4 | 2026-11-20 | Codex | Prepared an unpublished compatibility candidate; evidence remains pending |
| 0.9.3 | 2026-11-02 | Hermes | Wrote the published release state for 2026-11-02 |
| 0.9.3 | 2026-10-31 | Codex | Made the pending publication status explicit |
| 0.9.2 | 2026-10-08 | Hermes | Unified the release date to 2026-10-08 and the published release status, and refreshed the support-matrix counts |
| 0.9.2 | 2026-10-03 | Codex | Align documentation with current implementation and release publication state |
| 0.9.2 | 2026-10-02 | Hermes | Release finalization: the release date corrected to the finalization day; the tag had never been pushed, so the date was still that of an abandoned first attempt |
| 0.9.2 | 2026-09-30 | Kang | Release finalization: status line, release-line headings, and current-state wording flipped to the published v0.9.2 release |
| 0.9.2 | 2026-09-23 | Hermes | Updated status: publication pending; no release date is set |
| 0.9.2 | 2026-09-21 | Hermes | Language review: confirmed passive-voice and semicolon findings rewritten in the active voice |
| 0.9.2 | 2026-09-19 | Kang | Release-state wording prepared across the status page for the v0.9.2 candidate |
| 0.9.2 | 2026-08-24 | Kang | Trimmed historical release recaps and kept the active status page linked to release notes and the changelog |
| 0.9.2 | 2026-08-15 | Kang | Split E2E coverage ownership between tools/e2e/ entrypoints and tools/e2e-harness/ migrated scenarios |
| 0.9.2 | 2026-08-08 | Kang | Fixed summary release line to 0.9.2; removed OTel and per-path metrics from current capabilities |
| 0.9.1 | 2026-07-13 | Kang | Align legacy directive references with 0.9.0 Config V2 implementation (markdown_limits, markdown_error_policy, markdown_accept, markdown_cache_validation; retire markdown_large_body_threshold) |
| 0.8.3 | 2026-06-26 | Kang | 0.8.3 closeout: streaming state machine fixes, ExitMany batch unwind, decompression buffer memory safety, snapshot capacity, FFI Box::into_raw fix, full release gate validation |
| 0.8.2 | 2026-06-23 | Kang | 0.8.2 release: streaming decompression hardening, implied-closure correctness, FFI panic safety, decompression budget enforcement, security scan scoping, release-line documentation closeout |
| 0.8.0 | 2026-06-16 | Kang | Version bump to 0.8.0; true streaming contract, fallback state machine, streaming observability, streaming security enforcement, release matrix source of truth, streaming config directives |
| 0.7.0 | 2026-06-03 | Kang | Version bump to 0.7.0; add Rust-first architecture, decompression budget, diagnostics, dynconf dry-run, DEB/RPM, K8s, FFI ABI verification, CI supply-chain hardening |
| 0.6.3 | 2026-05-13 | Kang | Version bump to 0.6.3 for release |
| 0.6.2 | 2026-05-08 | Kang | Unified version narrative to 0.6.2 current release line |
| 0.5.0 | 2026-04-21 | docs-standardization | Added update tracking section |
