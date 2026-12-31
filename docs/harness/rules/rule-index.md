# Rule Index

Use the [domain map](README.md) to find the full rules and verification commands.
Keep detector paths in the table in sync with `rule_checks` in the
[routing manifest](../routing-manifest.json).

| Rule | Domain File | Summary |
|------|-------------|---------|
| 1 | streaming-backpressure | Resume NGX_AGAIN according to chain ownership; never duplicate or overwrite pending data |
| 2 | streaming-backpressure | Correct return codes in fail-open branches; do not advance unconsumed buffer positions; cross-ref Rule 38 for replay buffer |
| 3 | memory-budget | Enforce all budgets; free auxiliary buffers on all exits; track peak memory |
| 4 | encoding-charset | Preserve incomplete UTF-8 tails across chunks; flush decoders at EOF |
| 5 | html-sanitizer | Void elements self-closing; skip-mode name-aware; nesting-depth saturation-safe |
| 6 | html-sanitizer | In-link markers accumulated; structural closures unwind inner-to-outer; code-block raw/fence state preserved across text-event boundaries; blockquote consistent; URL extraction includes media elements |
| 7 | observability-metrics | Explicit skip-reason mapping; reason-code tests aligned; new reason codes need log_decision() callsite |
| 8 | observability-metrics | Fail on truncation; SHM layout version; non-overlapping Prometheus families; every metric has runtime write; delivery counters after success; format string argument matching |
| 8b | observability-metrics | Config nesting matches code; consumer accepts both key names; combined report reads streaming_metrics first |
| 8c | observability-metrics | Same denominator for all averages; same inclusion predicate for numerator and sample count |
| 9 | docs-tooling | Keep Quick Start/validators consistent; metric names match emitted keys; Accept header in verification commands |
| 10 | parser-regex | No overlapping quantifiers; prefer deterministic parsing; AST-based detection with scope-aware binding model (lexical del, compiled-pattern reassignment, function/lambda default+decorator evaluation scope) and shell argument semantics (PCRE flags separated from pattern options, boolean/required-value/unknown option contracts, pattern-file resolution with repo-root boundary validation) via `make regex-security-check` |
| 11 | shell | macOS bash 3.2 compatible; no GNU-only flags; null-delimited traversal; empty array expansion under set -u |
| 12 | security-cwe | Sanitize metadata-derived paths; never interpolate untrusted values |
| 13 | ci-gating | Update workflow path filters; pin Actions and release builders; verify downloads before use; bind release metadata to one immutable source |
| 14 | testing-coverage | Every bug fix needs regression tests; cover boundaries and malformed inputs; consume parameterized inputs; isolate verification resources and prove cleanup ownership |
| 15 | ffi-crosslang | Rust FFI changes → update all boundaries; prefer helpers over literal init; read before free |
| 16 | testing-coverage | No dead stores; loop vars in for; every var consumed by TEST_ASSERT |
| 17 | complexity | Keep function complexity at/below threshold; extract helpers; prefer early-return; run `make complexity-check` for C/Rust/Python/Shell |
| 18 | shell | case has default; `[[` over `[`; messages to stderr; explicit return; merge nested if; usage matches flags |
| 19 | python-tooling | Binary prerequisites validate executability; harness checks affect pass/fail |
| 20 | testing-coverage | Don't mark tasks complete without verification; generate artifacts and verify shape |
| 21 | warnings-triage | Treat warnings as triage items; prefer fixing over blanket allow |
| 22 | testing-coverage | No unused helpers; #[cfg(feature)] import safety; doc comments no blank lines; doctests by visibility |
| 23 | observability-metrics | Complete metric lifecycle; gauge at correct event; delivery ≠ decision counters; cross-boundary chain; symmetric exit paths |
| 24 | c-safety | No implicit declarations; narrowing needs bounds check; const-correctness; no macro-shadow; NGINX callback const exception |
| 25 | testing-coverage | 80% aggregate coverage; 90% for critical paths |
| 26 | naming-docs | Meaningful names; block comments; inline comments explain why |
| 27 | html-sanitizer | Escape link labels/destinations; reject control chars in URLs; validate forwarded headers |
| 28 | nginx-idioms | Full ngx_list_part_t chain iteration; aggregate before branching |
| 29 | nginx-idioms | Clear flags after gated op succeeds, not before |
| 30 | nginx-idioms | NUL-terminate ngx_str_t before C API calls; EOF last-line handling; cross-TU visibility; sentinel consistency |
| 31 | nginx-idioms | After merge: verify compile, diff --check, function count, no duplicates |
| 32 | security-cwe | ssize_t→size_t needs non-negative check; overflow guard on addition |
| 33 | security-cwe | Canonicalize Python paths before containment; allowlist CLI executables |
| 34 | dynconf-snapshot | RETIRED (0.9.2 convergence): governed the removed runtime hot-reload snapshot; superseded by the static Rule 45. Number kept for traceability; historical text in dynconf-snapshot.md |
| 35 | dynconf-snapshot | RETIRED (0.9.2 convergence): governed the removed runtime reload isolation/retry/startup-apply contract; no active gate. Number kept for traceability; historical text in dynconf-snapshot.md |
| 36 | harness-routing | Route recurring tooling fixes to focused security family |
| 37 | e2e-runner | Rust-first E2E; no new Python e2e files; parity entries required |
| 38 | streaming-backpressure | Replay buffer init/append failure → precommit_error; failopen_completed flag; delivery after downstream NGX_OK or NGX_DONE; uniform across ALL fail-open paths (streaming, buffered, buffer-init/append, header filter) |
| 39 | nginx-idioms | NGX_DONE terminal semantics; multi-step header atomicity; bounded snapshots fail before mutation |
| 40 | nginx-idioms | Filter hash==0 (invalidated) headers in all lookup/iteration functions |
| 41 | shell | Shell harness detect_*.sh scripts must use POSIX ERE ([[:space:]] not \s); grep -E for extended patterns |
| 42 | c-safety | volatile only for single-threaded compiler barriers; direct aggregate __atomic_* usage is forbidden |
| 43 | memory-budget | Resizable buffer backing store (ctx->buffer.data) uses ngx_alloc/ngx_free exclusively; fixed-size pool-lifetime decompression workspaces may use ngx_pnalloc/ngx_pfree |
| 44 | encoding-charset | Gzip/deflate/Brotli preserves codec and member lifecycle in full-buffer and streaming paths; truncation is rejected; budgets remain cumulative |
| 45 | dynconf-snapshot | CURRENT (static): effective_conf NULL-safe access; cross-TU field visibility in shared headers; sentinel value consistency (retained static binding after the 0.9.2 runtime-reload removal) |
| 46 | ffi-crosslang | FFI operations must validate NULL/empty key inputs; guards on both sides of FFI boundary; NULL/empty-input test coverage |
| 47 | streaming-backpressure | Terminal-sent latch must not be set on NGX_AGAIN; latch only after successful downstream return. Never complete partial output after decoder or resource failure |
| 48 | security-static-analysis | CodeQL remains primary SAST; supplemental gates stay focused and locally runnable; scope workflow secrets narrowly; runnable examples preserve runtime and credential transport safety |
| 49 | docs-tooling | THIRD-PARTY-NOTICES and sub-workspace locks must stay in sync with resolved dependency versions in the same changeset; verify with `python3 tools/ci/sync_dependency_surfaces.py --check`; dependabot PRs get the sync commit from `.github/workflows/dependabot-sync.yml` |
| 50 | nginx-idioms | Content-Type OWS separator accepts HTAB; trailing OWS excluded before parameter comparison |
| 51 | streaming-backpressure | Auth Cache-Control commit failure routes through precommit_error; multi-header aggregation checks any_public before has_private |
| 52 | streaming-backpressure | Drain logic reconciles every derived state field for every popped context |
| 53 | ffi-crosslang | FFI fat-pointer safety; use as_mut_ptr + mem::forget for slice ownership transfer; empty results return NULL |
| 54 | ci-gating | Release artifact path traversal protection; resolve and verify containment before accessing manifest filenames |
| 55 | version-consistency | Keep source, chart, internal dependency, and documentation version references synchronized for the active release |
| 56 | build-safety | Orphan comment closers: verify every */ has a matching /* before committing C source; detect_orphan_comment_close.py gates in `make harness-quick-checks` (save time) and in pre-commit |
| 57 | build-safety | #ifdef-guarded function visibility: functions declared inside #ifdef FEATURE_GUARD must not be referenced outside that guard; detect_ifdef_guard_visibility.sh gates in `make harness-security-checks` and the push profile; it scans the whole module source, so it is not a commit-time check |
| 58 | build-safety | Workflow input injection: GitHub Actions inputs must be routed through env vars before use in shell run blocks; direct ${{ inputs.* }} interpolation in run blocks is command injection; detect_workflow_input_injection.sh gates in `make harness-quick-checks` (save time) and in pre-commit |
| 59 | build-safety | Hardcoded HTTP status in reject paths: reject/error paths must return conf->error_status instead of hardcoded NGX_HTTP_BAD_GATEWAY; detect_hardcoded_http_status.sh provides advisory detection |
| 60 | e2e-runner | E2E config directive consistency: locations with `markdown_cache_validation full` must have explicit `markdown_streaming` (no implicit auto + blocking directive unless intentionally testing runtime-block); detect_e2e_streaming_config.py advisory gate (block-aware, fail-closed, deterministic location scanner) |
| 61 | release-integrity | Performance evidence provenance invariant: baseline_policy carries policy provenance; module_benchmark carries environment/identity; scenarios carry evidence; optional scenario_sources receive environment checks; fail closed on missing fields or mixed environments; evidence binding lifecycle — baselines are finalizer output, never hand-edited, and finalized JSON moves only with its raw inputs (`python3 tools/harness/detect_baseline_hand_edit.py`, `--changed` mode wired into pre-commit); durable measurement ref — presence is not provenance, so an immutable annotated `refs/tags/perf-baseline/<baseline-stem>` (or an existing ref that already reaches the commit) must anchor every `source_git_commit`, never a fetch of an unreferenced object (policy in `perf/baselines/README.md`, section `Measurement Commit Durability`) |
| 62 | release-integrity | Release matrix key normalization invariant: all matrix consumers (loader, validation, sort, diff) must resolve aliased keys through one normalization entry point with one canonical key set, so `nginx`/`nginx_version` and `os`/`os_type`/`libc` never disagree |
| 63 | docs-tooling | Non-native-reader writing style (STE-inspired): changed files zero new warnings (`make docs-style-check-regression` through routine `make docs-check`); repository warning budget must not grow (`make docs-style-check-baseline`, owned by full harness/release validation); preserve meaning when rewriting passive voice (keep subject/object direction and explicit agent, never drop must/never/only qualifiers) |
| 64 | streaming-backpressure | NGX_AGAIN call-site audit: every call to a known NGX_AGAIN-returning API must branch NGX_AGAIN explicitly and never fold it into the NGX_ERROR path or an immediate return; new APIs that may return NGX_AGAIN must register in the detector's known-API list; `bash tools/harness/detect_ngx_again_call_sites.sh` — blocking harness-tooling CI check via `make harness-security-checks` for selected `harness_tooling` paths, and a local full-gate check |
| 65 | c-safety | Whole-struct initialization for stack config-holder types: `ngx_conf_t` and config-holder structs must be fully zeroed (memset/zero-init/init helper) before field assignment; partial field assignment without whole-init can carry stack garbage past production NULL guards; `bash tools/harness/detect_uninitialized_stack_struct.sh` — advisory local gate |
| 66 | ci-gating | Local GCC parity gate: C test/module changes must pass the unit suite under real GCC before push (`make test-c-unit-gcc`, Ubuntu GCC in Docker); local `gcc` on macOS is an Apple clang alias that masks GCC -Werror hard errors and GCC -O0 uninitialized-stack crashes |
| 67 | observability-metrics | v1 terminal-outcome conservation in the metrics renderer: conversion-failure space partitions without double counting (`conversions_failed = failed_open + failed_closed + aborted`); `failed_open` reads `results.failopen_count`; derived `failed_closed` deducts `failopen_count` and (streaming build) `terminal_aborted_total`; `aborted` reads `terminal_aborted_total`, never the per-path counter `streaming_failure_postcommit_abort`; every classified outcome deducted before the saturating floor; `aborted = 0` only in the non-streaming build; `PYTHONPATH=. python3 tools/harness/detect_metrics_event_conservation.py` — blocking harness-tooling CI check via `make harness-security-checks` for selected `harness_tooling` paths, and a local full-gate check |
| 68 | security-cwe | Access control before method handling in HTTP handlers: handlers that reject unsupported methods (405 `NGX_HTTP_NOT_ALLOWED` or `*_method_not_allowed()` helper) must evaluate access control **before** the method-rejection branch; a denied request must not receive 405, an `Allow` header, or any handler-behavior signal; the access check must appear earlier in source order than any `NGX_HTTP_NOT_ALLOWED` assignment; handlers without a 405 path are exempt; `python3 tools/harness/detect_access_before_method.py` — advisory local gate (`--strict` promotes findings to violations; blocking harness-tooling CI check via `make harness-security-checks` for selected `harness_tooling` paths) |
| 69 | nginx-idioms | Representation-change metadata-surface completeness: every representation-change path (fullcov commit, stream commit, 304, HEAD representation) must clear ALL upstream metadata surfaces in the same function — Trailer declaration implies `ngx_http_markdown_clear_trailers()`; mirror pairs (`last_modified_time`/`last_modified`, `content_type_lowcase`/`content_type_hash`) strip together or explicitly invalidate; reuse shared helpers; `python3 tools/harness/detect_representation_metadata_clearing.py` — blocking harness gate |
| 70 | build-safety | Scratch/temporary file hygiene: one-off analysis scripts, PR drafts, editor/system junk must never enter commits; root-level `*.py`/`*.sh` forbidden except documented external contracts (`build.sh` ClusterFuzzLite entrypoint); test sources named `parse_*_test.*`/`test_*` exempt; `python3 tools/harness/detect_scratch_files.py` — blocking harness gate, `--staged` mode wired into `.pre-commit-config.yaml` |
| 71 | dynconf-snapshot | CURRENT (static): explicit static settings mark a block-mask that propagates to child levels; block masks follow the configuration tree so unset fields stay open at more specific levels |
| 72 | streaming-backpressure | Header-chain NGX_AGAIN publishes commit latches, defers success-only delivery metrics, and resumes body output without retrying the header chain |
| 73 | build-safety | Continuation comments: scan every tracked shell/workflow surface, detect same-indent option/value continuations, and fail closed on missing, unreadable, or malformed inputs; `python3 tools/harness/detect_continuation_comments.py` runs in save/commit/push/CI harness gates |
| FUZZ-001..007 | fuzz-infrastructure | Fuzz target determinism, corpus/repo tracking, ClusterFuzzLite workflows, guided fuzz smoke, batch/prune pairing, and gitignore hygiene (see fuzz-infrastructure.md) |
