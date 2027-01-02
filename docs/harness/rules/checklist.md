# Domain checklists and verification

Use the sections for the areas you change. Recheck any new boundary or risk.
Run the applicable checks after implementation. Keep the required gates for
each affected domain.

## Pre-output Checklist (domain-grouped)

Applies-to codes: **C** = nginx-module/src, **T** = tests/unit, **R** = rust-converter, **S** = shell, **P** = python, **D** = docs

**Streaming & Backpressure** (C)
- NGX_AGAIN resume honors chain ownership: module-owned chains persist; downstream-owned chains drain with NULL; last_buf never overwrites pending data [1]
- NGX_AGAIN call-site audit: every call to a known NGX_AGAIN-returning API must branch NGX_AGAIN explicitly and never fold it into the NGX_ERROR path or an immediate return; `bash tools/harness/detect_ngx_again_call_sites.sh` — blocking harness-tooling CI check via `make harness-security-checks` for selected `harness_tooling` paths, and a local full-gate check [64]
- Fail-open return codes correct; replay buffer init/append failure → precommit_error [2,38]
- failopen_completed prevents duplicate finalize; failopen_count after downstream NGX_OK or NGX_DONE; uniform across ALL fail-open paths (streaming, buffered, buffer-init/append, header filter) [38]
- UTF-8 tails preserved across chunk boundaries; flush at EOF; streaming tokenizer discard_bom=false; strip stream-start BOM in converter [4]
- Full-buffer and streaming gzip/deflate/Brotli preserve codec/member lifecycle; streaming state survives arbitrary chunks and backpressure resumes; gzip member resets keep response-wide budgets; the module rejects truncated final streams/members; tests match production routing/formats [44]
- Terminal-sent latch must not be set on NGX_AGAIN; latch only after successful downstream return [47]
- Verify decoder feed, finish and resource failures after commit send no terminal buffer and record no successful delivery [47]
- Header-chain NGX_AGAIN publishes delivery/commit latches, defers success-only delivery metrics, and resumes body output without re-invoking the header chain [72]
- Auth Cache-Control commit failure routes through precommit_error; multi-header aggregation checks any_public before has_private [51]
- Derived-state reconciliation on multi-context drain: ALL derived state reconciled for EVERY popped context [52]

**Memory & Budget** (C, R)
- All budgets enforced; auxiliary buffers freed on all exits [3]
- No unbounded allocations; pool-preferred [Baseline]
- Resizable buffers (buffer.data, scratch, growable decompression buffers) use ngx_alloc/ngx_free exclusively; fixed-size pool-lifetime decompression workspaces may use ngx_pnalloc/ngx_pfree [43]
- Every ngx_alloc-backed buffer has matching ngx_free on all exit paths [43]

**Observability & Metrics** (C, R, D)
- New metrics: complete lifecycle (struct→snapshot→renderer→write site) [8,23]
- New reason codes: definition + accessor + log_decision() callsite [7,23]
- Gauge at correct event; NGX_AGAIN not success; delivery ≠ decision counters [8,23]
- Cross-boundary metrics: verify complete producer→consumer chain [23]
- Multi-path exit: symmetric success/failure metrics on every path [23]
- Metric names match actual semantics; unit suffix matches resolution [8]
- Format string specifiers match argument list in all renderers (count and type) [8]
- ngx_log_debugN / ngx_log_errorN suffix digit matches actual argument count [8]
- `bash tools/harness/detect_ngx_log_arg_count.sh` — blocking harness-tooling CI
  check via `make harness-security-checks` when the `harness_tooling` path
  filter selects the change; also required locally for the full gate [8]
- v1 metrics renderer partitions conversion failures without double counting:
  `conversions_failed = failed_open + failed_closed + aborted`; `failed_open`
  reads `results.failopen_count`; derived `failed_closed` deducts
  `failopen_count` and (streaming build) `terminal_aborted_total`; `aborted`
  reads `terminal_aborted_total`, never the per-path counter
  `streaming_failure_postcommit_abort`; every classified outcome deducted
  before the saturating floor; `aborted = 0` only in the non-streaming build;
  `PYTHONPATH=. python3 tools/harness/detect_metrics_event_conservation.py` —
  blocking harness-tooling CI check via `make harness-security-checks` for
  selected `harness_tooling` paths, and a local full-gate check [67]

**FFI & Cross-Language** (C, R)
- Rust struct changes → both C headers + all init sites + cleanup helpers [15]
- Prefer helper functions over literal FFI struct init [15]
- Read foreign-owned struct fields BEFORE free/release [15]
- FFI error code classification covers all header-defined codes [15]
- FFI operations validate NULL/empty key inputs; guards on both sides of FFI boundary; NULL/empty-input test coverage [46]
- Zero-length value (value_len==0): C-side sets target field to NULL/0, not a zero-length pool alloc [46]
- Non-trivial Rust FFI exports wrapped in catch_unwind; panic returns error code, not UB [15]
- Fail-closed fallback: FFI output struct initialized to safe default before catch_unwind [15]
- Atomic write after catch: closure computes return values; fields written only after Ok [15]
- FFI resources managed by Drop guards within catch_unwind for panic safety [15]
- FFI enums use explicit #[repr(u8)] / #[repr(i32)] for layout safety [15]
- FFI handle consumed after safe_finish/free — no pointer reuse after consumption [15]
- cbindgen header drift: run make check-headers after Rust FFI changes [15]
- FFI fat-pointer safety: use as_mut_ptr + mem::forget for slice ownership transfer; empty results return NULL [53]

**C Safety** (C)
- No implicit declarations; narrowing cast needs bounds check + overflow path [24]
- Const-correctness; no const-dropping casts; no macro-shadow declarations [24]
- Forward declarations match definitions (same changeset) [24]
- Forward declarations appear after all typedefs they reference; at file scope [24]
- NOSONAR annotations include reason + rule ref; bare `/* NOSONAR */` forbidden; only for NGINX API contract [24]
- `bash tools/harness/detect_nosonar_discipline.sh` — blocking harness-tooling CI
  check via `make harness-security-checks` for selected `harness_tooling` paths;
  also required locally for the full gate [24]
- No unguarded ops on NULL/uninitialized/invalid values [Baseline]
- Whole-struct initialization for stack config-holder types (`ngx_conf_t` and module config-holder structs): fully zeroed (memset/zero-init/init helper) before any field assignment; `bash tools/harness/detect_uninitialized_stack_struct.sh` — advisory local gate [65]
- Orphan comment closers: every */ must have a matching /*; `python3 tools/harness/detect_orphan_comment_close.py` — blocking harness-tooling CI check via `make harness-security-checks` for selected `harness_tooling` paths, and a local full-gate check [56]
- Access control before method handling: handlers rejecting unsupported methods (405) must evaluate access control before the method-rejection branch; `python3 tools/harness/detect_access_before_method.py` — advisory local gate [68]
- #ifdef-guarded function visibility: code outside must not reference functions declared inside #ifdef GUARD. `bash tools/harness/detect_ifdef_guard_visibility.sh` — blocking harness-tooling CI check via `make harness-security-checks` for selected `harness_tooling` paths, and a local full-gate check [57]

**NGINX Idioms** (C)
- Full ngx_list_part_t chain iteration (part→next) [28]
- Flag clearing after gated op succeeds [29]
- NUL-terminate ngx_str_t before C API calls; length-bounded matching [30]
- Cross-TU field visibility: shared headers for multi-file consumers; sentinel consistency [30]
- effective_conf NULL-safe access; cross-TU field visibility; sentinel consistency [45]
- NGX_DONE terminal: return immediately after finalize_request; callers check NGX_DONE [39]
- Multi-step header modification atomic: abort on first failure; no partial apply [39]
- Bounded transaction snapshots: capacity overflow fails before mutation; never silently truncate rollback state [39]
- Header lookup/iteration filters hash==0 (invalidated) entries [40]
- Content-Type OWS separator accepts HTAB; trailing OWS excluded before parameter comparison [50]
- Hardcoded HTTP status in reject paths: return conf->error_status instead of NGX_HTTP_BAD_GATEWAY; `bash tools/harness/detect_hardcoded_http_status.sh` — advisory [59]
- Representation-change metadata completeness: Trailer declaration invalidation implies `ngx_http_markdown_clear_trailers()` in the same function; mirror pairs (`last_modified_time`/`last_modified`, `content_type_lowcase`/`content_type_hash`) strip together or explicitly invalidate via `ngx_http_markdown_invalidate_headers`; reuse shared helpers on every representation path (fullcov, stream commit, 304, HEAD); `python3 tools/harness/detect_representation_metadata_clearing.py` — blocking harness gate [69]

**Static Configuration & Effective View** (C, T)

- Explicit static fields set the block-mask and propagate to child levels; the mask follows the configuration tree so unset fields stay open at more specific levels [71]
- Request-path reads go through the `effective_conf` view (NULL-safe with a documented `conf->` fallback); cross-TU fields live in shared headers; sentinels stay consistent [45]
- (The 0.9.2 convergence retired the runtime hot-reload overlay; Rules 34/35 are historical only. See docs/harness/rules/dynconf-snapshot.md.)

**HTML Sanitizer & Output Safety** (C, R, D)
- Void elements self-closing; skip-mode name-aware [5]
- In-link markers accumulated; code-block raw/fence state preserved across text-event boundaries; media URL extraction [6]
- Streaming code fence language identifier buffered across text-event boundaries; language- prefix matching [6]
- Implied or batched structural closures unwind inner-to-outer before enclosing block state [6]
- Link/URL escaping at every emission site; reject control chars [27]

**Testing & Coverage** (C, T, R)
- Every bug fix has regression test; cross-boundary + malformed cases [14]
- Harness detector fixes ship adversarial fixtures reproducing the defect shape plus a clean-fixture false-positive guard; detector scans stay runtime-bounded [14]
- No dead stores; loop vars in for; every var consumed by assertion [16]
- Side-effect tests drive outcome through production branching, not manual mutation [14]
- Rust: no unused helpers; #[cfg(feature)] import safety; doctests by visibility [22]
- Coverage: 80% aggregate (90% critical paths) [25]
- E2E nginx.conf: explicit `markdown_streaming` matching test intent; no implicit auto + blocking directive [60]

**Verification Resource Ownership** (C, T, R, S, P)
- Isolate verification processes, configuration, and files from existing host resources [14]
- Prove ownership before cleanup. A PID alone is insufficient after process exit [14]
- Verify production cleanup before fixture teardown. Cover errors, handled signals, and assertion failures [14]

**Shell** (S)
- Use `[[` for all conditional tests (not `[`); case has default `*)`; messages to stderr; explicit return; usage matches flags [18]
- macOS bash 3.2 compatible; no GNU-only flags; empty array expansion safe under set -u [11]
- Merge nested `if` without `else` into compound `&&` conditions [18]
- Never read `$?` inside a negated conditional body (`if ! cmd; then rc=$?` reads the negated status); capture with `cmd || rc=$?`; `bash tools/harness/detect_shell_hygiene.sh` pattern (f) — blocking harness gate [11,18]
- No unsanitized path interpolation [12]
- A comment immediately after a backslash continuation must not swallow the
  next option or value; scan root, component, test, example, packaging, tool,
  and ClusterFuzzLite shell surfaces plus workflow `run:` blocks, and fail
  closed on missing, unreadable, or malformed inputs. `python3
  tools/harness/detect_continuation_comments.py` — blocking save/commit/CI gate
  and detector regression test in `tools/harness/tests/test_detect_continuation_comments.py` [73]

**CI/Workflows** (CI)
- Workflow env-var liveness: every run block must define each `$VAR` it references in step/job/workflow env, an earlier `GITHUB_ENV` export, or the run block itself. Step-local `env:` is invisible to later steps. Empty matrix collections fail the prepare step. `PYTHONPATH=. python3 tools/harness/detect_workflow_env_liveness.py` — blocking harness gate and pre-commit hook [13]
- GitHub Actions pinned to immutable SHA, download checksums verified [13]
- Artifact-producing builder images use reviewed multi-architecture manifest
  digests, not mutable tags, external source/tool bytes are checksum-verified
  before extraction or execution [13]
- Release source builds require a full reviewed commit ID and verify the fetched
  commit exactly before executing repository code [13]
- Workflow input injection: route ${{ inputs.* }} through env: before use in shell run blocks. `bash tools/harness/detect_workflow_input_injection.sh` — blocking harness-tooling CI check via `make harness-security-checks` for selected `harness_tooling` paths, and a local full-gate check [58]
- Workflow secrets are step-scoped to their minimal consumer. Repository build,
  test, setup, and coverage steps must not inherit unrelated credentials [48]
- Validator/gate regex patterns match actual struct field paths [13]
- Release/package workflows preserve one canonical module `.so` filename across
  NGINX build output, packaging metadata, load snippets, smoke tests, docs, and
  install-layout gates. Package-format-specific module directories must match
  the target nginx.org package `--modules-path` (for example RPM `/usr/lib64`
  versus DEB `/usr/lib`) [13]
- Every NGINX source version requested by release workflows or release
  Dockerfiles has a checked-in checksum, package artifact producer/consumer
  names match exactly, and architecture-specific smoke tests run on matching
  runner architecture [13]
- Release workflows that perform binary symbol validation must explicitly
  install the tool package that provides the validator (`binutils` for `nm`)
  and fail early with a clear preflight check if the binary is unavailable [13]
- Shell-based release symbol validation running under `pipefail` must not put
  whole-archive `nm` directly in each per-symbol grep pipeline, capture or
  normalize the symbol table once, tolerate non-fatal per-member archive
  diagnostics, and fail only when the captured symbol table is empty or a
  required exported symbol is absent [13]
- The release build must emit native target objects for Rust static libraries
  that pass GNU binutils validation and link into the NGINX C module so the
  target `nm`/linker can inspect them. Do not enable an LTO/archive format that makes
  required exported FFI symbols invisible to the release validation toolchain
  unless the workflow also installs and uses a compatible symbol validator and
  linker for that format [13]
- Release Rust builds must use a repository-pinned toolchain synchronized with
  `components/rust-converter/Cargo.toml` `rust-version`, release workflows must
  not silently float on `stable` when the crate requires a specific compiler
  version [13]
- All workflows capable of producing release package artifacts must apply the
  same Rust release build invariants: `--locked`, intended feature set,
  explicit target triple, and the matching target output directory. If a
  workflow stays only for compatibility, mark it as non-canonical and
  gate that status explicitly [13]
- Standalone package workflows use the canonical package name and install
  layout, run `check_install_layout.sh` before upload, and do not ask RPM SPECs
  to rebuild when the workflow source tarball contains only a prebuilt module
  payload [13]
- Container jobs with Bash-only syntax set `defaults.run.shell: bash` or
  equivalent step-level `shell: bash` before relying on bashisms [13]
- Release Dockerfiles that copy and execute repository scripts install every
  interpreter named by those scripts' shebangs before first execution, or
  invoke only scripts valid for the base image's guaranteed shell. The image
  build must install `bash` in the same stage before any minimal image assumes
  `/usr/bin/env bash` exists [13]
- Package dependency constraints must either use distro-resolvable package
  versions/EVRs or non-exact version floors. Do not exact-match a naked
  upstream NGINX source version when distro packages append release suffixes
  or epochs. Prebuilt dynamic-module packages must constrain the supported
  NGINX minor ABI range with both a floor and an exclusive next-minor ceiling
  unless a separate install-time ABI check is the only supported guard [13]
- RPM constraints for nginx.org `nginx` packages must use an epoch-aware,
  distro-satisfiable floor and rely on the package preinstall ABI branch guard
  plus smoke tests for the upper-bound check when nginx.org epochs vary across
  minor branches [13]
- Standalone package workflows must validate user-supplied package versions
  before using them in paths, package metadata, RPM macros, or artifact names
  [13]
- Package smoke tests must select external package repositories from the
  detected target distro family. Do not route Amazon Linux through CentOS
  repository paths [13]
- Container-job package smoke images must include the tools required before
  the first workflow step runs, including `tar` or `git` for `actions/checkout`.
  When a minimal image lacks checkout prerequisites, the release job must test
  it through a host-checkout plus `docker run` smoke pattern instead of running
  it as the job container [13]
- Tag release gates in GitHub Actions must run only repository-owned validators
  and artifacts available in a clean CI checkout. Do not call legacy or
  local-spec validators that require user-local Kiro/spec directories unless
  the repository checks in those inputs or the release job downloads them first
  [13]
- When newer release gates reuse prior-version validators, assertions about
  the active project version, package version, or release line must
  come from the caller. Prior-version validators may keep their
  standalone defaults, but they must not fail a newer release gate solely
  because `Cargo.toml`, package metadata, or chart metadata has advanced to the
  newer release version [13]
- Compatibility-matrix consumers use `tools/release-matrix.json`; release
  evidence consumers use `docs/releases/release-matrix.json`. Each must use
  its source file's current checked-in schema. If either schema changes,
  update all active consumers in the same change set, and do not leave stale
  aliases such as `matrix`, `nginx`, `os_type`, or `support_tier: full` in
  consumers of the canonical `entries`/`nginx_version`/`libc` contract [13]
- Release package build environments must not require a newer glibc than any
  supported smoke-test/runtime distro for the same artifact family, build Linux
  module artifacts on the oldest supported glibc baseline or split artifacts by
  distro family [13]
- Package maintainer scripts must accept the lifecycle arguments passed by each
  target package manager, including RPM numeric `%post` arguments, and must not
  fail an install only because an advisory post-install script received an
  unfamiliar lifecycle argument [13]
- Public install docs must distinguish the currently published package channel
  from planned channels. Do not present bare APT/YUM repository install commands
  as available until the repository URL, signing key, and release workflow are
  real and validated, when only GitHub Release DEB/RPM artifacts exist, document
  artifact download plus checksum verification instead [13]
- Local K8s smoke tests that deploy stock images must disable module-specific
  NGINX directives, use an explicit kind kube-context for every Helm/kubectl
  operation, count structured pod fields without collapsed one-line jsonpath
  output, and avoid deleting clusters that existed before the test [13]
- Helm charts that support optional dynamic modules must keep stock-image
  defaults renderable without module directives, require an explicit in-image
  module path when any module directive family turns on (including metrics),
  and must not derive implicit `hostPath` mounts from module paths. Use explicit
  opt-in extra volume values for custom mounts instead [13]
- Static security workflows must not duplicate CodeQL's C/C++ and Rust SAST
  coverage. Use focused supplemental gates for workflow linting, shell safety,
  secret scanning, high-confidence Semgrep rules, and Rust dependency/license
  policy, keep third-party actions pinned to immutable SHAs and keep PR checks
  lightweight [48]
- Local secret scans must cover Git-tracked worktree content, including tracked
  edits, while excluding ignored adapter state, caches, and other files that
  cannot enter a clean release checkout. Omit tracked paths that are absent due
  to worktree deletions, and preserve NUL-safe filename handling when
  materializing the tracked scan scope [48]
- Supply-chain visibility workflows such as Trivy, SBOM generation, and
  OpenSSF Scorecard may run on PR, push, schedule, and manual triggers, but
  remain report-oriented unless a specific blocking threshold gets adopted. Do
  not describe them as hard blocking gates without documenting the
  runtime/noise tradeoff and enforcing threshold semantics [48]
- Local Trivy scans must exclude Git-ignored adapter state and generated
  reports (including `.kiro/`, `.codeartsdoer/`, and `build/`) so local-only
  files and prior SBOM output cannot create findings or memory pressure [48]
- Runnable CI and example Dockerfiles must end with a non-root `USER`. NGINX
  images must also listen on an unprivileged port and move PID/temp paths to
  locations writable by that user. A scanner-only `USER` declaration that
  breaks container startup is forbidden [48]
- Deployable Basic Auth examples must use an SSL listener or a loopback-only
  backend behind a mandatory co-located TLS terminator. Credential-bearing
  client examples must use HTTPS [48]
- Release artifact path traversal protection: validate manifest filenames resolve within artifact directory before accessing [54]
- Homebrew formula SHA-256 hashes the exact bytes served by its declared URL.
  The downloaded tag archive's normalized content must equal a local
  `git archive` of the resolved tag commit. Formula source, version, and archive
  identity derive from that commit. Version stanza precedes sha256. Nginx
  version derives from dependency metadata. Formula gate and release verify use
  the same audit standard [13]

**Python** (P)
- Binary prerequisites validate executability [19]
- Path containment uses canonical targets after symlink resolution. CLI-derived
  executables must match a fixed canonical allowlist before subprocess use [33]
- Single-artifact CLI tools should emit stdout for caller redirection instead
  of accepting an unnecessary caller-controlled write path [33]
- Config nesting matches code; accept both key names [8b]
- Harness checks affect pass/fail, not INFO-only [19]

**Docs & Tooling** (D)
- Keep `AGENTS.md` within 32 KiB. Check links, rule ownership and detector
  mappings with `make harness-check` [36]
- Metric names match emitted keys; Accept header in verification commands [9]
- No regex with overlapping quantifiers [10]
- C examples use C99+; markdown escaping in examples [27]
- Workflow/script/dependency security docs must mention the matching local
  targets (`make security-static`, `make supply-chain`) and whether the gate is
  PR-blocking or report-oriented visibility [48]
- THIRD-PARTY-NOTICES must stay in sync with resolved dependency versions;
  add/remove/update entries in the same changeset as Cargo.lock changes; keep
  every sub-workspace Cargo.lock aligned with the baseline converter lock
  (only `CROSS_LOCK_ALLOWED_DIVERGENCES` may differ); verify with
  `python3 tools/ci/sync_dependency_surfaces.py --check`; dependabot PRs
  receive the sync commit from `.github/workflows/dependabot-sync.yml` [49]
- Docs style at write time: run the changed-file writing-style gate before
  committing docs (`python3 tools/docs/check_writing_style.py --changed`,
  wired as `docs-style-changed` pre-commit hook); do not defer to review [63]

**Naming and documentation** (C, T, R, S, P)
- Apply [Rule 26](naming-docs.md) to public contracts and non-obvious logic.
  Check all shared fields and variants, including those crossing the FFI.
  Check shell argument, output and exit conventions that callers rely on.
  Preserve framework names, units and test divergence notes.

**Repository Hygiene** (all surfaces)
- No scratch/temporary files in commits: one-off analysis scripts, PR
  drafts, editor/system junk are forbidden; root-level `*.py`/`*.sh`
  forbidden except documented external contracts (`build.sh`);
  `python3 tools/harness/detect_scratch_files.py` (blocking harness gate),
  `--staged` mode in `.pre-commit-config.yaml` [70]

Resolve conflicts with these requirements before implementing the change.

## Before declaring completion

Follow evidence-first verification (no completion claim without fresh command output):
- Docs/tools changes: `make docs-check` (including the changed-file style
  regression gate); run `make docs-style-check-baseline` for the repository-wide
  warning budget during full harness or release validation.
- Release-gate tooling: `make release-gates-check`
- Release gates 0.8.x: `make release-gates-check-08x` (canonical 0.8.x patch-line entry, `release-gates-check-080` is the compatible original name)
- Release gates: `make release-gates-check-092` (consolidated 0.9.x regression/compatibility checks, blocking performance evidence against the frozen hey reference and, in CI dual-layer mode, three-round alternating same-runner paired median comparison, public-surface drift, schema drift, reason-codegen, version consistency, release matrix, and candidate-bound evidence)
- Public-surface changes: `make public-surface-drift-check` (FFI/exported-symbol inventory drift vs checked-in public-surface-inventory.json)
- Schema changes: `make schema-drift-check` (projects the canonical `schemas/metrics-v1.registry.json` contract plus the diagnostics schema into versioned artifacts, then validates them against the renderer; the 0.9.2 convergence removed the dynconf precedence schema; override the artifact line with `SCHEMA_RELEASE_VERSION=MAJOR.MINOR.PATCH`, wired into release-contract-check and CI release-contract-gates)
- Reason-code changes: `make reason-codegen-check` (reason registry vs generated code, error classification coverage)
- Release matrix changes: `make release-matrix-check` (canonical docs/releases/release-matrix.json vs the checked-in schema; ABI/feature digest binding, fail-closed on aliases)
- Observation workflows: `.github/workflows/nightly-observation.yml` and
  `.github/workflows/weekly-observation.yml` (report-oriented, pinned SHAs,
  minimal secrets)
- Candidate freeze / release evidence changes: `make release-candidate-evidence-check`, `make artifact-registry-check`, `make release-evidence-manifest-check` (generic pre-freeze gates; FIXTURE=... runs checked-in positive/negative fixtures and is gate regression coverage only, never candidate evidence)
- Fuzz/soak qualification gates: `make test-rust-fuzz-qualification` (15 min or 100k executions per blocking target, whichever is later), `make test-e2e-rust-soak` (30 min at concurrency 16 with RSS/memory/latency recording). FIXTURE mode as above
- Performance evidence check: `make perf-evidence-check` (non-blocking, module benchmark harness, report-only)
- Rust converter/streaming changes: `make test-rust`
- Rust example/benchmark changes: `cargo check --all-targets` in the crate
  directory to catch edition-specific errors (examples are only compiled
  with `--all-targets`, not the default `cargo check`).
- Streaming parser/sanitizer/error-path changes: `make test-rust-fuzz-smoke`
- NGINX C module changes: `make test-nginx-unit`
- Local GCC parity gate: C test/module changes must pass the unit suite under real GCC before push (`make test-c-unit-gcc`, Ubuntu GCC in Docker); local `gcc` on macOS is an Apple clang alias that masks GCC -Werror hard errors and GCC -O0 uninitialized-stack crashes [66]
- C module production source changes: `make coverage-c` (verify coverage bar)
- Rust converter production source changes: `make coverage-rust` (verify coverage bar)
- Streaming runtime/e2e changes: `make verify-chunked-native-e2e-smoke` (or stronger profile when required, requires `NGINX_BIN` pointing to a locally-compiled NGINX binary with the module loaded)
- Encoding-chain/decompression E2E changes: `make verify-encoding-chain-e2e` (requires `NGINX_BIN` pointing to a locally-compiled NGINX binary with the module loaded)
- Python harness/tooling complexity changes:
  `PYTHONPATH=. python3 tools/harness/detect_python_complexity.py`
  and `python3 -m pytest tools/harness/tests/test_detect_python_complexity.py -q --tb=short`
  (Rule 17)
- C, Rust, Python, or Shell source changes: `make complexity-check` (Rule 17)
- Rust test/source files: avoid byte-char literals (`b'X'`) and `&[` reference-array
  expressions in test bodies — the lizard parser miscounts braces in those
  constructs and reports false length violations for unrelated functions.
  Use `88u8`-style values and `.as_slice()` arrays instead (Rule 17)
- C module volatile/atomic usage changes: `bash tools/harness/detect_volatile_atomic.sh` (Rule 42)
- Workflow, shell, secret-scan, Semgrep, or Rust dependency policy changes:
  `make security-static` (Rule 48)
- Supply-chain workflow, SBOM, Trivy, or Scorecard changes: `make supply-chain`
  when local tools are available, otherwise run the feasible subtargets and
  report missing tools exactly (Rule 48)
- New `#[ignore]` tests introduced in this change: run targeted
  `cargo test ... -- --ignored` at least once and report result.
- If warnings were part of the task or findings, include the exact warning
  sweep command(s) and whether residual warnings remain.

If the full suite is too heavy for the current scope, run the narrowest relevant target set. Explicitly report what was not run.

Once the applicable checks pass, finish the task. Repeat or broaden checks
only for new edits, failures, or unresolved risks. Preserve required regression,
GCC parity, and coverage gates for the surfaces they govern.
