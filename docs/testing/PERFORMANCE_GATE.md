# Performance Gate Guide

This document covers the full performance gating system: metrics, thresholds,
CI integration, local reproduction, and troubleshooting.

## Overview

The performance gate automatically detects regressions by comparing current
benchmark results against stored baselines using configurable dual thresholds
(warning / blocking). It runs in two CI contexts:

- **PR Smoke**: small + medium tiers on every PR with Rust/perf changes.
- **Nightly Full**: all tiers × 3 repeats, median aggregation.

## Metrics

See [PERFORMANCE_METRICS.md](PERFORMANCE_METRICS.md) for the full metrics
catalogue. Key metrics used for threshold comparison:

| Metric              | Unit          | Direction         |
|---------------------|---------------|-------------------|
| `p50_ms`            | milliseconds  | lower_is_better   |
| `p95_ms`            | milliseconds  | lower_is_better   |
| `p99_ms`            | milliseconds  | lower_is_better   |
| `peak_memory_bytes` | bytes         | lower_is_better   |
| `req_per_s`         | requests/sec  | higher_is_better  |
| `input_mb_per_s`    | MB/sec        | higher_is_better  |

## Threshold Strategy

See [PERFORMANCE_THRESHOLDS.md](PERFORMANCE_THRESHOLDS.md) for threshold
values, rationale, and update procedures.

## CI Integration

### PR Smoke (`perf-smoke` job in `ci.yml`)

Triggers when Rust code, perf config, or workflow files change. Runs small
and medium tiers, then invokes the threshold engine. Blocking verdicts fail
the job. The engine logs warnings but the job passes.

Artifacts uploaded:
- `perf-measurement-<platform>.json` (Measurement Report, for example `perf-measurement-linux-x86_64.json`)
- `perf-verdict-<platform>.json` (Verdict Report, for example `perf-verdict-linux-x86_64.json`)

Platform identifiers use `uname`-style naming: `linux-x86_64` for GitHub
Actions Ubuntu runners, `darwin-arm64` for Apple Silicon macOS, and so on.

### Nightly Full (`nightly-perf.yml`)

Runs on a daily schedule (03:07 UTC) and through `workflow_dispatch`. Executes
all sample tiers 3 times each, computes the median, and runs the threshold
engine. Same artifact naming convention as PR Smoke.

When triggered manually with `bootstrap_baseline=true`, the workflow skips
threshold comparison and uploads `perf-baseline-<platform>.json` as an
artifact for baseline bootstrapping.

## Local Reproduction

Run from the repository root:

```bash
# Full run (all tiers)
tools/perf/run_perf_baseline.sh

# Single tier
tools/perf/run_perf_baseline.sh --tier small

# Custom output paths
tools/perf/run_perf_baseline.sh \
  --json-output /tmp/measurement.json \
  --verdict-output /tmp/verdict.json

# Update baseline from current run
tools/perf/run_perf_baseline.sh --update-baseline
```

The script builds the release binary, runs benchmarks, and generates a
Measurement Report. It invokes the threshold engine for a Verdict Report and
prints a text summary to stderr.

### Release performance evidence

- `make release-gates-check-canonical` runs the blocking performance and contract checks.
- `make perf-evidence-check` reports the comparison without blocking release work.

For a same-runner comparison, dispatch Nightly Performance with
`bootstrap_module_baseline=true`. The hosted Ubuntu x64 job builds the
pinned historical module and the candidate with the same flags. It runs three
alternating rounds (`reference`, `candidate`, `candidate`, `reference`,
`reference`, `candidate`) with the same NGINX executable, hey driver, and
corpus via `tools/perf/run_paired_module_benchmark.sh`. The runner keeps
round 3 verbatim as `module-candidate.json` without selecting the fastest round.
Inspect `paired-environment.txt` and `paired-comparison.json` alongside the
raw reports and probes.

Both Nightly Performance and `release-packages.yml` evaluate the approved
dual-layer model when callers set `EVIDENCE_GATE_PAIRED_COMPARISON`:
- Same-runner 3-round paired median comparison enforces all regression budgets
  in `perf/thresholds.json` unchanged and blocks on any breach.
- Frozen `module-baseline-hey.json` keeps provenance, raw digest, 8-scenario
  completeness, probe integrity, environment compatibility, HEAD binding,
  no-self-comparison, and absolute `fallback_rate_abs <= 0.05` blocking.
  The gate stores cross-runner latency deltas against the frozen host in
  `frozen_comparison` as drift telemetry because GitHub-hosted runner CPUs
  differ across runs.
`evidence_gate.py` independently recomputes the paired medians from the raw
round metrics and rejects forged verdicts, fewer than three rounds,
non-alternating order, cross-run mismatches, or self-comparison.
The debug artifact retains failed measurements.

For deep analysis, use:
- `python3 tools/perf/doctor_advice.py`: Analyzes measurement reports and suggests configuration tuning.
- `tools/perf/run_module_benchmark.sh`: Runs a standalone benchmark of the module.

The benchmark harness and evidence gate never execute PATH-shadowable helper
binaries. Every external helper passes through an approved absolute-executable
resolver. The resolver covers `bash`, `git`, `curl`, `python3`, `ps`, `awk`,
`cat`, `cp`, `cut`, `head`, `mkdir`, `mktemp`, `rm`, `sleep`, `tr`, `uname`,
`wc`, and `date`. All 1.0 load tests, including release candidates,
require `hey`. Install it before running the benchmark or short soak.
ApacheBench reports remain readable for historical comparisons. The resolver
rejects candidates outside trusted system roots. When running as root, it
also rejects candidates not owned by root or writable by group/other.
The harness records the resolved
toolchain in the benchmark report and release evidence pack
(`module_benchmark.toolchain` and `toolchain.git`, respectively). As a result,
release gates consume only evidence from the validated toolchain.

When invoked directly, `threshold_engine.py` emits the Verdict Report JSON to
stdout and diagnostics to stderr. Redirect stdout to the intended artifact.
The Python process does not accept a caller-controlled output path.

The module benchmark evidence gate delegates `evaluate_module_level` to
`tools/perf/threshold-cli`. Python loads the reports and thresholds and
keeps the same `verdict`, `breaches`, and `results` fields. The first module
evaluation in each Python process requires Cargo to build the locked CLI.
An evaluator build or execution failure stops the gate. The converter-tier
comparison still runs through `threshold_engine.py` directly.

## Baseline Management

`perf/baselines/<platform>.json` stores the baselines. You must generate
them on the target platform:

1.  Run `tools/perf/run_perf_baseline.sh --update-baseline` on the target CI
   runner (or locally for local baselines), or trigger `nightly-perf` through
   `workflow_dispatch` with `bootstrap_baseline=true` and download the uploaded
   `perf-baseline-<platform>.json` artifact.
2. Submit the generated baseline file via PR.
3. When no baseline exists, the engine skips comparison (exit 0).

### Canonical Module Baseline Policy

Do not fabricate or improve measured evidence. The policy allows only documented conservative
normalization of latency/throughput. Path, fallback, output, memory,
and environment evidence must remain verbatim.

The immutable truth fields are `streaming_path_hits`, `fullbuffer_path_hits`,
`streaming_requests_total`, `precommit_failopen_total`,
`decompression_streaming_total`, `decompression_fullbuffer_total`,
`copied_output_total`, `baseline_rss_bytes`,
`peak_rss_bytes`, `input_bytes`, scenario status and metadata, platform, load
generator, and NGINX version. You may only round RPS downward or lower it.
You may only round latency and TTFB upward or raise them. Never increase RPS,
decrease latency/TTFB, or alter truth evidence.

Keep the raw workflow artifact and record the artifact/run, source Git commit,
adjustment rule, person or reason, and date in `baseline_policy`. Missing raw
artifact provenance is an audit failure to disclose, not a reason to invent a
workflow identifier.

The release gate compares the candidate with the independent
[hey reference](../../perf/baselines/README.md#active-hey-reference).
It checks the frozen report digest, verifies the retained raw artifact and
compares all eight scenarios with their response probes. Measure the candidate
at its full commit SHA. Keep the reference unchanged. A historical ab report
cannot qualify the current HTTP/1.1 workload.

The evidence objects remain layered. `baseline_policy` carries policy
provenance. The top-level `module_benchmark` carries the platform, load
generator, and NGINX environment plus `git_commit` and `timestamp`. Each
scenario carries its metadata, `load_integrity`, `metrics`, and
`response_correctness`. Optional `baseline_policy.scenario_sources` entries
get checked for environment consistency only when supplied.

The canonical workflow retains response probes at
`perf/reports/module-candidate-raw-probes/`, derived from the raw report
path. It validates that every scenario's `.headers`, `.body`, and `.json` files
exist and that `.headers` and `.json` are non-empty. A zero-byte `.body` remains
valid for bodyless responses (for example 304 or HEAD probes), and the gate
checks its SHA-256 against the standard empty-input digest. The gate requires
a passing probe with `curl_exit_code == 0`. It verifies each body SHA-256
and validates the complete response-correctness schema. It parses the final
HTTP response block from each `.headers` file. The parsed status, normalized
headers, Markdown content type, and empty content encoding must match the probe
JSON. It then requires exact finalized/probe `response_correctness` object
equality and enforces strict boolean/integer tail and curl fields before
running the performance evidence and release gates. The canonical upload
happens only after those checks pass and contains the finalized JSON, the
raw JSON, and the probe directory. Canonical artifacts stay retained for 30
days. Failure-only debug artifacts use the shorter diagnostic retention
period.

The former `historical_audit_exception` stays only for historical
validator coverage and is not used by the active release baseline. Future
baselines must identify a repository-contained raw artifact and must not use
an empty, `unknown`, or `not-recorded` `source_artifact`.

For module reports, `fallback_rate` is the pre-commit fail-open ratio,
calculated from `precommit_failopen_total` and `streaming_requests_total`.
`streaming_fallback_total` is a separate path-routing counter and does not
enter that ratio.

## Module Overhead, Mixed Traffic, and Slow-Client Scenarios

The eight-scenario module baseline sends one representation at a time. Three
further questions need their own tools. Each tool writes a JSON report, and none
of them sets a threshold. They record measurements. A maintainer sets an
acceptance bound with evidence when the evidence justifies one.

All three run against a local image that already carries the module at
`/etc/nginx/modules/ngx_http_markdown_filter_module.so`. They use one worker,
one CPU, and a 256 MiB memory cap.

```bash
# Module overhead isolation (four rungs on one image and fixture)
python3 tools/perf/docker_module_benchmark.py --image=<image> \
  --scenario-set=overhead --requests=600 --concurrency=4 \
  --output=perf/reports/overhead-1.json

# Mixed traffic (adds a pure-HTML control arm automatically)
python3 tools/perf/mixed_traffic_benchmark.py --image=<image> \
  --requests=600 --concurrency=4 \
  --output=perf/reports/mixed-1.json

# Slow clients and backpressure
python3 tools/perf/slow_client_benchmark.py --image=<image> \
  --requests=120 --concurrency=4 --slow-clients=4 --abort-clients=1 \
  --slow-rate-bytes-per-second=524288 \
  --output=perf/reports/slow-1.json
```

### Module overhead isolation

`--scenario-set=overhead` measures the same image and fixture at four rungs:

| Arm | Module loaded | Filter | Expected representation |
|-----|---------------|--------|-------------------------|
| `html_unloaded` | no | — | HTML |
| `html_loaded_filter_off` | yes | `markdown_filter off` | HTML |
| `html_loaded_filter_on` | yes | `markdown_filter on` | HTML |
| `markdown_loaded_filter_on` | yes | `markdown_filter on` | Markdown |

The second rung is the one that matters. An unloaded module and a loaded module
that does not convert have different costs, and only the ladder separates
module residency from conversion. Do not read the `off` arm of the
default scenario set as "module loaded and disabled": it unloads the module.

### Mixed traffic

`tools/perf/mixed_traffic_benchmark.py` sends exact HTML:Markdown ratios
(`--mix=95:5`, `--mix=80:20`, `--mix=50:50`) from one enabled configuration and
measures each representation separately. The tool always adds a pure-HTML
control arm and reports `html_degradation_vs_control` ratios for HTML
throughput, p95 and p99 latency, and p95 TTFB. That ratio is the answer to
"does converting a minority of requests degrade the ordinary HTML traffic".

The request plan carries exact proportions rather than a random draw. A
recorded seed shuffles it, so a rerun issues the same sequence.

### Slow clients and backpressure

`tools/perf/slow_client_benchmark.py` runs three phases: a control batch, a
batch while throttled readers hold the worker, and a recovery batch after half
of those readers cancel mid-body. Cancellation is a real socket close, not a
cancellation request that a running thread ignores.

The report keeps two blocks apart:

- `correctness` holds the assertions that exit non-zero: no errors in any
  phase, every reader got a first byte, every completed reader got a terminated
  body, every reader received Markdown over chunked framing, reader counts
  match the request, and recovery still serves.
- `measurements` holds the per-phase latency and TTFB distributions, the RSS
  series, and the aggregate slow-reader byte rate.

The tool records the RSS drain and bounds it only when `--max-rss-delta-kib`
is given.
Control and pressured batches request HTML. The recovery batch requests
Markdown, so compare recovery against conversion runs rather than against the
HTML control.

### Repeated measurement

One run cannot separate a regression from noise on a shared machine. Run each
experiment at least three times, then reduce the reports:

```bash
python3 tools/perf/summarize_repeats.py --output perf/reports/<name>-summary.json \
  <name>-1.json <name>-2.json <name>-3.json
```

The reducer reads report file names from `perf/reports/` and takes no directory
argument, so a caller cannot aim it at a file outside that directory.

The reducer reports per-metric count, median, minimum, and maximum. It refuses
reports whose image, module digest, architecture, settings, or fixture differ,
because averaging across them would invent a number that no run produced.

## Troubleshooting

### False positives / noisy failures

- Check if the regression is consistent across multiple runs.
- Nightly uses median of 3 runs to reduce noise.
- Consider widening thresholds in `perf/thresholds.json` if a metric
  is inherently noisy on a specific platform.

### Bypassing the gate

Set the environment variable to skip all performance checks:

```bash
PERF_GATE_SKIP=1 tools/perf/run_perf_baseline.sh --tier small
```

In CI, set `PERF_GATE_SKIP: "1"` in the job environment to bypass.
This produces a `"skipped"` verdict with exit code 0.

### Missing baseline

When `perf/baselines/<platform>.json` does not exist, the threshold
engine outputs a warning and exits 0. The Verdict Report will show
`overall_verdict: "skipped"`. Follow the baseline management steps
above to bootstrap.

### Threshold engine errors

- **Schema version mismatch**: The generator produced the baseline with a different
  schema version. Re-generate the baseline with `--update-baseline`.
- **JSON parse error**: Check that the measurement and baseline files are
  valid JSON. The error message includes the file path and parse details.


## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 0.9.2 | 2026-08-24 | Kang | Canonical workflow now accepts zero-byte .body files for bodyless probes (304/HEAD) with empty-input SHA-256 validation |
| 0.9.1 | 2026-07-28 | Codex | Documented exact baseline provenance validation and the zero-entry complexity release gate. |
| 0.9.1 | 2026-07-08 | Agent | Updated performance gate evidence and tool references for 0.9.1 release |
| 0.6.2 | 2026-05-08 | Kang | Unified version narrative to 0.6.2 current release line |
| 0.5.0 | 2026-04-21 | docs-standardization | Standardized formatting, added mermaid diagrams where applicable, verified directive accuracy against code, added update tracking section |
