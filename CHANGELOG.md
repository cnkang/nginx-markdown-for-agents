# Changelog

This file documents all notable changes to the project.

This file follows the [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0-rc.4] - Unreleased

### Fixed

- Return the configured error response on pre-commit rejection. Abort a
  committed stream on limit exhaustion so clients can detect an incomplete
  transfer. Buffer close-delimited conversions to preserve error reporting.
- Drain retained Brotli decoder output during streaming conversion. Previously
  a successful HTTP response could end before the Markdown body was complete.
  See the [mitigation and release notes](docs/releases/1.0.0-rc.4-release-notes.md).

## [1.0.0-rc.3] - 2026-12-15

### Added

- Candidate artifacts for NGINX stable 1.30.9 and mainline 1.31.11 on glibc
  and musl, amd64 and arm64, with CI compatibility evidence.
- Candidate-bound observation tooling that asserts the candidate SHA.
- Module overhead, mixed-traffic, and slow-client performance scenarios.
- Ten-target operator lifecycle runner.

### Fixed

- Pin the NGINX 1.30.9 and 1.31.11 source checksums.
- Refresh the Ubuntu 24.04 and 26.04 native targets to the security-pocket
  source revisions.

## [1.0.0-rc.2] - 2026-12-14

### Fixed

- Update blake3 to 1.8.9 and brotli-decompressor to 6.4.1.
- Pass release metadata to the installer resolver through files. Large
  release manifests can exceed the process environment limit.
- Check the package payload and the module loaded by NGINX during lifecycle
  qualification.
- Bind each artifact SBOM and each architecture's Rust dependency inventory
  to the release manifest and candidate SHA.

## [1.0.0-rc.1] - 2026-12-04

First release candidate for the 1.0 line. The candidate freezes the public
contract against the published 0.9.2 and 0.9.4 releases and adds the release
identity and packaging path for a prerelease.

### Added

- The `make compatibility-contract-check` gate compares a candidate against
  frozen manifests of published releases. It reads directives, metrics,
  reason codes, diagnostics, the HTTP contract, packaging, and the FFI ABI.
  A missing anchor, a digest mismatch, or an unparseable source fails the
  gate. A documented delta list records every accepted historical change.
- Negative fixtures under `tools/compatibility/tests/` edit one contract
  input at a time in an isolated worktree. One fixture edits the
  implementation and the current inventory together, and the gate still
  fails.
- `packaging/scripts/release_version.py` maps one SemVer release identity onto
  the Debian and RPM package versions. The mapping keeps a prerelease below
  its final release in both families.

### Changed

- The release identity is `1.0.0-rc.1`. The package manifest, the Helm chart,
  the Makefile defaults, and the release workflow carry the same value.
- The C module reports `1.0.0-rc.1` in diagnostics `product_version` and the
  `nginx_markdown_build_info` metric. The previous hardcoded value was `0.9.2`.
- Release-time validators accept a SemVer prerelease identity. Schema
  artifacts use numeric version 1.0.0, and schema tools reject prerelease
  arguments. Qualification records and reason-code artifacts use the candidate
  identity.
- The Ubuntu-native package job maps the release identity before it builds
  package metadata. The package therefore keeps Debian ordering for a
  prerelease.

## [0.9.4] - 2026-11-22

Compatibility maintenance release for current NGINX builds and Ubuntu
package revisions. The release preserves the 20 active directives and their
defaults, HTTP representation, metrics and diagnostics, reason codes, and
FFI ABI version 3.

### Changed

- nginx.org targets include stable 1.30.7 and mainline 1.31.9 on amd64 and
  arm64 with glibc and musl. Ubuntu-native targets include Ubuntu 24.04 LTS
  `1.24.0-2ubuntu7.21` and Ubuntu 26.04 LTS `1.28.3-2ubuntu1.14` on both
  architectures.
- This change adds the 1.31.9 source SHA-256 after signature verification with
  an NGINX project developer key. It also re-verifies the existing 1.30.7
  checksum.
- The Rust E2E harness now runs all eight error-handling cases. The existing
  shell command delegates to the harness.
- The Rust E2E harness also checks configuration merge, large responses,
  and streaming failure and cache behavior.
- The module benchmark gate now evaluates thresholds in Rust and keeps the
  existing Python command and verdict report.

## [0.9.3] - 2026-11-02

Compatibility maintenance release. 0.9.3 makes the current nginx.org stable and
mainline releases supported and release blocking. It adds Ubuntu 24.04 and
Ubuntu 26.04 native NGINX to the supported surface. It adds an evidence-gated
promotion path. A version can become supported only with recorded build, load,
and request evidence.

0.9.3 is not a breaking release. The 20 active directives and their defaults do
not change. The HTTP representation, the metrics and diagnostics contracts, the
reason-code registry, and the FFI ABI version 3 also do not change.

### Added

- Ubuntu-native module build for Ubuntu 24.04 LTS and Ubuntu 26.04 LTS, on
  amd64 and arm64. The build uses the Canonical source package, the
  `nginx -V` configure arguments, and the distribution ABI.
- `nginx-module-markdown-for-agents-ubuntu` DEB package. It depends on
  `nginx-abi-<version>-<n>`, so an ABI-changing security update cannot leave
  the module loaded against an incompatible binary.
- `packaging/scripts/build-ubuntu-native-module.sh` and
  `packaging/scripts/verify-ubuntu-native-module.sh`.
- `tools/release/matrix/promote_matrix.py`, an evidence-gated promotion tool.
- `tools/release/matrix/validate_compatibility_evidence.py` and
  `make compatibility-evidence-check`.
- `docs/guides/COMPATIBILITY-SUPPORT-POLICY.md`,
  `docs/guides/UBUNTU-LTS-NGINX-COMPATIBILITY.md`, and
  `docs/guides/UPGRADE-TO-0.9.3.md`.
- A package-name pattern in the release manifest generator for the
  Ubuntu-native DEB, with the suite and package revision in the name.
- CI compatibility evidence producers in the release workflow. The
  `nginx-org-evidence` job verifies each shipped module on the nginx.org
  binary. The debian12 and almalinux9 `smoke-test` legs cover the nginx.org
  package rows, and `official-nginx-docker.yml` covers the container rows.
  Each record names the candidate commit and the run.
- `tools/release/matrix/stage_compatibility_evidence.py`, which stages the
  run's `compat-evidence-*` artifacts for the release gate.
- A `container-registry` evidence source kind and
  `tools/release/matrix/record_container_evidence.py`. A container record
  names the pinned base image digest and the built image ID.
- A `require_blocking` input for a manual `release-packages.yml` dispatch.
- `tools/ci/retry_transient.sh`, which retries a network or registry command
  up to three times, and only after a transient failure.

### Changed

- The release supports nginx.org 1.30.6 (stable) and 1.31.8 (mainline) as
  release-blocking targets for glibc and musl on amd64 and arm64. A build,
  load, and request record backs each of the eight rows.
- The release supports Ubuntu 24.04 and Ubuntu 26.04 on amd64 and arm64 as
  release-blocking targets. Each row records the package revision, the ABI
  provide, and the decoder it linked.
- Superseded patches 1.30.4, 1.30.5, 1.31.6, and 1.31.7 keep their rows and
  their published assets. They are best-effort and no longer release
  blocking. A demotion makes no verification claim.
- The auto-update policy rejects a discovered version that is release
  blocking.
- `packaging/matrix.yaml` points at the canonical release matrix instead of
  listing its own version set.
- The nFPM checksum table contains the `linux-arm64` binary.
- The Rust decompression crates moved to `brotli` 9.1.1 and
  `brotli-decompressor` 6.2.0. `THIRD-PARTY-NOTICES` records both versions.
- The release gate validates only the CI evidence records of its own run,
  with `--require-ci`, `--candidate-sha` and `--workflow-run-url`. It no longer
  reads the checked-in local records.
- `official-docker-release-gate` runs before `release-gate`, because the
  release gate reads its container records. `publish` still waits for both.
- `official-nginx-docker.yml` builds with `docker buildx build` instead of
  `docker/build-push-action`, so its registry fetches can retry. The build no
  longer uses the GitHub Actions layer cache.

### Fixed

- `packaging/checksums.sha256` contains the SHA-256 values for
  `nginx-1.30.6` and `nginx-1.31.8`. The maintainer checked both values against
  the nginx.org signing key.
- `docs/guides/PACKAGE_COMPATIBILITY.md` now states that NGINX rejects an
  incompatible module at the binary compatibility signature, not at a version
  string comparison.
- `promote_matrix.py` keeps its sidecar lock file. Removing the file after the
  unlock let a waiter and a newcomer lock different inodes, so two promotions
  could enter the critical section at once and one could be lost. The tool also
  skips the lock for `--check` and `--dry-run`. A read-only checkout can report
  matrix state.
- `promote_matrix.py` no longer marks a demoted row `verified`. A demotion is
  a support decision, and the evidence gate rejects a verified row that no
  record covers.
- `evidence_contract.py` rejects an Ubuntu row with no provenance reference. A
  row flagged verified with no pinned package revision no longer passes as
  covered evidence. The `ubuntu:<suite>` placeholder now has to match the
  row's own suite.
- The Ubuntu-native build embeds the release build identity instead of the
  development default, requires a dynamic Brotli decoder, and records the
  linked `libbrotli1` version. A missing decoder now fails the build.
- The Ubuntu package step compares the full `libbrotli1` version, including any
  epoch, before it writes the dependency floor.
- `docs/guides/UBUNTU-LTS-NGINX-COMPATIBILITY.md` tells a reader who installed
  the module by hand to remove the manual `load_module` line before installing
  the DEB and before the security-update recovery. It also states what package
  removal cleans up.

## [0.9.2] - 2026-10-08

Maintenance and hardening release. This release fixes diagnostics and
reason-code mapping gaps. It records the removal and historical disposition of
the experimental OTel surface. It removes the runtime dynconf subsystem. For
release integrity, it establishes a public surface source metadata and ABI
drift gate.

### Breaking Changes

0.9.2 is the breaking release before 1.0. The release reduces the
configuration surface to 20 active directives. The five names removed by the
0.9.2 convergence are no longer registered. NGINX reports its standard
`unknown directive` error for them. Names removed in earlier releases fail
the same way. See
[docs/guides/0.9.2-breaking-changes.md](docs/guides/0.9.2-breaking-changes.md)
for the complete reference. See
[docs/guides/MIGRATION-0.9.2.md](docs/guides/MIGRATION-0.9.2.md) for
before/after examples.

- **Directive removals (43 total).** The
  release deletes 19 reject-only migration stubs. NGINX now reports the
  standard `unknown directive` error instead of a migration hint. The release
  removes 14 active directives:
  `markdown_profile`, `markdown_metrics_format`, `markdown_metrics_per_path`,
  `markdown_metrics_per_path_cardinality`, `markdown_buffer_chunked`,
  `markdown_streaming_shadow`, `markdown_streaming_zero_copy`,
  `markdown_llm_provider`, `markdown_chars_per_token`,
  `markdown_stream_types`, `markdown_stream_threshold`,
  `markdown_diagnostics_allow`, `markdown_otel`, and
  `markdown_otel_endpoint`.

  The release also removes the five convergence names:
  `markdown_dynamic_config`, `markdown_dynamic_config_path`,
  `markdown_dynconf_dry_run`, `markdown_prune_selectors`, and
  `markdown_prune_protection_selectors`.

  The release folds 5 standalone limit directives into `markdown_limits`:
  `markdown_stream_precommit_buffer`, `markdown_stream_flush_min`,
  `markdown_parse_timeout`, `markdown_parser_budget`, and
  `markdown_decompress_max_size`. `markdown_stream_flush_min` has no
  replacement. Four directives map to `markdown_limits`. Use downstream
  buffering for the removed flush directive. The seven names highlighted in
  the upgrade guide (the five convergence names plus `markdown_profile` and
  `markdown_streaming_zero_copy`) are a subset of this inventory. Use
  key=value syntax for
  `streaming_buffer=`,
  `parser_timeout=`, `parser_budget=`, and `decompressed_size=`.
- **Rust API removals: LLM adapter and the incremental API.** The release
  deletes the `llm_adapter` module and its provider abstraction, so token
  estimation uses the fixed built-in ratio instead of a per-provider table.
  The release also deletes the `incremental` feature and the whole
  `IncrementalConverter` surface. This removes the Rust type, the
  `markdown_incremental_new`, `markdown_incremental_feed`,
  `markdown_incremental_finalize`, and `markdown_incremental_free` FFI exports,
  and the `markdown_large_body_threshold` routing directive. The `streaming`
  feature is now the only processing-path feature. Its default feature list no
  longer contains `incremental`.
- **FFI/ABI break.** The bundled Rust/C boundary moves from ABI version 1 to
  ABI version 3. `MarkdownOptions` shrank from 128 to 96 bytes with the removal
  of the custom-selector and LLM-provider fields. The release removes
  `FFIDynconfResult` and its three exports. The export set is 38 symbols.
  The module validates the full four-part ABI handshake at preconfiguration.
  A mismatched pair refuses to start. Rebuild any external FFI consumer against
  the 0.9.2 header.
- **Profile presets removed.** The release removes `balanced`, `strict_cache`,
  and `streaming_first`. Use explicit directives to configure limits.
- **OTel subsystem removed.** The experimental `markdown_otel` /
  `markdown_otel_endpoint` surface and OTel metrics/spans/export paths are
  gone. Use NGINX's native OTel module.
- **Reject status follows the error policy.** The module selects the reject
  response through `markdown_error_policy`. `fail_closed` rejects with the
  internal default status, and `status <429|503>` stores that code in the
  effective configuration. No separate reject-action symbol exists in 0.9.2.
- **Token estimation uses one effective ratio.** The clamped
  characters-per-token value feeds both the header estimate and the body
  estimate. A configured ratio outside the accepted range cannot skew one path
  relative to the other.
- After 0.9.2, all 1.x releases maintain backward compatibility for a
  minimum of 24 months.
- **Runtime configuration removed.** Move dynamic settings to static directives
  and apply them with `nginx -t` and a controlled reload or restart. See
  [static configuration migration](docs/guides/MIGRATION-0.9.2.md#static-configuration-migration).
  The streaming-buffer default is 2 MiB. Set
  `markdown_limits streaming_buffer=256k` to retain the old bound.
- **Content-Encoding policy.** Malformed, unknown, and excessively deep
  encoding chains follow `markdown_error_policy`. Only `pass` forwards the
  original response. The supported `deflate` coding accepts the zlib-wrapped
  RFC 1950 format and raw RFC 1951 deflate as a compatibility fallback for
  legacy servers. All three decode paths
  (streaming, full-buffer, and the Rust chain decoder) apply the same
  sniffing decision: a valid zlib header selects zlib-wrapped, otherwise
  raw.
- **Diagnostics JSON schema v3.** The endpoint declares `schema_version: 3`.
  Migrate consumers to the static `configuration` and `runtime` sections.
  The dynconf object and `masked_keys` no longer exist. See the migration guide.

### Fixed

- Streaming fail-open continuations now reuse bounded retained storage.
  `streaming_buffer` limits payload copies and metadata, including durable
  control buffers. Copies remain valid until downstream consumes their memory
  and file ranges. Budget failures reject new input before consuming it.
- Release installation rejects unsuccessful GPG verification even when the
  status output also contains a matching `VALIDSIG` fingerprint.
- Brotli capability detection honors NGINX compiler and linker search paths.
  The probe disables debug output to avoid macOS `dsymutil` errors on
  `/dev/null`. Module builds retain their configured debug flags.
- The module now suppresses upstream response trailers after an
  HTML-to-Markdown representation change. HTTP/2/3 and chunked encodings emit
  the independent `headers_out.trailers` list without an HTTP/1.1 `Trailer`
  declaration. Invalidating only the declaration thus left actual trailers,
  such as Content-Digest and Repr-Digest, propagating with the Markdown body.
  All conversion paths (full-buffer, streaming, 304, HEAD) now clear the
  trailer list (`ngx_http_markdown_clear_trailers`).
- DEB/RPM packages now require the EXACT NGINX version that builds them. The
  `preinstall.sh` script rejects any full-version difference as fatal, including
  a patch release. The DEB dependency metadata keeps the pinned version
  installable across distro revisions. It refuses any next-patch NGINX upgrade
  (`nginx (>= X.Y.Z)` plus `nginx (<< X.Y.Z+1)`). The RPM dependency enforces
  the pin through an epoch-flexible floor (`nginx >= X.Y.Z`) plus the
  install-time exact-version guard. The project no longer makes the misleading
  "--with-compat same-minor compatibility" claim. NGINX's dynamic module loader
  rejects a version mismatch before signature checks. The previous branch-scoped
  tolerance produced packages that installed but failed to load.
- DEB enablement for nginx.org builds now uses a main-context `load_module`
  directive. The previous guidance told users to symlink into
  `/etc/nginx/modules-enabled/`, which the nginx.org default `nginx.conf` never
  includes. The module was silently never loaded. The install smoke test now
  verifies real module loadability (`load_module` + `markdown_filter on` +
  `nginx -t`). `preremove.sh` only removes a symlink whose target is exactly
  this module's config file. It never deletes operator-owned regular files.
- Diagnostics `reason_to_code` mapping was missing `bypass_no_transform`
  entry. The diagnostics endpoint now returns the complete mapping.
- C reason code constants were missing the decompression error series
  (codes 4–11). All 25 reason code constants are now synchronized between
  Rust and C.
- Every surface publishes reason codes in lowercase_snake_case. The
  decision-reason helper now matches the registry (`converted`), completing
  the lowercase renaming.
- Decompression (deflate): the full-buffer decoder replays a zlib-wrapped RFC
  1950 format error as raw RFC 1951 from the start. The streaming decoder
  instead commits to the framing implied by the first two bytes. For a
  misclassified stream, it fails with a decompression error that follows the
  configured `markdown_error_policy`. Only the pass policy forwards the
  original response.
  Streaming cannot replay committed bytes. The divergence is deliberate, and
  tests pin it on both paths.
- Prometheus `nginx_markdown_streaming_events_total{transition="fallback"}`
  now reports `reason="precommit_html_error"` (matching the logged reason at
  the fallback decision) instead of the incorrect
  `reason="bypass_no_transform"`. Operators must update dashboards that use
  the previous label value.
- Converted responses no longer carry the source HTML `Last-Modified` as a
  weak validator. The Markdown-derived strong ETag is the sole validator.
  The module strips the upstream `Last-Modified`, `Trailer`, and
  representation-digest headers (`Content-MD5`, `Digest`, `Content-Digest`,
  `Repr-Digest`, upstream `X-Markdown-Tokens`) from 200/streaming/full-buffer
  responses. It no longer restores the source mtime for 304 responses.
  Conditional requests (`ims_only`) still accept `If-Modified-Since` for
  eligibility decisions.
  The response validator surface is what changed.
- HEAD requests now describe the Markdown representation a GET would
  select: the module rewrites the upstream headers to
  `Content-Type: text/markdown; charset=utf-8` with `Vary: Accept` and
  strips source-HTML metadata (`Content-Encoding`, `Last-Modified`,
  `Accept-Ranges`, digest headers, `Trailer`). The module does not fabricate
  body-derived fields (`Content-Length`, `ETag`) because a proxied HEAD
  carries no body. An empty-input ETag or `Content-Length: 0` would contradict
  the GET representation of the same URL (Rust contract scenarios 07/08).
  This supersedes the previous fail-open behavior that forwarded the upstream
  HTML headers unchanged.

### Added

- Rust source-build baseline raised to 1.98.1 (MSRV 1.98). Repository, CI, and
  release builds pin the exact toolchain through `rust-toolchain.toml`. Source
  builders must run `rustup toolchain install 1.98.1`. Prebuilt module users do
  not need Rust.
- OTel removal is explicit: the experimental module directives, metrics,
  spans, and export paths are not built into 0.9.2. The historical ownership
  sketch remains in ADR-0006 for traceability. Use NGINX's native OTel module
  for tracing.
- Public surface inventory and source metadata/ABI drift detection gate
  checks FFI exports, configuration directive metadata, static configuration schemas,
  metric declarations, and reason codes against the declared inventory. The
  gate reads source metadata. Unit, integration, and E2E suites verify runtime
  behavior.
- Release gates 0.9.2 (`make release-gates-check-092`) use one current
  candidate-bound blocking contract. Focused 0.7.0/0.8.0 compatibility checks
  remain as regression inputs. The obsolete 0.9.0/0.9.1 wrapper chain is gone.
- Harness and docs gates close four drift gaps. The scratch-file detector reads
  Git path output as NUL-delimited bytes. Thus, a non-UTF-8 tracked name no
  longer aborts the scan. A malformed allowlist entry now fails the check
  instead of silently dropping its exemption. The Document Updates ordering
  check covers every table in the section. A second table can no longer carry
  any row order.
  The notices checker validates direct `[dev-dependencies]` crates against the
  resolved lock versions, and the notices file lists those crates.

### Removed

- The Rust `llm_adapter` module and the `incremental` feature are gone, along
  with the `IncrementalConverter` type, its four FFI exports, and the
  `markdown_large_body_threshold` routing directive. Token estimation keeps a
  fixed built-in ratio, and `streaming` is the only processing-path feature.
- The project removed the standalone C/Rust streaming decision-state model and
  its duplicate tests. Runtime streaming behavior now uses the minimal phase and
  terminal latches required for backpressure and request lifetime.
- The project retired the generic 0.5.0 release validator, the 0.9.0/0.9.1
  release-chain wrappers, and duplicate fail-open/streaming E2E wrappers after
  moving their valuable invariants into current feature-oriented gates.
- The orphan Brotli `.br` payloads under `tests/corpus/brotli/` are no longer
  committed. No test or script consumed them, and the committed generator
  reproduces the same bytes on demand.

## [0.9.1] - 2026-07-29

Final pre-v1.0 baseline-consolidation and compatibility-reset release. In
addition to performance readiness and release evidence, this release closes
toolchain and public-contract debt before the v1.0 compatibility freeze.

The project released v0.9.0 intending it to be the last breaking release
before v1.0. The project deliberately extended the freeze through v0.9.1.
The project had not shipped v1.0, and adoption remained limited. Another
reason for the extension was the final toolchain, dependency, configuration,
and ABI audit. It found cleanup worth completing before the long-lived
contract begins.

### Breaking Changes

- **Rust source-build baseline raised from 1.91 to 1.97.** All first-party
  crates now declare MSRV 1.97 and repository/CI/release builds use exact Rust
  1.97.1. Source builders must update their toolchain (for rustup users,
  `rustup toolchain install 1.97.1`). Prebuilt module users do not need Rust.
  their runtime compatibility remains governed by the published NGINX,
  OS/libc, architecture, and exact dynamic-module compatibility matrix.
- **Streaming configuration consolidated.** `markdown_streaming off|auto|force`
  is the sole public processing-path selector. The active contract omits
  `markdown_streaming_engine`. Configurations that use it fail `nginx -t` with
  exact mappings:
  `off` to `markdown_streaming off`, `auto` to `markdown_streaming auto`, and
  `on` to `markdown_streaming force`. The Helm value moves from
  `markdown.streaming.engine` to `markdown.streaming.mode`. Diagnostics expose
  the selector as `streaming_config.policy` and its origin as
  `streaming_config.policy_source`. The current contract removes the old
  engine-named keys.
- **Non-semantic flavors removed.** `markdown_flavor mdx` and `org-mode` now
  fail `nginx -t` with a `commonmark`/`gfm` migration hint. They were
  experimental selectors that never produced distinct output formats.
- **Bundled Rust/C FFI baseline reset to ABI 1.** The internal coordinated
  boundary removes the duplicate streaming engine byte and the unimplemented
  flavor discriminants. It also removes the reserved `FFIConditionalResult`
  shape and its superseded conditional helper, along with the superseded simple
  base-URL builder. It removes 15 exports with no production C consumer. The
  removed set covers dead decision/error-policy wrappers, standalone URL
  checks, Rust diagnostics accessors, redundant init helpers, NULL-only
  constructors, and duplicate streaming finish/free/reason paths. Production
  constructors use the
  `_new_with_code` variants so failures remain classifiable.
  NGINX now validates `markdown_abi_version()` during preconfiguration and
  refuses startup if the linked Rust archive and generated C header disagree.
  The converter ABI remains an internal boundary of the bundled module, not a
  standalone third-party SDK contract.
- **Incomplete OTel controls now fail closed at configuration time.**
  `markdown_otel_tracing`, `markdown_otel_metrics`,
  `markdown_otel_service_name`, `markdown_otel_span_buffer_size`, and
  `markdown_otel_export_timeout` are reject-only because their duplicate or
  unimplemented values had no distinct production effect. The experimental
  tracing surface is `markdown_otel` plus `markdown_otel_endpoint`.
- **Trusted proxy ownership is explicit.** The parser accepts
  `markdown_trusted_proxies` only in `http`. `server` and `location` contexts
  fail `nginx -t`
  instead of creating a Rust-owned handle without safe child inheritance.
- **Prometheus failure and latency contracts corrected before freeze.**
  `nginx_markdown_failures_total` now uses truthful bounded categories
  `conversion_error`, `resource_limit`, and `system_error`. The cumulative
  counter family `nginx_markdown_conversion_latency_bucket_total{le=...}` now
  replaces the misleading gauge-like
  `nginx_markdown_conversion_duration_seconds{le=...}`.

### Added

- Hybrid zero-copy output path for streaming responses (`markdown_streaming_zero_copy on`,
  default off), with NGINX pool cleanup ownership guarding Rust-backed buffers
  across backpressure and request teardown.
- Streaming decompression routing for gzip and zlib-wrapped RFC 1950 deflate
  responses under the streaming path with `markdown_auto_decompress on` and
  `markdown_cache_validation` not `full`. The 0.9.2 public contract accepts
  raw RFC 1951 as the compatibility fallback when the zlib-wrapped
  framing probe does not match. Current Rust and C paths enforce the same
  framing and truncation rules.
  Gzip is member-aware across chunks.
- Brotli streaming decompression: Brotli-compressed upstream responses now
  decompress incrementally through the streaming path (same as gzip/deflate)
  under `streaming_first` with `markdown_auto_decompress on` and
  `markdown_cache_validation` not `full`. Hardening adds trailing-data
  rejection (RFC 7932 single-stream enforcement), truncation detection, and a
  no-progress guard. It also adds typed error propagation, three-way error
  classification (format/allocation/internal), exact-budget completion probes,
  and a per-call failure-origin lifecycle. Build dependency: official release
  builds now depend on `libbrotlidec` for Brotli streaming. Configure option:
  `NGX_MARKDOWN_BROTLI_STREAMING=auto|on|off` (default auto). No new public
  directives or ABI surface. Identical budget, error policy, and observability
  semantics as gzip/deflate streaming paths.

ADR-0024 documents the decision.
- Full-buffer compressed copy reduction (default on, internal optimization):
  eliminates redundant memcpy by passing contiguous buffers directly to the
  decompressor and swapping output via pointer assignment.
- `markdown_auto_decompress` directive now officially registered as a
  configurable NGINX directive (default on). Previously an internal field not
  settable via `nginx.conf`.
- 0.9.1 performance evidence gate chain with module-level benchmark thresholds,
  blocking release-gate integration (`make release-gates-check-091`), and
  deterministic perf tooling tests.
- Performance doctor advice tool (`tools/perf/doctor_advice.py`) that analyzes
  runtime metrics and produces actionable operator tuning recommendations.
- Module-level benchmark harness (`tools/perf/run_module_benchmark.sh`)
  exercising the full NGINX request lifecycle with 8 scenarios.
- Performance rollout and rollback guidance for zero-copy output, streaming
  decompression, and copy-reduction rollout stages.
- Perf observability fields for backpressure, pending-output high-watermark,
  decompression path selection, and output copy mode across metrics renderers.
- ADRs 0020–0024 documenting zero-copy pool cleanup, gzip/deflate streaming
  decompression routing, the performance evidence release gate, the single
  public streaming policy, and Brotli streaming decompression.

### Fixed

- Documentation referenced `markdown_auto_decompress` in 8+ files as a
  user-configurable directive. The `ngx_command_t` table never registered it.
  `nginx -t` would reject user configs using it. The table now registers it as a
  `NGX_CONF_FLAG` directive.
- JSON perf metrics rendering now uses a production helper covered by a direct
  renderer unit test.
- Module benchmark tooling now uses portable temporary files, executable
  preflight checks, BSD-compatible worker lookup, and wall-clock RPS evidence.
- Streaming backpressure lifecycle: input disposition state machine, pending
  output ownership, fail-open lifecycle gaps, and terminal-sent latch semantics
  hardened across multiple commits.
- Streaming decompression: zlib-wrapped deflate (RFC 1950) header sniffing,
  gzip member-boundary reset with cumulative budget, truncated stream/member
  rejection, no-progress inflate guard, and pre-/post-commit backpressure
  lifecycle coverage. Deflate trailing-data integrity: a complete deflate
  stream must consume every byte of compressed input. The converter rejects
  trailing bytes after `Z_STREAM_END` (in the same chunk or subsequent
  non-empty chunks) as `FORMAT_ERROR`. Gzip concatenated members remain
  supported.
- Security: Forwarded header spoofing prevention (right-most element).
  Workflow input sanitization via environment variables prevents command
  injection. Base URL FFI scheme propagation for HTTPS.
- Configuration: The profile merge preserves explicit parent directives.
  The 0.9.1 documentation described `max_inflight=0` as unlimited. The 0.9.2
  configuration rejects zero, so no unlimited value exists.
  See `docs/architecture/inflight-guard.md`.
  Error-policy reject paths return configured `error_status`.
- Complexity debt: split the remaining C and Rust production/test renderers,
  streaming handlers, sanitizers, and traversal helpers. Removed all 27
  historical complexity baseline entries. `make complexity-check` now passes
  with zero current and zero baseline violations across C, Rust, Python, and
  shell checks.
- Performance evidence provenance: the canonical 0.9.1 baseline now records
  all eight native NGINX 1.24.0 scenarios, including Brotli streaming. It binds
  verbatim evidence to the exact source commit, workflow run/attempt, UTC
  timestamp, and retained raw-artifact digest. The baseline retains the
  former historical exception only as an immutable audit record. The baseline
  records the measured `plain-small` latency p50 as
  9 ms without normalization.
- Security and release gates: strict repository-contained path validation
  closes the baseline finalizer's CodeQL/SonarCloud path findings, and the
  native profile E2E helper now honors an explicit `MODULE_SO` path.

## [0.9.0] - 2026-07-06

**Breaking release.** At release time, the project intended this to be the last
breaking opportunity before the 1.0.0 API freeze. The project later extended
that pre-1.0 consolidation window through v0.9.1.

### Breaking Changes

- **Reason code naming**: all reason code strings renamed from
  UPPERCASE_SNAKE_CASE to lowercase_snake_case (for example, `PARSE_TIMEOUT` →
  `timeout`, `FFI_CALL_ERROR` → `ffi_panic`). Affects Prometheus labels,
  structured logs, and diagnostics endpoint.
- **Directive removals/renames**:
  - `markdown_on_error` → `markdown_error_policy` (`reject` → `fail_closed`)
  - `markdown_trust_forwarded_headers` → `markdown_trusted_proxies <CIDR>...`
  - `markdown_on_wildcard` → `markdown_accept wildcard`
- **Profile system**: `markdown_profile` introduces one-line production
  defaults (`balanced`, `strict_cache`, `streaming_first`).
- **Inflight guard**: `markdown_limits max_inflight=N` provides per-worker
  concurrency protection with `overload` reason code.
- **Metrics consolidation**: per-reason counters replaced by 5 unified metric
  families (`markdown_conversions_total`, `markdown_skipped_total`,
  `markdown_errors_total`, `markdown_failed_open_total`,
  `markdown_failed_closed_total`) with a `reason` label.

### Added

- `markdown_profile` directive with `balanced`, `strict_cache`, and
  `streaming_first` presets.
- `markdown_error_policy` directive (replaces `markdown_on_error`).
- `markdown_trusted_proxies` directive with CIDR-based trust model
  (http context only).
- `markdown_limits` directive with key-value syntax (`memory`, `timeout`,
  `max_inflight`).
- `markdown_accept wildcard` for wildcard Accept header matching.
- 8 new reason codes: `conversion_error`, `memory_budget_exceeded`,
  `overload`, `invalid_dynconf`, `degraded_snapshot`,
  `header_plan_apply_error`, `streaming_mid_flight_error`,
  `bypass_no_transform` (Cache-Control no-transform bypass for conditional
  requests).
- Diagnostics schema v1 with versioned JSON output.
- Label whitelist enforcement for Prometheus metrics.
- Production configuration examples (`examples/production/`): blog-balanced,
  docs-strict-cache, rag-streaming-first, private-internal.
- Complete 0.8.x → 0.9.0 migration guide (`docs/guides/MIGRATION-0.9.0.md`).
- `nginx-markdown-doctor` tool with full diagnostic checks (config snapshot,
  module health, FFI version alignment, profile smoke).
- Cache-Control no-transform detection: conditional requests with
  `Cache-Control: no-transform` bypass conversion and return original HTML.
- `markdown_error_policy` C→FFI translation: C-side `on_error`/`error_status`
  mapped to Rust FFI `error_policy` kind.
- Per-worker inflight guard (`markdown_limits max_inflight=N`) wired into
  filter path. The 0.9.0-era documentation described `max_inflight=0` as
  unlimited. The 0.9.2 configuration rejects zero, so no unlimited value
  exists. See `docs/architecture/inflight-guard.md`.
- `cache_validation_explicit` flag inherited across config scopes for
  correct profile merge semantics.
- ADR-0017: HeaderPlan atomic scope boundary documentation.

### Fixed

- `ConditionalOutcome::Bypass` correctly handled in C runtime (previously
  misclassified as failure outcome).
- `is_failure_outcome` strncmp length mismatches corrected.
- `error_to_reason_code` aligned with specific `ReasonCode` variants instead
  of coarse error categories.
- Bypass path must not go through `error_policy`. It uses
  `bypass_no_transform` reason code instead.
- `nginx-markdown-doctor` JSON escaping hardened for diagnostic fields.
- Profile smoke test diagnostics hardened.

### Removed

- `markdown_on_error` — use `markdown_error_policy`.
- `markdown_trust_forwarded_headers` — use `markdown_trusted_proxies`.
- `markdown_on_wildcard` — use `markdown_accept wildcard`.
- Per-reason metric counters (for example, `markdown_skipped_accept_total`) — use
  unified families with `reason` label.

### Migration

See [docs/guides/MIGRATION-0.9.0.md](docs/guides/MIGRATION-0.9.0.md) for the
complete upgrade guide including directive mapping table, config diff,
common failure fixes, and rollback plan.

## [0.8.3] - 2026-06-26

Closeout hardening release for the 0.8.x line: streaming state machine
correctness, decompression buffer memory safety, FFI handle lifecycle,
and 0.8.x release gate validation.

### Added

- **`release-manifest.json`** — new release asset for DEB/RPM package releases.
  The manifest records git tag, commit SHA, package metadata, package SHA-256
  hashes, source archive hash for tag releases, and GitHub Actions workflow
  metadata. The release process generates the manifest before `SHA256SUMS`,
  includes it in `SHA256SUMS`, and protects it with the `SHA256SUMS.asc` GPG
  signature chain for tag releases.
- **Version consistency detector (Rule 55)** — `detect_version_consistency.sh`
  validates version alignment across Cargo.toml, Chart.yaml, and internal
  dependencies. Integrated into `harness-security-checks` to prevent version
  drift issues during release preparation.

### Fixed

- **Streaming `pop_contexts_up_to` return order** — corrected to return
  innermost-first (pop order) instead of bottom-up (stack order), matching
  HTML implied end tag semantics and fixing `test_misnested*` regressions
  (Rule 6).
- **Streaming `ol`/`ul` derived state** — added `CodeBlock` handling so
  that the converter clears `in_preformatted` correctly when misnested list closures
  unwind an open code block (Rule 6).
- **Streaming emitter `ExitMany`** — new action enables batch context
  unwinding from mid-stack, fixing implied-closure ordering for nested
  block elements (Rule 6).
- **Decompression buffer memory safety** — switched to pool-backed allocation
  (`ngx_pnalloc`/`ngx_pfree`) so the buffer lifetime matches the request pool
  and avoids heap/pool ownership mixing (Rule 43).
- **Snapshot capacity** — raised snapshot max from 4 to 8 entries in the
  stream commit path, supporting more complex multi-header mutation plans
  (Rule 39).
- **FFI `Box::into_raw` correctness** — fixed use-after-free pattern in
  converter handle allocation by ensuring the code calls `Box::into_raw` only
  after initialization succeeds (Rule 15).
- **Unit test `ngx_pfree` mock** — added missing `ngx_pfree` mock to
  `decompression_production_test.c` so decompression unit tests compile
  and link correctly.
- **Release manifest integrity validation** — `validate-release-manifest.py`
  now parses `SHA256SUMS` and verifies package plus manifest digests instead
  of only checking filename presence. Non-tag workflow manifests now declare
  unsigned checksum-only integrity explicitly. If a `workflow_dispatch` package
  run omits the optional version input, it falls back to the checked-in package
  version.

### Verified

- `make harness-check` — 15/15 PASS
- `make test-harness` — all detector tests PASS
- `RELEASE_GATE_ALLOW_SKIP_NATIVE_E2E=1 make release-gates-check-08x` — PASS
- `make test-nginx-unit` — all C module unit tests PASS
- `cargo test --workspace` — 1388 Rust tests PASS, 0 failed
- `make test-rust-fuzz-smoke` — all fuzz smoke tests PASS
- `detect_ffi_panic_safety.sh --strict` — PASS (0 flagged)
- `detect_nosonar_discipline.sh` — PASS (10 annotations)
- `detect_ngx_log_arg_count.sh` — PASS (90 calls)
- `detect_volatile_atomic.sh` — PASS

## [0.8.2] - 2026-06-25

This 0.8.x patch release hardens streaming decompression and improves FFI
panic safety, implied-closure correctness, and decompression budget enforcement.
It also improves harness detectors, deduplicates C module code, and closes out
release-line documentation.

### Added

- **Parser working-set estimation and overflow-safe budget** (FFI): the FFI
  boundary now estimates the parser working set and enforces an overflow-safe
  budget before conversion, preventing unbounded memory use on pathological
  inputs (Rule 43).
- **Streaming decompression budget and memory accounting**: the streaming
  decompression path now enforces the configured decompression budget and
  tracks streaming memory consumption against the module memory budget
  (Rule 3, Rule 44).
- **Rule 49 (THIRD-PARTY-NOTICES sync)**: `THIRD-PARTY-NOTICES` must stay in
  sync with resolved dependency versions. Add, remove, or update entries in the
  same changeset as `Cargo.lock` changes.
- `make release-gates-check-08x` as the canonical 0.8.x patch-line entry
  point, reusing the 0.8.0 gate logic without duplicating it.
  `release-gates-check-080` remains as the compatible original name.
- **FFI catch_unwind panic safety**: all FFI exports are now wrapped in
  `catch_unwind` so a Rust panic returns an error code instead of undefined
  behavior. The fallback path initializes output structs to safe defaults
  (fail-closed), and return values are written atomically after the closure
  completes (Rule 15).
- **Harness ngx_log arg-count and NOSONAR discipline detectors**:
  `detect_ngx_log_arg_count.sh` verifies `ngx_log_debugN` suffix digits match
  actual argument count (Rule 8). `ngx_log_errorN` is an NGINX API macro and
  remains intentionally outside this detector's proof contract.
  `detect_nosonar_discipline.sh` rejects bare `/* NOSONAR */` without a reason
  annotation (Rule 24). Fixture tests cover both detectors, and the Makefile
  registers them in `harness-security-checks` and `test-harness` targets.
- **Harness detector strict mode**: `detect_duplicate_code.py`,
  `detect_ffi_panic_safety.sh`, `detect_forward_decl_order.py`,
  `detect_open_without_path_validation.py`, and `detect_pool_free.sh` now
  support a `--strict` flag that escalates warnings to hard failures for CI
  gating.

### Changed

- Synchronized "current release line" wording across project status, README,
  installation, compatibility, and package distribution docs to reference 0.8.x
  (latest patch 0.8.2) rather than 0.8.0.
- Updated package artifact examples in `PACKAGE_DISTRIBUTION.md` and
  `COMPATIBILITY.md` from 0.8.1 to 0.8.2 to avoid guiding users toward
  outdated artifacts.
- Finalized RFC-0008 status from `Draft` to `Accepted / Implemented in 0.8.0`,
  with an implementation note covering 0.8.0 streaming contract and 0.8.1
  Rule 39 / FFI cleanup / OWS / backpressure hardening.
- Narrowed `markdown_stream_flush_interval` commitment from "future 0.8.x
  release" to "future release" so the 0.8.x patch line is not bound to
  delivering it.
- Extracted zlib finish buffer-expansion helper to reduce duplication across
  streaming decompression error paths.
- Unified streaming decompression free-heap pattern: `ngx_alloc`/`ngx_free`
  used exclusively for resizable buffer backing stores (Rule 43).
- Simplified code language class prefix matching in the Rust converter.
- Extracted duplicated `workflow:release-version` literal into a shared Python
  constant.
- Scoped gitleaks to tracked worktree content, excluding ignored adapter state
  and caches (Rule 48).
- Updated `THIRD-PARTY-NOTICES` with current dependency versions.
- Clarified header plan safety contract in C headers.
- **C module deduplication**: extracted shared helpers across five C source
  files. In `reason_ffi.c`, this extracted `fill_str_from_rust`. In
  `decompression.c`, it extracted `decomp_collect_input`,
  `decomp_build_output_chain`, and `decomp_alloc_output`. In `header_plan.c`,
  it extracted the `for_each_header_named` iterator with a visitor pattern and
  four helpers. In `auth.c`, it extracted the `for_each_cache_control_header`
  iterator. In `stream_postcommit.c`, it extracted `send_chain`,
  `acquire_terminal_buf`, and `handle_send_result` (Rule 31).
- Parameterized postcommit send-result helper with an explicit action context.
- Extracted brotli finish buffer-expansion helper for switch statement
  consistency.
- Simplified nesting in the `init_worker` path.
- Updated harness rule documentation: strengthened Rules 8, 15, 24, 31, 33, 44,
  46, and 49 in `AGENTS.md` and `docs/harness/rules/` domain files.

### Fixed

- **Implied closure ordering (Rule 6)**: structural closures now unwind
  inner-to-outer before enclosing block state. The Rust converter consumes
  implied closures before the sanitizer Skip decision, and mirrors implied
  closures to the state machine.
- **Streaming decompression heap leaks**: eliminated heap leaks in
  `finish_zlib()` across all exit paths. Buffer pointers are now set to NULL
  after free to prevent double-free.
- **Pool vs heap memory safety**: `apply_limits()` no longer calls `ngx_free`
  on pool-allocated memory. The finish workspace uses `ngx_alloc` exclusively
  (Rule 43).
- **Streaming decompression buffer expansion**: hardened error paths in buffer
  expansion with proper overflow checks and fallback behavior.
- **Code fence language handling**: the streaming converter now supports the
  `lang-` prefix in code fence language identifiers and sanitizes code fence
  language strings against malformed input.
- **FFI header plan panic safety**: centralized FFI header plan reset so that
  panic-safe cleanup always restores a consistent state.
- **FFI catch_unwind fallback hardening**: the `catch_unwind` fallback path now
  initializes output structs to safe defaults (fail-closed) and writes return
  values only after the closure succeeds. Drop guards within `catch_unwind`
  make sure resource cleanup stays panic-safe (Rule 15).
- **FFI atomic writes**: `markdown_build_header_plan` now aligns with the
  atomic-write-after-catch pattern — closure computes return values, fields
  are written only after `Ok`.
- **Inflate decompression semantics**: separated `Z_OK` and `Z_BUF_ERROR`
  handling in the inflate loop so partial-fill buffer conditions are no longer
  conflated with successful output (Rule 44).
- **`ngx_log_debug` argument count**: corrected suffix-digit / argument-count
  mismatch in `handle_send_result` (Rule 8).
- **C const-correctness and idiom improvements**: removed unnecessary casts in
  the auth Cache-Control streaming path. The code const-qualifies read-only
  parameters and suppresses typedef-dictated `S995` findings when the NGINX
  callback signature mandates the cast (Rule 24).
- **Header plan `copy_value_to_pool` empty value**: `copy_value_to_pool()` now
  handles empty values without abnormal behavior.
- **CLI path validation (CWE-22)**: `render_release_matrix_docs.py` now
  validates `--matrix` and `--previous` paths through `validate_read_path` at
  the CLI entry point before passing to `load_matrix`, breaking the unsanitized
  taint flow (Rule 33).
- **Shadow options guard**: added missing guard for shadow option return
  handling and clarified the associated release gate.
- **Pool-free ownership guard**: armed the `ngx_free` ownership guard against
  pool-memory regressions in decompression test infrastructure.
- **Harness detector correctness**: narrowed `validate_user_local_state_path`
  to file-scoped validators, narrowed whole-file exemptions to explicit
  validation functions, improved AST/CWE-22 detectors, and improved Python
  detector correctness across multiple detection tools.
- **Header validation and buffer sizing**: improved header validation, buffer
  sizing, and config initialization in the NGINX C module.
- **`parse_size` hardening**: `parse_size()` now correctly handles empty,
  whitespace-only, and malformed size directive input.
- **Forward declaration**: added missing forward declaration for `apply_limits`
  to fix an implicit declaration error.
- **Security scan**: gitleaks now skips deleted paths in tracked worktree scans
  and guards against empty scan roots after tar extraction.
- **Build**: injected `RELEASE_GATE_EXPECTED_CARGO_VERSION` into
  `release-gates-check-strict` for consistent version validation.
- **Dependencies**: regenerated stale `Cargo.lock` files for fuzz and
  test-corpus-conversion workspaces.
- **Tests**: removed unused typedef, corrected `snapshot_header` call
  signatures, and fixed multipart rollback test scenarios.

### Tests

- Added stream commit multipart header-list rollback regression tests for
  cross-part `orig_nelts` semantics (Rule 39 / Rule 40). Tests cover Vary
  restoration in part2, target and non-target headers in part2, and new-push
  entry invalidation. They cover cross-header rollback across parts: ETag
  failure rolls back Vary in p1 and ETag in p2. They also cover Cache-Control
  failure cross-part rollback and explicitly verify the cross-part linear count
  for `orig_nelts`.
- Added regression tests for implied closure on Skip decision and streaming
  language prefix handling.
- Added metadata traversal timeout regression test.
- Added `assert buf NULL` on `finish_zlib` error paths.
- Added strict conditional smoke mode for conditional request E2E tests.
- Added high-ratio decompression regression tests covering compressed
  payloads with extreme compression ratios.
- Normalized auth and 304 response E2E assertions for consistent
  behavior verification.
- Hardened header plan rollback coverage with additional failure-path
  scenarios.
- Added streaming decompression pool-free assertion on the post-decode
  overflow path to guard against pool-memory regressions.

## [0.8.1] - 2026-06-20

Maintenance, stability, and security-hardening release on top of 0.8.0.
It improves streaming header commit atomicity (Rule 39), FFI handle ownership
correctness, and HTTP OWS compliance. It also hardens performance/coverage
tooling.

### Fixed

- **Streaming header commit atomicity (Rule 39)**: `ngx_http_markdown_stream_commit_headers()`
  now snapshots Vary, ETag, and Cache-Control header state before Phase 1
  mutations and rolls back on any Phase 1 failure. Previously a Vary success
  followed by an ETag failure left a partially mutated header set, polluting
  the fallback/full-buffer path. Rollback restores original `hash`/`value`
  for modified entries, invalidates newly pushed entries (`hash=0`), and
  restores the typed `etag` pointer. No use-after-free or double-free under
  the request-pool memory model. If a header exceeds the fixed snapshot
  capacity, snapshot collection now fails before any Phase 1 mutation.
  It no longer silently leaves entries outside the rollback set.
- **Corrected FFI cleanup contract**: when
  `markdown_streaming_safe_finish` returns `ERROR_INVALID_INPUT` (validation
  failure), the handle is no longer consumed by Rust. The NGINX C module now
  calls `markdown_streaming_abort()` to free the unconsumed handle, preventing
  a resource leak.
- **Eligibility Content-Type OWS compliance (#149)**: Content-Type matching in
  `ngx_http_markdown_check_content_type()`, `ngx_http_markdown_is_streaming()`,
  and `ngx_http_markdown_stream_type_excluded()` now accepts HTAB as an optional
  whitespace separator per RFC 7230, in addition to SP. Trailing OWS stripping also
  handles HTAB.
- **Full-buffer backpressure tail duplication**: when the downstream NGINX
  copy filter returns `NGX_AGAIN`, resume now drains the filter's retained
  chain with a `NULL` input instead of resubmitting the original converted
  body. This prevents duplicated response tails under concurrent large-body
  traffic.

### Security

- **Path traversal hardening in tooling**: `validate_write_path_within_root()`
  now rejects any path containing a `..` traversal component before resolving,
  as defense-in-depth on top of the existing `resolve()` + `startswith` check.
- **Taint sink guards (S8701/S8707)**: inlined denylist checks and
  `abspath`+`startswith` validators added to performance and coverage
  tooling path sinks.
- **Removed threshold output path sink**: `threshold_engine.py` no longer
  writes verdict reports to a caller-supplied file path. The tool emits
  reports to stdout, eliminating a path-escape vector.
- **Closed perf tooling path escapes**: `run_corpus_benchmark.py` and
  related helpers now validate read/write paths through the shared
  `path_validation` module.
- **CI supply-chain**: the security workflow pins gitleaks by commit SHA, and
  the gate checks both header copies (`markdown_converter.h`) for consistency.

### Changed

- **Const-correctness**: removed unnecessary `(ngx_http_request_t *)` casts
  in the auth Cache-Control streaming path.
  `ngx_http_markdown_stream_commit_apply_auth_cache_control()` now takes a
  non-const `ngx_http_request_t *` (annotated `NOSONAR` for the SonarCloud
  false positive) matching `ngx_http_markdown_modify_cache_control_for_auth()`'s
  contract.
- Improved docstrings for eligibility and auth cache-control helpers
  (Doxygen-style `@param`/`@return`).
- **FFI contract clarification**: `markdown_streaming_safe_finish` consumes
  its handle only after validation succeeds. On `ERROR_INVALID_INPUT`, it is
  not consumed and the caller must call `markdown_streaming_abort()` or
  otherwise free it. The bundled NGINX C module already handles this cleanup.
  Third-party FFI consumers should align their invalid-input path.

### Tests

- Added snapshot/rollback unit coverage for `stream_commit`, including
  Vary/ETag/Cache-Control failure rollback, cross-header rollback, typed ETag
  pointer restoration, and pre-mutation snapshot-capacity failure for each
  matching header family.
- Added trailing OWS exclusion and abort-contract assertions to streaming
  tests.
- Added `hard_excluded_params_case_test.c` for eligibility hard-exclusion
  parameter coverage.
- Added `stream_postcommit_test.c` assertions for the corrected handle
  consumption contract.
- `stream_commit.c` unit coverage: 97.2% lines / 100% functions.

## [0.8.0] - 2026-06-16

True streaming contract, fallback state machine, streaming observability,
streaming security enforcement, release matrix source of truth, and streaming
configuration directives.

### Added

- **True streaming contract** (RFC 0008, ADR-0011): formalize incremental
  input processing, incremental output emission, and bounded memory as a
  verifiable contract for the streaming engine.
- **Streaming fallback state machine** (ADR-0012): pre-commit/post-commit
  two-phase error handling with deterministic recovery semantics.
- **Body filter streaming integration**: wire the streaming converter
  into the NGINX body filter chain with chunked transfer encoding output.
- **Streaming converter FFI**: Rust streaming converter ABI and C
  headers for incremental conversion across chunk boundaries.
- **Streaming configuration directives** (#137, ADR-0013):
  `markdown_stream_threshold`, `markdown_stream_precommit_buffer`,
  `markdown_stream_flush_min`, `markdown_stream_excluded_types`.
- **Streaming observability**: engine selection counters, fallback
  and failure counters, streaming reason codes for diagnostics.
- **Streaming security enforcement**: hard-excluded content types
  that bypass streaming regardless of configuration, with security test suite.
- **Release matrix source of truth** (ADR-0014): `tools/release-matrix.json`,
  JSON schema, validation tooling, and documentation rendering script.
- **v0.8.0 release gate**: `make release-gates-check-080` for pre-release
  validation.
- **Streaming troubleshooting guide**: complete operator-facing diagnostic
  procedures for streaming issues.
- **Migration guide (0.7.x → 0.8.0)**: `docs/guides/MIGRATION-0.8.md` covering
  breaking changes and upgrade steps.
- **Streaming compatibility matrix**: `docs/features/STREAMING_COMPATIBILITY.md`
  documenting feature support across engine modes.
- **Streaming rollout cookbook**: step-by-step rollout and rollback procedures
  for streaming deployment.
- **Streaming compression strategy**: documentation of compression handling
  in the streaming pipeline.
- **Streaming eligibility audit**: security-focused audit of streaming
  eligibility decisions.
- **Bounded-memory streaming engine core**: Rust streaming converter with
  memory-bounded operation.
- **Content-type routing**: configurable allowlist, boundary fix, and reason
  codes for content-type selection.
- **MDX flavor**: `MarkdownFlavor::Mdx` variant, C directive, and FFI mapping.
- **Org-mode flavor**: `MarkdownFlavor::OrgMode` variant, directive, and FFI.
- **LLM adapter**: provider abstraction, `chars_per_token` config, and FFI
  fields.
- **Per-path metrics**: SHM struct fields, directive, snapshot and rendering,
  version bump to v4.
- **Prometheus text exposition format** for the metrics endpoint.
- **OTel tracing integration**: self-implemented OTLP HTTP/protobuf with span
  helpers wired into production conversion paths.
- **Dynamic configuration hot-reload**: watcher wired into worker lifecycle
  with dry-run validation and last-known-good rollback.
- **Effective config**: build effective configuration at header filter phase
  and propagate to all call sites.
- **Header plan ownership model**: opaque handle replaces borrowed pointers
  for safer FFI boundary.
- **Transactional multi-value header deletion and rollback** in header plan.
- **Cargo-fuzz targets** and foundation infrastructure for continuous fuzz
  testing.
- **Benchmark corpus pipeline** with quality gating and evidence tooling.
- **Streaming evidence generation** and schema targets.
- **Homebrew tap installation** for macOS.
- **Unified DEB/RPM release workflow** with nFPM.
- **Helm chart** and Kubernetes deployment examples.
- **Supplemental static security gates**: `security-static.yml` adds
  actionlint, shellcheck, gitleaks, focused Semgrep, and cargo-deny checks
  around the existing CodeQL workflow.
- **Supply-chain visibility workflow**: `supply-chain.yml` adds report-oriented
  Trivy filesystem/IaC scanning, SPDX SBOM generation, and OpenSSF Scorecard
  for PR, push, scheduled, and manual triggers.

### Changed

- `markdown_streaming_auto_threshold` is **removed** in 0.8.0. The module no
  longer registers it as a directive, so `nginx -t` will fail with "unknown
  directive" if it appears in configuration. Use `markdown_stream_threshold`
  instead.
- `markdown_streaming_engine` no longer accepts `$variable` — only the
  enum values `off`, `auto`, and `on` pass validation. The release removes
  variable-driven per-request engine selection.
- The release removes the v0.6.x compatibility bridge
  (`ngx_http_markdown_streaming_cfg_t`, `conf->streaming`,
  `ngx_http_markdown_bridge_legacy_stream_values`,
  `ngx_http_markdown_merge_streaming_values`) entirely. Runtime code reads
  from `conf->stream.*` exclusively.
- Clarified FFI token-ratio fixed-point boundaries, documented streaming
  reason pointer lifetime, and kept security/supply-chain gate guidance aligned
  with the PR/push/scheduled/manual reporting workflow semantics.
- **BREAKING**: Streaming engine now produces `Transfer-Encoding: chunked`
  output instead of `Content-Length` for streaming responses.
- **BREAKING**: `MarkdownOptions` FFI layout now includes
  `flush_threshold` for `markdown_stream_flush_min`. C and Rust integrations
  that construct `MarkdownOptions` directly must rebuild against the 0.8.0
  headers and initialize the new field.
- **BREAKING**: `FFIHeaderEntry.op_type` now supports value `3` (delete-all
  matching entries). Do not mix old binaries with 0.8.0 libraries.
- **BREAKING**: `ngx_http_markdown_check_eligibility()` now requires a 4th
  `effective_conf` parameter. Update all call sites.
- **BREAKING**: `ctx->stream_sm` and `ctx->streaming` layout changed.
  Third-party modules must rebuild. See `docs/guides/MIGRATION-0.8.md`.
- **BREAKING**: 0.6.x `NGX_HTTP_MARKDOWN_STREAMING_ENGINE_*` constants
  are gone. Use `NGX_HTTP_MARKDOWN_STREAM_ENGINE_*` (different AUTO/ON
  values). 0.8.0 does not preserve 0.6.x streaming compatibility.
- **BREAKING**: Deploy the Rust converter and NGINX C module as a matched pair.
  Mixing versions causes FFI layout mismatches.
- Auto-mode streaming threshold default changed from 32 KB to 1 MB to align
  with the true streaming contract definition (ADR-0013).
- `markdown_max_size` directive now emits an info-level deprecation warning
  at startup. It remains functional, but future releases may remove it.
- Diagnostics endpoint resets on configuration reload cycles.
- Release gate validation strengthened with Rust build invariant assertions
  and deeper 0.8.0 validation checks.

### Deprecated

- `markdown_max_size`: emits info-level deprecation warning. Use
  `markdown_stream_threshold` and `markdown_stream_precommit_buffer` instead.
  Scheduled for removal in a future release.

### Removed

- `markdown_streaming_auto_threshold`: removed entirely — no longer a
  registered directive. `nginx -t` will fail with "unknown directive".
  Use `markdown_stream_threshold` instead.
- `$variable` support for `markdown_streaming_engine`: removed. The
  directive now only accepts `off`, `auto`, or `on`.
- `ngx_http_markdown_streaming_cfg_t` struct and `conf->streaming` field.
- `ngx_http_markdown_bridge_legacy_stream_values` function.
- `ngx_http_markdown_merge_streaming_values` function.
- `NGX_HTTP_MARKDOWN_STREAMING_AUTO_THRESHOLD_DEFAULT` (32k) constant.
- Dynconf snapshot `markdown_streaming_auto_threshold` alias.
- Diagnostics field `legacy_auto_threshold_explicit` (replaced by
  `threshold_explicit`).

### Fixed

- Streaming postcommit reason codes now preserved correctly across flush
  threshold boundaries.
- Truncated raw deflate streams are now rejected with proper error handling
  instead of producing corrupt output.
- Code-block fence state preserved across text-event boundaries in the
  streaming converter.
- Release matrix doc path safety validation hardened against directory
  traversal.
- Use-after-free in `prepare_body_output_buffer` (C-01) eliminated.
- UB in buffer arithmetic, output ordering, and zlib field access corrected.
- Deflate semantics unified, dynamic config allocation bounded, and NULL
  guards added.
- Header plan ETag placeholder resume output handled correctly.
- Malformed q-values in Accept headers now return -1.0f sentinel to
  distinguish from explicit `q=0`.
- Duplicate `last_buf` on terminal replay append failure prevented.
- Various SonarCloud and CodeQL findings resolved (path injection, type
  limits, const qualifiers, unused variables).
- Snyk code findings cleared across multiple components.
- FFI contract hardened with host validation and token estimation fixes.
- Shell hygiene and macOS bash 3.2 compatibility in harness scripts.
- Docker build reliability: CA certificate installation, Cargo.lock handling,
  and Alpine package retry logic.

## [0.7.0] - 2026-06-03

This release includes P0 runtime correctness fixes and Rust-first architecture
modules. It adds an independent decompression budget, Accept header
negotiation, parse timeout/budget, and FFI ABI layout verification. It also
includes DEB/RPM packaging, Kubernetes deployment, dynconf dry-run/rollback,
and runtime diagnostics.

### Added

- **P0 Runtime Correctness**
  - Full-buffer pending chain on NGX_AGAIN with resume (Rule 1).
  - `failopen_completed` flag prevents duplicate finalize (Rule 38).
  - Safe output ordering: alloc→copy→chain→headers→body filter.
  - `markdown_decompress_max_size` directive: independent decompression
    budget decoupled from `max_size` (default: inherits max_size).
  - Bounded decompression with budget enforcement: output terminated
    when decompressed size exceeds the configured budget.
  - `markdown_parse_timeout` directive (default: 30s).
  - `markdown_parser_budget` directive (default: 64m).
  - Rust `DecompressionBudgetExceeded` error (code 9), `ParseTimeout`
    (code 10), `ParseBudgetExceeded` (code 11) with FFI mapping.
  - C-side error classification updated for new error codes.

- **Rust-first Architecture**
  - `negotiator` module: RFC 9110 Accept header q-value negotiation
    with `FFIAcceptResult` struct and `markdown_negotiate_accept` FFI
    export. Accept negotiation fully in Rust. 22 unit tests.
  - `conditional` module: If-None-Match / If-Modified-Since conditional
    request and ETag handling in Rust. 20 unit tests.
  - `decision` module: pure decision engine with reason codes
    (CONVERTED, SKIPPED_ACCEPT, SKIPPED_NO_ACCEPT, and similar). 11 unit tests.
  - `header_plan` module: declarative header mutation plan for atomic
    application. 5 unit tests.
  - `security` module extensions: `url_contains_control_chars`,
    `validate_link_url`, `parse_forwarded_headers`,
    `escape_link_label`, `escape_link_destination`. 10 unit tests.
- `docs/architecture/FFI_MIGRATION_HISTORY.md`: FFI function/struct
    registry, error code registry, migration priority, compatibility rules.

- **FFI ABI Verification**
  - Rust layout tests: `MarkdownResult` size/offset validation,
    `FFIAcceptResult` layout, error code uniqueness, reason code uniqueness.
  - C `static_assert` for critical struct sizeof and offsetof.
  - `check-headers` integrated into `harness-check-full`.

- **DEB/RPM Packaging Pipeline**
  - `packaging/debian/` directory with control, postinst, postrm, conffiles.
  - `packaging/rpm/` directory with SPEC file and build scripts.
  - NGINX ABI dependency declarations for both package formats.
  - GPG signing pipeline for package artifacts and repository metadata support.
  - APT repository metadata placeholder (`dists/<codename>/...`).
  - YUM repository metadata placeholder (`repodata/repomd.xml`).
  - Public v0.7.0 package installation uses GitHub Release DEB/RPM artifacts
    plus `SHA256SUMS`. Public APT/YUM repository publishing remains planned.
  - DEB/RPM packages target glibc-based distributions only. Musl-based targets
    (Alpine and similar distributions) are available as static binary tarballs via the separate
    `release-binaries.yml` workflow.

- **Kubernetes Deployment Examples**
  - `examples/kubernetes/Dockerfile.ingress`: parameterized Ingress
    Controller image build.
  - `examples/kubernetes/manifest/`: Deployment, ConfigMap, Service,
    Ingress manifests.
  - `charts/nginx-markdown/` Helm chart updates.
  - K8s smoke and E2E test scripts.

- **Runtime Diagnostics Endpoint**
  - `/nginx-markdown/diagnostics` endpoint with config snapshot,
    recent decisions, and metrics snapshot.
  - `markdown_diagnostics` directive (on/off + allow CIDR).

- **Dynconf Dry-Run and Last-Known-Good Rollback**
  - `markdown_dynconf_dry_run` directive: validates configuration
    changes without applying them.
  - Last-known-good (LKG) snapshot preserved on successful reload.
  - Manual rollback restores LKG as active configuration.
  - `applied_mtime` only updates on successful reload.

- **Documentation**
  - `docs/guides/PACKAGE_DISTRIBUTION.md`: distribution strategy.
  - `docs/guides/PACKAGE_INSTALLATION.md`: DEB/RPM install guide.
  - `docs/guides/KUBERNETES_DEPLOYMENT.md`: K8s reference examples.
  - `docs/guides/F5_INGRESS_FEASIBILITY.md`: F5 Ingress feasibility.
    (A later docs consolidation folded this page into
    `docs/guides/KUBERNETES_DEPLOYMENT.md` and removed the standalone page.)
  - `docs/guides/DYNAMIC_CONFIG.md`: dynconf operational guide with
    LKG/rollback semantics and dry-run workflow.
  - `docs/FAQ.md`: decompression architecture recommendations.
  - `packaging/matrix.yaml`: build matrix definition.
  - `examples/kubernetes/manifest/markdown-configmap.yaml`.
  - `docs/guides/CONFIGURATION.md`: new directive documentation
    (`markdown_dynconf_dry_run`, parse timeout/budget directives).
  - `docs/guides/prometheus-metrics.md`: v0.7.0 metrics
    (`delivery_total`, `decision_total`, `decompression_budget_exceeded_total`,
    `parse_timeouts_total`, `parse_budget_exceeded_total`).

### Changed

- Decompression budget now uses `conf->decompress_max_size` instead of
  `conf->max_size` in `calc_output_size`, `decompress_gzip`,
  `decompress_brotli`, and streaming `decomp_create`.
- `harness-check-full` now includes `check-headers`.
- Cargo.toml version bumped to 0.7.0.
- Helm chart version and appVersion bumped to 0.7.0.
- ci: upgrade `softprops/action-gh-release` from v2.6.2 to v3 across
  3 release workflows (release-binaries, release-packages, sign-and-publish).
- ci(cflite): reduce batch fuzz duration from 3600s to 1800s. This is an
  intentional trade-off to reduce CI costs. Nightly fuzz and periodic batch
  runs still provide sufficient coverage. Verify the latest nightly/batch fuzz
  run passed before each release.
- SECURITY.md supported version updated to 0.7.x.
- Resolve actionable SonarQube findings in C unit tests: const-qualify
  read-only locals (S5350), move loop variables into for-statements (S5955),
  split multi-variable declarations (S1659), add NULL guard to
  `ngx_strncasecmp` stub (S3807).
- Production-path unit tests for Accept negotiation, auth/cache-control, and
  conditional request handling (`accept_production_test.c`,
  `auth_production_test.c`, `conditional_production_test.c`).
- Bump `serde_json` from 1.0.149 to 1.0.150.
- Bump `openssl` from 0.10.79 to 0.10.80.
- Bump `taiki-e/install-action` from 2.75.30 to 2.79.7.
- Bump `SonarSource/sonarqube-scan-action` from 8.0.0 to 8.1.0.

### Fixed

- Standalone DEB/RPM release workflows now keep package artifact names,
  package metadata, load snippets, smoke tests, and installed module paths
  aligned on the canonical `ngx_http_markdown_filter_module.so` layout.
- Package release gates now verify install layout before upload, cover every
  requested NGINX source checksum, and run architecture-specific smoke tests on
  matching runner architecture.
- Helm release gates now render the chart and enforce secure runtime defaults,
  including read-only root filesystem support with writable runtime paths.
- GitHub Actions container jobs that use Bash-only syntax now set Bash as the
  shell explicitly.

## [0.6.3] - 2026-05-14

This release closes the Rust-first E2E migration scope for the first scenario
batch. It aligns harness governance with migrated execution surfaces and
removes stale Python E2E spec files. It also includes the final mainline
security/test hardening fixes before the v0.6.3 tag.

### Added
- Rust E2E harness migration artifacts and documentation for 0.6.3:
  - `tools/e2e-harness/` scenario modules for `accept-negotiation`,
    `metrics-endpoint`, `conditional-requests`, `auth-cache`, and
    `status-codes`.
  - `docs/project/history/0.6.3-e2e-parity.md`,
    `docs/testing/C_TEST_BOUNDARY.md`,
    `docs/project/release-notes-0-6-3.md`,
    `docs/architecture/ADR/0009-rust-first-e2e-test-architecture.md`.
    (A later docs cleanup removed the stale 0.6.3 release-notes page.
    `docs/project/history/0.6.3-e2e-parity.md` remains the 0.6.3 record.)
- Harness risk pack for E2E migration:
  `docs/harness/risk-packs/e2e-migration.md`.
- Harness validation contract for Rust E2E migration policy in
  `tools/harness/check_harness_sync.py` (Rust harness binary contract, migrated
  wrapper checks, and removed Python E2E guard).

### Changed
- `make test-e2e` canonical suite now delegates migrated scenarios through
  `e2e-harness` while keeping deferred scenarios on canonical shell paths.
- The migration reduced scenario shell entrypoints to thin compatibility
  wrappers that delegate to `e2e-harness scenario <name>`.
- Release/test tooling now keeps performance runner paths and round-trip temp
  files under the repository root, matching the hardened path-validation
  contract used by local and CI checks.
- Release binary matrix refreshed for current NGINX versions `1.30.1` and
  `1.31.0`, replacing stale `1.29.8` and `1.30.0` entries.
- Release binary CI now refreshes the release matrix before resolving build
  targets, and the scheduled/manual matrix updater auto-approves and auto-merges
  validated matrix-update PRs when repository policy allows it.
- The release refreshed development test dependencies for the 0.6.3 release
  line.
- `PROJECT_STATUS.md` current release line advanced from 0.6.2 to 0.6.3.

### Fixed
- Hardened release/performance tooling path validation so untrusted or
  user-derived path components are not materialized before containment checks.
- Aligned threshold-engine validation with `REPO_ROOT` so security checks and
  local runner behavior share the same repository-boundary source of truth.
- Suppressed the validated-write-path static-analysis false positive without
  weakening the underlying containment guard.

### Removed
- Stale Python E2E spec files from `components/nginx-module/tests/e2e/`:
  - `test_streaming_e2e.py`
  - `test_streaming_failure_cache_e2e.py`

#### Upgrading to 0.6.3

- `make test-e2e` remains the canonical entrypoint and now delegates migrated
  scenarios to `e2e-harness`. Callers need no command change.
- For migrated scenarios, thin shell wrappers under `tools/e2e/` are
  compatibility delegates. New product-level HTTP scenario logic belongs in
  `tools/e2e-harness/src/scenarios/` rather than in new independent shell
  assertions.
- The release removes Python E2E spec-only files under
  `components/nginx-module/tests/e2e/` from this release line.
  Use Rust harness scenarios and retained canonical shell runtime paths.

## [0.6.2] - 2026-05-08

This release hardens dynamic-configuration safety with snapshot isolation,
reload retry contract, and unknown-key atomic rejection, and updates all
version-bearing surfaces to 0.6.2.

### Added
- **Harness Rule 35** in AGENTS.md:
  - Dynconf snapshot isolation: `dynconf_enabled=0` locations must not consume
    the global snapshot. `header_filter` passes NULL snapshot to
    `ngx_http_markdown_build_effective_conf()`.
  - Reload retry contract: `applied_mtime` separated from `last_mtime`. Retry
    on next poll cycle when they differ, regardless of mtime change detection.
  - Unknown-key atomic rejection: unrecognized dynconf keys cause `NGX_ERROR`,
    rejecting the entire file atomically (not `NGX_DECLINED` silent skip).
  - Startup apply: `dynconf_start` parses and applies the existing dynconf file
    immediately at startup. A failed parse leaves `applied_mtime=0` for retry.
  - `harness-check-full` now includes `harness-security-checks`.
- Snapshot race elimination in `header_filter`: global `active_snapshot` read
  exactly once at function entry into function-lifetime `snap_copy`. The ctx binding
  copies from function-level variables via
  `ngx_http_markdown_bind_request_snapshot()`.
- `dynconf_path_configured` flag moved from file-scope static to
  `ngx_http_markdown_main_conf_t` for per-reload isolation.

### Changed
- Updated all version-bearing surfaces (Cargo.toml, Chart.yaml, values.yaml,
  README, INSTALLATION, CI workflows, Homebrew release docs) to 0.6.2.

## [0.6.1] - 2026-05-06

This release hardens the harness rule surface with five new defect-prevention
rules (27–31) from a 14-day fix-commit analysis. It adds an output-safety
risk pack and introduces the two-phase dynconf snapshot model.

### Added
- **Harness Rules 27–31** in AGENTS.md:
  - Rule 27: Markdown output escaping and injection prevention
  - Rule 28: Full `ngx_list_part_t` chain iteration and multi-value HTTP header
    semantics
  - Rule 29: Flag/state clearing ordering (clear-after-success, not before)
  - Rule 30: NUL-termination of `ngx_str_t` before C API calls and EOF boundary
    handling
  - Rule 31: Residual code integrity after merge and large commits
- **Output-safety risk pack** (`docs/harness/risk-packs/output-safety.md`) for
  link/URL emission, escaping, and content-injection prevention routing.
- Pre-output checklist items for C module (22–26), Rust (21–22), and
  documentation (8) covering Rules 27–31.
- NUL-termination and directive-matching sync points in `nginx-protocol-safety`
  risk pack.
- Merge-integrity sync points in `release-governance` risk pack.
- `output-safety` pack entry in routing manifest (JSON + MD overlay).

### Changed
- Dynconf: two-phase snapshot model with `active_snapshot` and
  `staging_snapshot`. Staged commit semantics require the entire file to parse
  before the system applies any changes.
- Dynconf: request-bound snapshot (`ctx->dynconf_snapshot`) bound at
  header_filter time. The request path performs no file I/O.
- Dynconf: `log_verbosity` module enum, `enabled_source`/`enabled_complex`
  override, global-only scope guard.
- Conversion: hardened `X-Forwarded-Host` normalization (first-hop extraction,
  control character rejection, IPv6 bracket validation, fallback to server
  name).
- `METRIC_SAFE_DEC` macro for metrics decrement under dynconf.

### Fixed
- Invalid `log_verbosity` enum fallback in decision log impl.
- Dynconf request-path file I/O removed from filter chain.
- Forwarded-header injection vectors from unsanitized `X-Forwarded-Host`.

#### Upgrading to 0.6.1

- **Dynamic config** is off by default (`markdown_dynamic_config off`).
  To enable hot-reload without NGINX restart, set
  `markdown_dynamic_config on` and `markdown_dynamic_config_path <path>`
  at the http or server level.
- **X-Forwarded-Host validation** is now stricter: the parser trims
  leading/trailing whitespace in the first-hop token. Non-IPv6 hosts must put
  digits after `:` for the port. IPv6 bracket literals may include an optional
  `:<port>` suffix (for example, `[::1]:8080`). The parser may now reject
  malformed values that it previously accepted, with a fallback to
  `r->headers_in.server`.
- **Request-bound dynconf snapshot**: each request deep-copies the
  active snapshot at header_filter time, eliminating the window where
  a concurrent timer reload could swap the snapshot mid-request.
  Operators need no configuration change. Behavior is more consistent.

## [0.6.0] - 2026-05-05

This release upgrades nginx-markdown-for-agents from a feature-complete opt-in
system to a production-ready default-enabled system. The project now uses the
streaming engine as the default conversion path (auto mode). It enables noise
pruning out-of-the-box and simplifies configuration with a unified memory
budget.

### Added
- Streaming engine auto mode: `markdown_streaming_engine` default changed from
  `off` to `auto`. In auto mode, responses with Content-Length >=
  `markdown_streaming_auto_threshold` (default 32K) or chunked transfer use
  streaming. Smaller responses use full-buffer.
- `markdown_streaming_auto_threshold` directive (default 32k, context:
  http/server/location) for controlling the auto-mode engine selection
  threshold.
- `markdown_prune_noise` directive (default on, context: http/server/location)
  for runtime enable/disable of noise region pruning.
- `markdown_prune_selectors` directive (context: http/server/location) for
  custom prune selectors (space-separated tag names, replaces built-in
  defaults: `nav footer aside`).
- `markdown_prune_protection_selectors` directive (context: http/server/location)
  for protection selectors that override prune selectors (protection wins).
- `markdown_memory_budget` directive (context: http/server/location) for
  unified memory budget controlling both streaming and full-buffer engines.
  Priority: explicit per-engine > unified > default.
- Reason codes `ELIGIBLE_STREAMING_AUTO` and `ELIGIBLE_FULLBUFFER_AUTO` for
  auto-mode engine selection observability.
- Rust `PruneConfig` struct with runtime-configurable pruning: `from_ffi()`,
  `default_enabled()`, `disabled()`, custom selectors, and protection-selector
  override.
- Rust `should_prune_with_config()` function for runtime pruning decisions.
- FFI fields: `prune_noise`, `prune_selectors`/`len`,
  `prune_protection_selectors`/`len`, `memory_budget` in `MarkdownOptions`.
- ADR-0007: Streaming Engine as Default (auto mode).
- ADR-0008: Noise Pruning Enabled by Default.
- Migration notes documented rollback instructions for both default changes.
  The temporary archive guide is no longer part of the tracked documentation.
- Release gate validator: `tools/release/gates/validate_release_gates_060.py`
  (12 gates covering spec docs, ADRs, migration guide, directives, reason
  codes, Cargo features, and harness manifest).
- Makefile target `release-gates-check-060`.
- New E2E validation scripts: `verify_metrics_endpoint_e2e.sh`,
  `verify_conditional_requests_e2e.sh`, `verify_config_merge_e2e.sh`,
  `verify_auth_cache_e2e.sh`, `verify_status_codes_e2e.sh`.
- Shared helper functions in `nginx_markdown_native_build.sh`:
  `markdown_wait_for_http` (HTTP readiness polling),
  `markdown_require_flag_value` (CLI flag validation),
  `markdown_expect_status` (HTTP status assertion),
  `markdown_expect_header` (header pattern assertion),
  `markdown_extract_header` (header value extraction).
- Makefile targets for all new E2E scripts.
- Homebrew tap publication workflow:
  `.github/workflows/homebrew-tap-publish.yml`
  (release/manual trigger, computes SHA-256 from GitHub tag tarball, updates
  formula, pushes to external tap repository).
- Homebrew post-release macOS verification workflow:
  `.github/workflows/homebrew-post-release-verify.yml`
  (`brew tap`, `brew audit --strict`, `brew install --build-from-source`,
  `brew test`).
- Homebrew formula PR/push gate on GitHub macOS runners:
  `.github/workflows/homebrew-formula-gate.yml`.
- Homebrew tap release guide:
  `docs/guides/HOMEBREW_TAP_RELEASE.md`.

### Changed
- **Default behavior change**: `markdown_streaming_engine` default changed from
  `off` to `auto`. Operators who need identical 0.5.x output must set
  `markdown_streaming_engine off` explicitly.
- **Default behavior change**: `prune_noise_regions` Cargo feature is now in
  `default = ["prune_noise_regions"]` (was opt-in). Operators who need
  identical 0.5.x output must set `markdown_prune_noise off` explicitly.
- Auto-mode threshold uses `markdown_streaming_auto_threshold` instead of
  `markdown_large_body_threshold` (which retains its original semantics for
  the full-buffer threshold router).
- Engine selection logic: when `streaming_engine == NULL` (no directive set),
  defaults to auto mode instead of full-buffer (v0.6.0 default).
- `REASON_TO_REQUEST_STATE` mapping updated with `ELIGIBLE_STREAMING_AUTO` and
  `ELIGIBLE_FULLBUFFER_AUTO` mapping to `CONVERTED` state.
- Total defined reason codes count: 17 (was 15).
- `markdown_require_flag_value` now returns 2 instead of calling
  `usage` and exiting, allowing callers to handle the error under
  `set -e` without coupling to a `usage` function.
- `markdown_extract_header` now uses POSIX awk instead of GNU sed
  `/I` for macOS portability.
- `PATTERN_CT_PROMETHEUS` now escapes dots (`0\.0\.4`) for
  correct grep matching.
- Deduplicated local `wait_for_http` and `assert_http_200_header`
  definitions across E2E scripts in favor of shared helpers.
- Hardened auth/cache E2E assertions: Case 5 compares exact
  upstream Cache-Control, Case 6 fails on empty ETag, Case 7
  requires `Vary:.*Cookie` (not just `Vary:`).
- Synced `verify_config_merge_e2e.sh` top docstring to actual
  checks. Fixed `verify_proxy_tls_backend_e2e.sh` source ordering.
- Updated installation documentation and READMEs with Homebrew tap install
  path and release-tag checksum guidance.

#### Upgrading to 0.6.0

- **Streaming is now the default engine.** The `markdown_streaming_engine` directive defaults to `auto`, which selects the streaming path for eligible responses. To retain the previous full-buffer-only behavior, set `markdown_streaming_engine off;` in your nginx configuration.
- **Noise pruning is now enabled by default.** The `markdown_prune_noise` directive defaults to `on`. To disable it, set `markdown_prune_noise off;`.
- **Unified memory budget.** The `markdown_memory_budget` directive supersedes
  the dual `markdown_max_size` + `markdown_streaming_budget` pattern. Existing
  configurations with the old directives continue to work. The project
  recommends `markdown_memory_budget` for new deployments.
- **OpenTelemetry tracing.** If you enable OTLP tracing, ensure your collector endpoint accepts HTTP/protobuf on the configured port.

### Fixed
- Homebrew source builds now install `cbindgen` as an explicit build
  dependency before running `make build`.
- Homebrew source builds now detect the installed Homebrew `nginx` version and
  build the dynamic module against the matching NGINX source.
- SonarCloud finding: missing `return 0` in
  `check_status_passthrough` (`verify_status_codes_e2e.sh`).
- SonarCloud finding: repeated `'Cookie: session=abc123'` literal
  extracted to `readonly HEADER_COOKIE_AUTH`.
- CodeRabbit findings: SC2015 anti-patterns, readiness URL
  mismatches, inline Python string interpolation, missing
  `.PHONY` targets, `wait_for_http` docstring drift.
- Orphaned doc blocks and stale local helper definitions removed
  from `verify_accept_negotiation_e2e.sh`,
  `verify_chunked_streaming_native_e2e.sh`,
  `verify_error_handling_e2e.sh`.

## [0.5.5] - 2026-04-26

This release consolidates all post-0.5.0 work into one stabilization release,
including converter correctness fixes, build-script hardening, documentation
synchronization, and the 0.5.5 correctness workstreams.

The release focuses on semantic fidelity, HTTP protocol correctness,
auth/cache safety, streaming parity evidence, operator diagnostics, and
release-gate/documentation synchronization.

### Added
- Semantic-fidelity coverage for high-risk HTML structures, including headings,
  nested lists, tables, blockquotes, code blocks, links, metadata/front matter,
  malformed input, UTF-8 chunk boundaries, and media-bearing elements.
- Media extraction coverage for `video`, `audio`, `source`, `track`, and
  `area`, with regression tests for both missing-attribute and
  attribute-present branches.
- A media-rich corpus fixture and sidecar metadata for streaming parity and
  corpus validation.
- Protocol-correctness unit coverage for ETag replacement/removal, weak and
  wildcard `If-None-Match` matching, 304 response metadata, `Vary: Accept`,
  HEAD routing/header parity, 206 handling, and fail-open header preservation.
- Auth/cache-safety coverage for cookie pattern matching and authenticated
  response cache-control behavior across full-buffer and streaming paths.
- Candidate-bound streaming parity evidence generated from the Rust harness,
  plus stricter known-difference metadata (`drift_type`, `severity`, and
  fixture/global-scope discipline).
- Streaming reason-code lifecycle audit tooling
  (`tools/harness/audit_reason_codes.sh`) and decision-log tests covering
  failure/degradation classification and verbosity gating.
- 0.5.5 release governance surfaces:
  `docs/project/history/0.5.5-release-spec.md`,
  `docs/project/history/release-checklist-0-5-5.md`,
  `docs/project/history/test-matrix-0-5-5.md`, go/no-go criteria, waiver
  format, and
  version-specific release-gate validator
  (`tools/release/gates/validate_release_gates_055.py`).
- New E2E validation scripts for Accept negotiation, error handling, and
  sanitizer/security behavior.
- Harness remediation and release-governance risk-pack documentation, plus
  routing-manifest updates for 0.5.5 verification families.

### Changed
- Consolidated all post-0.5.0 patch work into this 0.5.5 release. Operators
  need no intermediate release note or compatibility step.
- Expanded full-buffer URL resolution so FFI `base_url` appears in emitted
  Markdown links and media URLs, including `http://`, host-only, trailing-slash,
  root-relative, and already-absolute URL cases.
- Aligned streaming URL resolution behavior with full-buffer trailing-slash
  base URL handling.
- Hardened URL sanitization to reject percent-encoded control characters such
  as `%00`, `%01`, and `%7F`, not only literal control bytes.
- Tightened CommonMark output behavior for nested code fences and link
  destination escaping inherited from the post-0.5.0 patch work.
- Updated streaming, FFI, charset, budget, fail-open, fast-path, fuzz-target,
  shell CLI, and performance-tool documentation so implementation contracts
  describe current runtime behavior.
- Updated operator documentation for actual metrics names, JSON key paths,
  Prometheus series names, HELP text semantics, skip metrics, 206 `SKIP_RANGE`
  handling, shadow metrics, and `markdown_metrics_format prometheus`.
- Required operator-facing verification examples to send explicit `Accept`
  headers for the format under test.
- Updated `AGENTS.md`, harness docs, routing manifest, and risk packs so
  release-gate and remediation work route through repo-owned truth surfaces.
- Refined release-gate tooling to validate 0.5.5 document existence,
  evidence-artifact schema, known-difference metadata, changelog version
  heading, reason-code audit execution, and missing interpreter/tool failures.
- Improved shell portability and automation behavior in release/build/corpus
  scripts, including curl timeouts, stderr diagnostics, and safer failure-path
  handling.
- Refreshed repository documentation broadly across README, architecture,
  guides, testing docs, project docs, examples, and component READMEs.
- Updated CI/dependency maintenance surfaces, including GitHub Action bumps and
  sorted Docker package lists.

### Fixed
- Fixed full-buffer relative-link resolution from FFI options. URL-resolution
  tests now assert the emitted Markdown content, not just `error_code == 0`.
- Fixed sanitizer coverage gaps where percent-encoded control characters could
  remain visible as unsafe URL text in converted output.
- Fixed review and SonarCloud findings in Rust tests, shell E2E scripts,
  release-gate Python validators, C unit tests, and corpus validation scripts.
- Fixed shell E2E tests that previously logged warning-only mismatches for
  required assertions, including missing `Vary: Accept`, upstream 5xx status
  preservation, 206 content-type preservation, and oversize fail-open behavior.
- Fixed the oversize E2E fixture so the `markdown_max_size 1k` path actually
  exercises an input larger than 1024 bytes.
- Fixed streaming FFI tests that relied on default `result.error_code` instead
  of asserting direct return codes from `markdown_streaming_feed()` and
  `markdown_streaming_finalize()`.
- Fixed C unit tests so merge-conf and header-update assertions verify
  production writes rather than initial zeroed state.
- Fixed release-gate validator fragility. JSON top-level type errors now fail
  cleanly, and changelog detection requires a real release heading. Missing
  `tomllib`/`tomli` causes a hard failure with installation guidance. The
  validator reports missing `bash` before subprocess execution.
- Fixed build and release helper diagnostics from the post-0.5.0 patch work,
  including curl/python failure tolerance, stderr routing, and release-version
  resolver timeout behavior.
- Fixed stale or overclaimed documentation descriptions, generated-header ABI
  comments, metadata drift, and current-version framing across release docs.

## [0.5.0] - 2026-04-20

This release delivers the 0.5.0 streaming line. It moves the project from
full-buffer-only operation to a dual-engine model with bounded-memory
streaming, plus the harness and release-gate surfaces needed to operate it.

### Added
- Expanded E2E coverage scenarios in `collect_nginx_coverage.sh` from ~8 to ~35+
  curl requests, covering auth detection, conditional requests, error paths,
  Accept header diversity, metrics formats, body filter paths, and flavor
  variants
- Added location blocks for `markdown_flavor gfm/commonmark`, `markdown_max_size`
  size-limit, `markdown_log_verbosity error`, and `markdown_metrics_format auto`
  to the coverage nginx.conf
- New `auth_cookie_pattern_test.c` unit test covering prefix/suffix wildcard
  matching, exact matching, empty inputs, and edge cases
- Expanded `error_classification_test.c` with ERROR_SUCCESS mapping, unknown
  category string, and error code classification completeness property test
- Expanded `accept_parser_test.c` with q-value edge cases (q=0, q=1, q=0.000,
  q=1.000), malformed q-values (q=abc, q=, q=2.0), and q-value range invariant
  property test
- Advisory per-file coverage threshold logging in `collect_nginx_coverage.sh`
  (warnings only, not CI-blocking)
- Streaming-focused 0.5.0 scope covering release gates, runtime integration,
  failure semantics, parity testing, rollout observability, and performance
  evidence
- True streaming engine path (opt-in) with chunk-driven conversion and
  dual-engine request routing (`full-buffer` default plus `streaming`)
- Streaming rollout controls and observability primitives, including
  shadow-mode verification flows, streaming reason-code coverage, and
  streaming-oriented metrics/reporting surfaces
- Repo-owned harness documentation under `docs/harness/`, including a central
  overview, core execution loop, canonical routing manifest, and risk-pack
  overlays for runtime streaming, FFI boundary work, observability, and
  docs/tooling drift
- Durable open-source documentation for harness design and maintenance:
  - `docs/architecture/HARNESS_ARCHITECTURE.md`
  - `docs/architecture/ADR/0005-repo-owned-harness.md`
  - `docs/harness/HARNESS_MAINTENANCE.md`
- Executable harness tooling:
  - `tools/harness/check_harness_sync.py`
  - `tools/harness/state_store.py`
- Harness regression coverage for sync checks, spec resolution, and local
  state-carrier behavior
- Local maintenance skills for harness upkeep:
  - `sync-harness-rules`
  - `evolve-harness-rules`

### Changed
- `AGENTS.md` now points explicitly at repo-owned harness entrypoints instead
  of relying on local-only steering docs
- The project reduced local adapter summaries to thin references that point
  back to `docs/harness/`
- `Makefile` now exposes `make harness-check` and `make harness-check-full`
- CI path filters now include `AGENTS.md` so harness contract changes trigger
  validation
- `tools/docs/check_docs.py` now scans canonical markdown truth surfaces rather
  than also treating root-level scratch notes as release-facing docs
- Release-gates compatibility-matrix validation now supports both the legacy
  three-state-column format and the current canonical single
  `Classification` column format
- `README.md`, `docs/README.md`, `docs/architecture/README.md`, and
  `docs/testing/README.md` now point contributors at harness workflow and
  commands

### Fixed
- Resolved SonarCloud leak-period C findings in the NGINX module by tightening
  const-correctness, loop-local variable declarations, narrowing conversions in
  conversion-option wiring, and macro/unused-parameter hygiene without changing
  runtime conversion semantics.
- Refreshed the release-binaries matrix to track nginx.org stable/mainline
  releases directly. As a result, `0.5.0` now publishes binaries for nginx
  `1.29.8` and `1.30.0`. Added a release-event freshness gate so future published
  binaries cannot silently lag behind the official nginx download page.
- Updated harness optional-skill documentation to avoid hard local-link
  dependency in docs checks. The skill remains documented as an optional
  repo-tracked path via `docs/harness/HARNESS_SKILL_SETUP.md`.
- Restored green `make harness-check-full` validation by aligning
  release-gate compatibility-matrix parsing with the 0.5.0 canonical document
  structure
- Prevented local scratch markdown files from causing false failures in
  canonical docs validation
- Hardened streaming correctness and safety paths across backpressure,
  UTF-8 boundary handling, memory-budget enforcement, and fail-open/fallback
  lifecycle behavior
- Bumped Rust MSRV from 1.87 to 1.91 to support
  `str::floor_char_boundary` used in UTF-8 safe link text truncation
- Updated minimum Rust toolchain version in installation docs to 1.91.0+

## [0.4.1] - 2026-04-12

This patch release focuses on dependency security hygiene and release metadata alignment.

### Fixed
- Resolved RustSec advisory `RUSTSEC-2026-0097` by updating `rand` from `0.9.2` to `0.9.3` in `components/rust-converter/Cargo.lock` (dependency path: `proptest` -> `rand`)
- Restored green status for the GitHub Actions `Rust Security Audit` job (`cargo audit --deny warnings`)

### Changed
- Bumped `nginx-markdown-converter` crate version to `0.4.1` for release-tag alignment
- Updated release-facing project docs (`README.md`, `README_zh-CN.md`, `docs/project/PROJECT_STATUS.md`) to reflect the current release

## [0.4.0] - 2026-03-31

This release focuses on operational visibility, rollout safety, and conversion performance. Key themes: Prometheus metrics endpoint, unified decision reason codes, rollout and rollback operational guides, benchmark corpus for regression detection, and parser path optimizations.

### Added
- Prometheus-compatible metrics endpoint via `markdown_metrics_format prometheus` directive with text exposition format output
- `markdown_metrics_format` configuration directive (`auto|prometheus`) for opt-in Prometheus text exposition format on the existing `markdown_metrics` endpoint
- Prometheus text exposition format (`text/plain; version=0.0.4;
  charset=utf-8`) output on the `markdown_metrics` endpoint, selected through
  Accept header content negotiation when enabled
- New shared-memory counters: `requests_entered`, skip-reason breakdown (`skips.config`, `skips.method`, `skips.status`, `skips.content_type`, `skips.size`, `skips.streaming`, `skips.auth`, `skips.range`, `skips.accept`), `failopen_count`, `estimated_token_savings`
- Content negotiation for metrics endpoint: JSON, plain text, or Prometheus format based on Accept header and `markdown_metrics_format` configuration
- Prometheus metrics guide (`docs/guides/prometheus-metrics.md`) covering metric catalog, scrape configuration, rollout judgment advice, and metric stability policy
- Unified decision reason codes for logs and metrics (ELIGIBLE_CONVERTED, SKIP_METHOD, SKIP_STATUS, SKIP_CONTENT_TYPE, SKIP_SIZE, SKIP_STREAMING, SKIP_AUTH, SKIP_RANGE, SKIP_ACCEPT, SKIP_CONFIG, FAIL_OPEN, FAIL_CLOSED)
- Structured decision logging with reason codes at configurable verbosity
- Rollout cookbook (`docs/guides/ROLLOUT_COOKBOOK.md`) with selective enablement patterns (path, host, header, UA, canary)
- Rollback guide (`docs/guides/OPERATIONAL_ROLLBACK.md`) with trigger conditions and executable procedures
- Benchmark corpus with page-type classification and unified report format
- Evidence-based comparison tooling for regression detection
- Before/after conversion examples generated from benchmark corpus
- Installation guide restructure with shortest success path and troubleshooting SOPs
- Minimal demo configuration (`examples/nginx-configs/00-minimal-demo.conf`)
- Parser path optimizations: noise region early pruning, simple structure fast path, large-response path optimization
- Property-based tests for Prometheus output format correctness (7 properties, Python Hypothesis)
- C unit tests for Prometheus renderer, content negotiation, skip-reason mapping, and snapshot collection
- Shared 0.4.0 release-gate constants module (`tools/release/release_constants.py`) to centralize sub-spec discovery keywords, P0 release-decision sub-specs, and scope-evaluation non-goals used by validation/tests
- Focused release-gate edge-case tests for checklist parsing and file read failures (`tools/release/tests/test_release_gate_checks.py`)
- Scope-evaluation regression coverage to ensure short proposal tokens are not rejected solely because they appear inside a longer non-goal phrase

### Changed
- Metrics endpoint now supports Prometheus text exposition format via content negotiation
- Decision logging uses structured format with reason codes
- Installation guide reorganized with tiered install path classification
- Release-gate naming convention validation now explicitly accepts Prometheus histogram series ending in `_seconds_bucket`, `_seconds_sum`, and `_seconds_count` while rejecting ambiguous non-histogram `_bucket|_sum|_count` suffixes
- `check_checklist_verifiability` now validates both unchecked and checked checklist entries and ignores checklist-like lines inside fenced code blocks to avoid false failures from examples
- Release checklist documentation now explicitly requires both Rust proptest and Python Hypothesis property-based test suites
- Scope-evaluation test logic now rejects proposals only when the proposal contains a non-goal phrase (unidirectional substring matching)
- Validation helpers now use regex `fullmatch` for explicit whole-string conformance checks

### Fixed
- Hardened release-gate file scanning and read paths to handle unreadable directories/files gracefully instead of aborting validation
- `_run_checks` in `validate_release_gates.py` now isolates per-check exceptions so one failing check does not suppress results from subsequent checks
- Updated release-gate docs wording and regex references to align with current validation behavior (including Markdown capitalization consistency and histogram suffix guidance)

### Deferred to 0.5.x or Later
- True streaming HTML-to-Markdown conversion
- OpenTelemetry tracing
- High-cardinality metrics
- Package manager distribution (apt, yum, brew)
- Kubernetes Ingress / Helm chart packaging
- Parser replacement or alternative DOM libraries
- Content-aware heuristic pruning

## [0.3.0] - 2026-03-19

This release introduces incremental processing for large responses and a
matrix-driven release automation pipeline. It adds third-party notice coverage
checks, performance baseline gating, and improved HTML element handling for AI
agent content preservation.

### Added

#### Incremental Processing & Large Response Handling
- `markdown_large_body_threshold` configuration directive (`off|<size>`) for routing large responses to the incremental processing path
- Threshold router in header and body filters with deferred path selection for chunked/unknown-length responses
- `IncrementalConverter` Rust API behind the `incremental` feature gate, with FFI functions: `markdown_incremental_new`, `feed`, `finalize`, `free`
- Equivalence guarantee: single `feed` + `finalize` produces identical output to the full-buffer path
- `max_buffer_size` field in `MarkdownOptions` C ABI struct, wired through from the NGINX `markdown_max_size` directive to control the incremental converter's memory ceiling
- Path hit metrics (`fullbuffer_path_hits`, `incremental_path_hits`) exposed via the metrics endpoint
- Large response design document (`LARGE_RESPONSE_DESIGN.md`). The historical
  rollout guide is no longer part of the tracked documentation.
- `large-100k` and `large-5m` performance tiers in `metrics-schema.json`
- `generate_large_samples.sh` for creating large response test corpus with `--tier` filter and option validation
- `memory_observer.sh` for cross-platform memory peak sampling with process fingerprinting to prevent PID reuse corruption

#### Release Automation
- Matrix-driven release automation pipeline (`tools/release/`)
- `update_matrix.py` for managing the release matrix JSON with doc synchronization and rollback support
- `validate_doc_matrix_sync.py` for verifying documentation tables match the release matrix
- `validate_matrix_install_consistency.py` for checking install consistency across matrix entries
- `completeness_check.py` for verifying release artifact completeness
- Release binaries workflow (`.github/workflows/release-binaries.yml`) with matrix freshness and completeness checks
- Matrix update workflow (`.github/workflows/update-matrix.yml`)
- Install verification workflow (`.github/workflows/install-verify.yml`)
- `release-matrix.json` as the single source of truth for supported platform/version combinations

#### License & Compliance
- `THIRD-PARTY-NOTICES` file covering the distributed third-party dependencies used by the module and Rust converter
- `check_third_party_notices.py` plus tightened C/Rust license validation scripts to verify notice coverage during CI

#### Performance Baseline Gating
- Performance baseline gating system (`perf/`, `tools/perf/`) with dual-threshold regression detection (warning / blocking) for PR and nightly CI
- Threshold engine (`tools/perf/threshold_engine.py`) comparing current measurements against stored baselines with per-platform, per-tier, per-metric configurable thresholds
- Measurement Report and Verdict Report JSON formats conforming to `perf/metrics-schema.json`
- Local runner script (`tools/perf/run_perf_baseline.sh`) for one-command benchmark, comparison, and baseline update
- Nightly performance workflow (`.github/workflows/nightly-perf.yml`) running all tiers × 3 repeats with median aggregation
- PR smoke performance gate (`perf-smoke` job in `ci.yml`) for small + medium tiers on every Rust/perf change
- Platform-layered threshold configuration (`perf/thresholds.json`) with explicit `linux-x86_64` entry and `default` fallback
- `--platform` CLI flag on `perf_baseline` binary for deterministic platform identification in Rosetta and cross-compilation environments
- `--update-baseline` / `--tier` mutual exclusion guard in the local runner
- `PERF_GATE_SKIP=1` environment variable bypass for all performance checks
- Property-based tests for threshold classification, deviation formula, median aggregation, report roundtrip, and schema conformance
- Integration test exercising the real `perf_baseline` binary's full-run and per-tier JSON output for report completeness
- Shell integration test (`test_local_runner_output_paths.sh`) for local runner output path matrix
- Performance documentation: `PERFORMANCE_METRICS.md`, `PERFORMANCE_THRESHOLDS.md`, `PERFORMANCE_GATE.md`
- Baselines directory (`perf/baselines/`) with bootstrap flow documentation

### Changed
- Event handler attribute sanitization in `security.rs` now uses `on*` prefix matching instead of a static allowlist, following the OWASP/DOMPurify convention. This approach covers new event handler attributes added to the HTML spec. It also closes the gap where newer handlers (`onpointerdown`, `ontouchstart`, and similar) could bypass the previous static list.
- Form-related elements (`form`, `button`, `select`, `textarea`, `fieldset`,
  `label`, `option`, and similar) now use a strip-tag-keep-content approach
  instead of full removal. The converter strips HTML tags and preserves child
  text in Markdown output. AI agents retain labels, button captions, and
  option lists. For void `input` controls, the converter extracts descriptive
  text from `aria-label`, `placeholder`, or `value`. It suppresses hidden
  inputs.
- Embedded content elements (`iframe`, `object`, `embed`) now use
  strip-tag-keep-content instead of full removal. The converter extracts the
  `src`/`data` URL as a Markdown link. It uses `title` as the label when
  available, preserves fallback child text, and still suppresses dangerous URL
  schemes (`javascript:`, `data:`, and similar).
- Image conversion now preserves the `title` attribute in Markdown syntax
  (`![alt](src "title")`). If the image URL is missing or URL sanitization
  blocks it, the converter emits the `alt` text as plain text. This prevents AI
  agents from losing the description.
- Media elements (`video`, `audio`) now expose their `src` URL as a Markdown
  link before the converter traverses fallback children. The converter extracts
  `poster` thumbnails as Markdown images. It extracts `src` from child
  `<source>` elements with `type` as the label, and from `<track>` elements with
  `label` as link text.
- Image map `<area>` elements now have their `href` extracted as Markdown links with `alt` (or `title`) as link text.
- X-Forwarded-Host/Proto headers are no longer trusted by default for base URL construction. Added `markdown_trust_forwarded_headers on|off` directive (default: off) to prevent client-supplied header injection that could poison relative URLs in Markdown output. Enable only behind a trusted reverse proxy.
- Decompression buffer estimation now logs a warning when the estimated output exceeds 50 MB, improving operator visibility into large allocation events.
- Metrics endpoint access-control comment now documents the container/proxy limitation and provides an `allow`/`deny` configuration example for non-localhost environments.
- Synchronized `Cargo.toml` version from `0.1.0` to `0.3.0` to align with
  project release tags. From this release onward, `Cargo.toml` version strictly
  tracks the release tag.
- The `MarkdownOptions` C ABI now includes `max_buffer_size` in all builds.
  This ABI-breaking change requires header/binding regeneration. External
  callers must set the field to 0 when the incremental feature is not in use.
- `IncrementalConverter` carries `content_type` and `timeout` fields, using `parse_html_with_charset` and `ConversionContext` in `finalize()` to match full-buffer path behavior
- Incremental routing guarded with `#ifdef MARKDOWN_INCREMENTAL_ENABLED` in both header and body filters so metrics stay accurate when the feature is not linked
- `fullbuffer_path_hits` and `incremental_path_hits` moved to end of `ngx_http_markdown_metrics_t` to preserve shared-memory layout compatibility across hot reloads
- Eligibility checks count path metrics only for eligible requests.
- Incremental `new`/`feed` failures routed through `ngx_http_markdown_handle_conversion_failure` for proper `conversions_failed` and failure category counter updates
- `markdown_incremental_new()` NULL return now uses `ERROR_INVALID_INPUT` instead of `ERROR_INTERNAL` with explicit `ngx_log_error` at the call site
- Extended `perf_baseline.rs` with JSON Measurement Report generation, `--single` / `--json-output` / `--platform` CLI arguments, `large-1m` canonical tier naming, and per-sample stage breakdown
- Added `serde` and `serde_json` dependencies to `components/rust-converter`
- Added `.hypothesis/` to `.gitignore`
- Hardened installer verification and JSON output (`tools/install.sh`): proper JSON escaping, jq-based construction with fallback, correct status based on nginx test result
- Hardened release tooling: path injection prevention, ReDoS-safe regex, empty matrix detection, support tier normalization, input validation, and error handling

### Fixed
- Double-free risk in incremental API: `finalize` always consumes handle regardless of success/failure (CWE-415)
- `IncrementalConverter::finalize()` now rejects empty buffer with `InvalidInput`, matching the full-buffer path's `parse_html_with_charset()` behavior
- Conditional-request conversions (`If-None-Match` handler) now respect `ctx->processing_path` instead of always using full-buffer conversion
- Memory observer PID reuse corruption: process fingerprinting via `/proc/<pid>/stat` starttime (Linux) or `ps -o lstart=` (macOS) with TOCTOU window closure

### Dependencies
- Bump `actions/download-artifact` from 8.0.0 to 8.0.1
- Bump `dorny/paths-filter` from 4.0.0 to 4.0.1
- Bump `softprops/action-gh-release` from 2.5.0 to 2.6.1

## [0.2.2] - 2026-03-15

### Added
- Canonical native E2E entrypoints under `tools/e2e/`, including a focused proxy/TLS backend validation script and a thin orchestration wrapper for `make test-e2e`
- Shared native-build helper logic for runtime verification scripts under `tools/lib/nginx_markdown_native_build.sh`
- `cargo-fuzz` targets for parser, FFI, and security-validator paths, plus a nightly GitHub Actions workflow
- Non-blocking Darwin/macOS smoke workflow covering native Rust build, real-nginx IMS validation, and chunked runtime smoke
- Additional performance artifact sampling for the medium front-matter path in the Rust benchmark harness

### Changed
- Split the NGINX module implementation into focused config, request-state, payload, conversion, lifecycle, and metrics helper units while keeping directive behavior stable
- Moved shared metrics collection to a cross-worker shared-memory model and expanded metrics validation coverage
- Split the Rust converter internals into dedicated `converter/`, `ffi/`, and `metadata/` submodules without changing the exported ABI
- Reworked `make test-e2e` to delegate to the canonical native E2E suite instead of maintaining a second inline runner
- Updated Linux CI runtime regressions to retain and reuse a validated IMS runtime across delegated native checks
- Expanded C and Rust inline documentation around Accept-header parsing and DOM traversal paths, including complexity and borrow-context rationale for high-branching logic
- Continued documentation pass across decompression/buffering and Rust FFI/parser hot paths, clarifying allocation bounds, amortized complexity, timeout checkpoints, and zero-copy charset decoding behavior
- Completed a broader doc pass: filled missing Rust function docstrings across converter/metadata/FFI modules and expanded C header comments for config/lifecycle entrypoints and filter-chain responsibilities
- Performed a consistency audit to align comments with implementation. Filled
  remaining Rust function docs and tightened C helper/header comments so
  interface intent, complexity notes, and behavior descriptions stay accurate.

### Fixed
- Hardened native E2E/runtime scripts so reusable `NGINX_BIN` paths are only reused when the runtime layout and module support are actually compatible
- Aligned Darwin native builds around a consistent `MACOSX_DEPLOYMENT_TARGET` to avoid mismatched static-library link warnings in verification flows
- Restored Darwin Rust target detection in the shared native-build helper after Linux libc-variant matching expanded the host key used by macOS smoke validation
- Fixed `markdown_stream_types` content-type validation so stricter `-Werror` official NGINX builds do not fail on `ngx_strchr()` pointer signedness/type checks
- Restored the Rust perf baseline artifact path resolution used by GitHub Actions so the benchmark job can locate repository corpus fixtures again
- Cleaned up SonarCloud maintainability findings in native E2E/integration scripts and top-level NGINX implementation include ordering without regressing native builds
- Synchronized architecture, testing, operations, security, status, and top-level README documentation with the refactored implementation and validation surface

## [0.2.1] - 2026-03-11

### Added
- CI jobs for clang compiler and AddressSanitizer/UndefinedBehaviorSanitizer smoke tests (`unit-clang-smoke`, `unit-sanitize-smoke`)
- SonarCloud Quality Gate Status badge in both English and Chinese READMEs

### Changed
- Updated documentation to reflect correct Rust minimum version (1.85.0+ for edition 2024)
- Corrected NGINX minimum version references across all documentation (1.24.0+)
- Added missing feature documentation references (CONTENT_NEGOTIATION.md, CACHE_AWARE_RESPONSES.md) to feature index
- Updated component README source layouts to match current file structure
- Removed placeholder migration notes for non-existent future versions from Operations guide
- Corrected `make test-nginx-e2e` references to actual `make test-e2e` target
- Added clang and sanitizer smoke test targets to testing documentation

### Fixed
- Rust minimum version requirement in all documentation (was 1.70.0+, now 1.85.0+ to match `edition = "2024"`)
- NGINX minimum version in CONTRIBUTING.md (was 1.18.0, now 1.24.0)

## [0.2.0] - 2026-03-06

This release expands runtime configurability, tightens module internals and validation infrastructure, and refreshes the documentation and release workflow around the current implementation.

### Added
- Variable-driven `markdown_filter` support using NGINX variables and complex values
- Phase-consistent `markdown_filter` decision caching so header and body processing do not re-evaluate divergent values mid-request
- Standalone runtime coverage for `markdown_filter` parsing, merge behavior, and cached decision handling
- `SKIP_ROOT_CHECK=1` support in `tools/install.sh` for Docker-oriented install flows
- `tools/build_release/Dockerfile.install-example` as a reference image for install-script-based packaging
- Simplified Chinese top-level README (`README_zh-CN.md`)
- Deployment examples guide under `docs/guides/DEPLOYMENT_EXAMPLES.md`
- Architecture documentation index and runtime references under `docs/architecture/`

### Changed
- Refactored the NGINX module's filter, conditional, auth, and header-handling paths into smaller helpers with a shared header-manipulation implementation used by production code and standalone tests
- Tightened authenticated-request cache-control rewriting so the module
  upgrades public cache directives to private while preserving stronger
  directives such as `no-store`.
- Reworked E2E proxy-chain validation to run the backend over TLS, and hardened integration/E2E runner scripts around that flow
- Hardened CI workflows, release build images, QA scripts, and Docker build context handling
- Refreshed the top-level README, component READMEs, guides, feature notes, testing docs, and FAQ to match the current runtime behavior and supported workflows
- Added clearer architecture, repository-structure, and request-path references so operational docs, implementation docs, and release notes describe the same system boundaries

### Fixed
- Normalized `markdown_filter` runtime parsing and helper behavior so variable-driven enablement resolves consistently across phases
- Restored const compatibility for stricter `-Werror` builds and addressed remaining Sonar/security-hotspot cleanup in core code and unit tests
- Hardened path and URL-scheme parsing utilities, bounded string handling in tests, and related helper code used by validation tooling
- Corrected installation and documentation details such as repository URLs, generated header paths, metrics fields, compression rollout guidance, and outdated placeholders
- Refreshed corpus fixtures and validation assets for better semantic coverage in tables, images, malformed HTML, and mixed-entity cases

## [0.1.0] - 2026-03-02

### Added
- Initial release of NGINX Markdown for Agents
- HTML-to-Markdown conversion via HTTP content negotiation
- Rust-based converter with memory safety guarantees
- NGINX filter module with C integration
- FFI bridge between Rust and C components
- Content negotiation based on `Accept: text/markdown` header
- Deterministic output for consistent ETag generation
- Security protections (XSS, XXE, SSRF prevention)
- Token estimation for LLM context management
- YAML front matter generation
- Charset detection and entity decoding
- Automatic upstream decompression (gzip, brotli, deflate)
- Cooperative timeout mechanism
- Configurable resource limits (size, timeout)
- Fail-open and fail-closed strategies
- Metrics collection and endpoint
- Conditional request support (ETag, If-None-Match)
- Cache-friendly Vary header handling
- Authentication-aware caching (Cache-Control: private)
- Comprehensive test suite (unit, integration, E2E)
- Property-based tests for core invariants
- Complete documentation set:
  - Build instructions
  - Installation guide
  - Configuration reference
  - Operations guide
  - Feature documentation
  - Testing documentation
- Comprehensive documentation improvements
- Configuration example templates in `examples/nginx-configs/`
- Quick verification section in README
- Common issues quick reference guide
- Enhanced Rust converter README with usage examples
- CONTRIBUTING.md with development guidelines
- This CHANGELOG.md file

### Changed
- Improved README structure for better user experience
- Enhanced documentation navigation and cross-references
- Standardized project license declarations to BSD-2-Clause across repository docs and component metadata
- Aligned GitHub repository metadata baseline (description/topics/labels) for issue triage and discoverability
- Installer now auto-wires runtime configuration by generating module loader and markdown-enable snippets, with `nginx -t` validation and manual fallback guidance only when needed
- Installer now supports both absolute and relative module load styles (for example `load_module /usr/lib/nginx/modules/...` and `load_module modules/...`) based on detected NGINX build metadata

### Configuration Directives
- `markdown_filter` - Enable/disable conversion
- `markdown_max_size` - Maximum response size limit
- `markdown_timeout` - Conversion timeout
- `markdown_on_error` - Failure strategy (pass/reject)
- `markdown_flavor` - Markdown flavor (commonmark/gfm)
- `markdown_token_estimate` - Token count header
- `markdown_front_matter` - YAML front matter generation
- `markdown_on_wildcard` - Wildcard Accept header handling
- `markdown_auth_policy` - Authentication policy
- `markdown_auth_cookies` - Authentication cookie patterns
- `markdown_etag` - ETag generation
- `markdown_conditional_requests` - Conditional request support
- `markdown_log_verbosity` - Module log verbosity
- `markdown_buffer_chunked` - Chunked response buffering
- `markdown_stream_types` - Streaming content type exclusions
- `markdown_metrics` - Metrics endpoint

### Supported Platforms
- macOS (Apple Silicon and Intel)
- Linux (x86_64 and aarch64)
- NGINX 1.24.0+
- Rust 1.91.0+

### Known Limitations
- Full-buffer conversion only. The module excludes streaming content types.
- Requires uncompressed or automatically decompressed HTML input
- Some complex HTML structures may not convert perfectly
- Performance overhead for large documents

## Version History

### Version Numbering

This project uses Semantic Versioning:
- MAJOR version for incompatible API changes
- MINOR version for backwards-compatible functionality additions
- PATCH version for backwards-compatible bug fixes

### Upgrade Notes

#### Upgrading to 0.6.2

- **Dynconf snapshot isolation**: locations with `markdown_dynamic_config off`
  no longer consume the global dynconf snapshot. Operators need no
  configuration change. Behavior is more isolated for non-dynconf locations.
- **Reload retry contract**: if the watcher detects a dynconf file change but
  the reload fails, it retries on the next poll cycle regardless of mtime
  change detection. Operators need no configuration change.
- **Unknown-key atomic rejection**: unrecognized keys in the dynconf file
  now cause `NGX_ERROR` (entire file rejected) instead of `NGX_DECLINED`
  (silent ignore). The watcher now rejects previously accepted files with
  unknown keys. Remove any non-standard keys from your dynconf files.
- **Startup apply of existing dynconf file**: if a dynconf file exists at
  startup, the module parses and applies it immediately. Previously the first
  apply waited for the first timer poll cycle.

#### Upgrading to 0.5.0

- **Rust MSRV raised from 1.87 to 1.91.** The streaming engine uses
  `str::floor_char_boundary` (stabilized in 1.80) and other APIs that require
  Rust 1.91+. Update your toolchain before building.
- All new streaming directives (`markdown_streaming_engine`,
  `markdown_streaming_on_error`, `markdown_streaming_shadow`,
  `markdown_streaming_budget`) default to **off / safe values**. With no
  configuration changes, runtime behavior is identical to 0.4.x.
- New `make harness-check` and `make harness-check-full` targets are available
  for validating repo contracts and release-gate documents. They are optional
  for runtime-only contributors.
- The `nginx-markdown-converter` crate version is now `0.5.0`.

#### Upgrading to 0.4.1

- This is a patch release with no directive or runtime behavior changes.
- If you vendor `Cargo.lock`, refresh it to pick up the `rand` `0.9.3` security fix.

#### Upgrading to 0.4.0

- New `markdown_metrics_format` directive defaults to `auto` (JSON), preserving 0.3.0 behavior. Set to `prometheus` to enable Prometheus text exposition format.
- All new configuration directives have safe defaults that preserve 0.3.0
  behavior. Operators need no configuration changes for upgrading.
- Parser path optimizations are transparent — output is equivalent to 0.3.0 for all inputs.
- Decision reason codes are now included in logs at `info` verbosity and above. Adjust `markdown_log_verbosity` if needed.

#### Upgrading to 0.3.0

- `MarkdownOptions` C ABI has changed: `max_buffer_size` is now unconditionally present. External callers must regenerate bindings and set the field to 0 when the incremental feature is not in use.
- The release moves `fullbuffer_path_hits` and `incremental_path_hits` to the
  end of `ngx_http_markdown_metrics_t`. If you use shared-memory metrics, a
  graceful reload is sufficient. No data migration is necessary.
- The `incremental` feature is off by default. Enable it with `--features incremental` when building the Rust converter to use the new `markdown_large_body_threshold` directive.
- `X-Forwarded-Host` and `X-Forwarded-Proto` headers are no longer trusted by
  default for base URL construction. If NGINX sits behind a trusted reverse
  proxy that sets these headers, add `markdown_trust_forwarded_headers on;` to
  restore the previous behavior. Without this directive, the module uses only
  the NGINX request schema and server header.

#### Upgrading to 0.2.0

This release introduces no public directive renames. If you relied on older
documentation, review the updated guides for clarified installation paths,
compression rollout guidance, metrics fields, and architecture references.

#### Upgrading to 0.1.0

This is the initial release. No upgrade path from previous versions.

### Deprecation Notices

None at this time.

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines on contributing to this project.

## Support

For issues, questions, or feature requests, please use the repository's issue tracker.

## License

This project uses the BSD 2-Clause "Simplified" License (`BSD-2-Clause`).
