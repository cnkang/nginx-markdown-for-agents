# Prometheus Metrics Guide

This guide describes the frozen v1 production metrics contract introduced in
0.9.2. The 1.0 line keeps that contract unchanged. The endpoint emits only
Prometheus text exposition format 0.0.4 and exactly the ten families
listed below. The checked-in metrics registry is the machine-readable source
for names, types, labels, and label values. HELP text lives in the renderer. The
public inventory documents the operator-facing surface.

## Enable the endpoint

Configure the endpoint in a location block. The handler stays disabled unless
`markdown_metrics` is present and accepts only `GET` and `HEAD`.

```nginx
location = /markdown-metrics {
    markdown_metrics;
    allow 127.0.0.1;
    allow ::1;
    deny all;
}
```

The handler enforces loopback access itself. The `allow`/`deny` rules can
narrow access further but cannot broaden it. Scrapers should request:

```sh
curl --fail-with-body \
  -H 'Accept: text/plain; version=0.0.4' \
  http://127.0.0.1/markdown-metrics
```

`markdown_metrics_format` and the legacy JSON/plain-text negotiation are not
part of the 0.9.2 directive or wire contract.

## Frozen family catalog

All names use the `nginx_markdown_` prefix. Label names and values stay bounded.
path, URI, host, profile, and per-path dimensions are not emitted.

| Family | Type | Labels | Meaning |
|---|---|---|---|
| `nginx_markdown_requests_total` | counter | `outcome`, `stage`, `reason` | One terminal outcome per request in the module decision chain. |
| `nginx_markdown_conversion_attempts_total` | counter | `engine` | Conversion engine selection committed and the request attempt latch changed from 0 to 1. |
| `nginx_markdown_conversion_deliveries_total` | counter | `engine` | Successful terminal delivery of converted Markdown only. |
| `nginx_markdown_conversion_duration_seconds` | histogram | `engine` | Conversion duration with ten fixed boundaries, `_bucket`, `_sum`, and `_count`. |
| `nginx_markdown_input_bytes_total` | counter | — | Input bytes read for conversion. |
| `nginx_markdown_output_bytes_total` | counter | — | Converted bytes successfully delivered downstream. |
| `nginx_markdown_conversion_peak_memory_bytes` | gauge | — | Run-wide high-water mark of the conversion peak working-set estimate (streaming and full-buffer conversions); not process RSS. |
| `nginx_markdown_streaming_events_total` | counter | `transition`, `reason` | Closed streaming lifecycle transitions. |
| `nginx_markdown_decompression_events_total` | counter | `encoding`, `outcome`, `reason` | Decompression completion and failure events. |
| `nginx_markdown_build_info` | gauge | `version`, `nginx_version`, `features` | Build identity; value is always `1`. |

The recorder that maintains the `nginx_markdown_conversion_peak_memory_bytes`
gauge sits outside the streaming feature block. A build without streaming
support reports the working set of its full-buffer conversions rather than zero.

The engine values are `full_buffer` and `streaming`. The streaming transition
allowlist is `commit`, `fallback`, `safe_finish_start`, `abort_start`,
`resume_success`, and `resume_failure`. Decompression encodings are `gzip`,
`deflate`, and `brotli`. Its outcomes are `success` and `failure`.

The conversion histogram boundaries are `0.001`, `0.005`, `0.01`, `0.025`,
`0.05`, `0.1`, `0.25`, `0.5`, `1.0`, and `5.0` seconds, followed by `+Inf`.

The engine delivery series use direct counters: `full_buffer` counts successful
full-buffer terminal deliveries and `streaming` counts successful streaming
terminal deliveries. They are not derived by subtracting one engine from the
aggregate. In `streaming_events_total`, `commit` counts successful streaming
header commits, while `resume_success` counts successful downstream resume
drains after backpressure.

## Semantics and conservation

The frozen event model is:

1. Every request entering the decision chain receives exactly one terminal
   outcome.
2. A request starts at most one conversion attempt.
3. A successful attempt produces at most one request-level successful delivery.
4. The diagnostics in-flight counter returns to zero after quiescence.

The system is quiescent when no requests are in flight and the counters have
stopped advancing. At quiescence, the conservation equations hold on **deltas
measured from one shared counter baseline**. Use a baseline from before the
observation window, for example the previous scrape:

```text
delta(sum(requests_total)) == requests entering the decision chain during the window
delta(sum(conversion_attempts_total)) <= delta(sum(requests_total))
delta(sum(conversion_deliveries_total)) <= delta(sum(conversion_attempts_total))
delta(conversion_duration_seconds_count) <= delta(sum(conversion_attempts_total))
```

Compare deltas from the same baseline for every family. Raw cumulative
values from different points in time are not comparable because the
counters persist only for the lifetime of a running shared-memory
instance.

Counters persist across graceful reloads (`nginx -s reload` keeps the
existing shared-memory counters) **only while the metrics zone size stays
unchanged**. Changing `markdown_metrics_shm_size` makes NGINX recreate the
shared-memory zone on the next reload. The old segment unmaps and a new one
replaces it. This resets all counters to zero and invalidates any baseline
from before the change. Treat a `shm_size` change like a full
restart: establish a new baseline after the reload. After any full restart,
establish a new baseline before
computing deltas so the comparison interval never spans the reset.

HTML passthrough, failed-open HTML, failed-closed responses, and abort-terminal
responses do not increment `conversion_deliveries_total`. They appear
by their terminal request outcome instead.

## Scrape configuration

```yaml
scrape_configs:
  - job_name: nginx-markdown
    scrape_interval: 15s
    metrics_path: /markdown-metrics
    static_configs:
      - targets: ['127.0.0.1:80']
```

Keep the endpoint on a management listener or behind an internal access
policy. Do not expose it directly to the public network.

The metrics endpoint accepts only loopback clients (`allow 127.0.0.1; allow ::1;
deny all;`). The
`targets: ['127.0.0.1:80']` example works only when Prometheus shares NGINX's
network namespace (same host or same pod). For remote or separately
containerized Prometheus, keep the endpoint's loopback restriction. Use a
local agent, a sidecar, or a loopback relay that forwards to the management
listener.

## Verify the contract

From a repository checkout, the static and schema gates are:

```sh
python3 tools/release/gates/validate_metrics_registry.py
python3 tools/release/gates/validate_schema_drift.py
python3 tools/harness/detect_public_surface_drift.py
```

The C unit target `unit-metrics_v1_renderer` verifies HELP/TYPE lines,
histogram completeness, bounded labels, and known-value rendering. The
registry gate fails if a renderer family is missing or an unregistered family
appears.

## Reason-code labels

The canonical reason source is
[`components/rust-converter/reason_registry.toml`](../../components/rust-converter/reason_registry.toml).
The developer must refresh generated C and Rust artifacts with:

```sh
python3 tools/reason-codegen/generate.py
python3 tools/reason-codegen/generate.py --check
```

The Rust reason registry uses lowercase `snake_case` for operator-visible
request reasons, including `encoding_header_invalid` for malformed
`Content-Encoding` grammar. Streaming transition details use bounded lowercase
`event=` values in decision logs, such as `engine_streaming` and
`streaming_convert`. They are not reason labels or Rust registry variants.
Unknown numeric reason codes have no registry key and render as `internal` in
diagnostics or `unknown` in the decision log.

## Migration from earlier metric surfaces

The 0.9.2 freeze removes legacy conversion, passthrough, per-path, streaming
debug, JSON, and multi-format families. Update dashboards and alerts to the
ten families above. Do not carry old family names into a
new 0.9.2 deployment. The detailed public compatibility inventory is
[`docs/architecture/PUBLIC_SURFACE_INVENTORY.md`](../architecture/PUBLIC_SURFACE_INVENTORY.md).

The four legacy decompression family names below merged into
`nginx_markdown_decompression_events_total` with the `reason` label.
Update any dashboard or alert that references a name in the left column.

| Legacy family name | Merged into |
|---|---|
| `nginx_markdown_decompression_budget_exceeded_total` | `nginx_markdown_decompression_events_total` |
| `nginx_markdown_decompression_format_error_total` | `nginx_markdown_decompression_events_total` |
| `nginx_markdown_decompression_truncated_input_total` | `nginx_markdown_decompression_events_total` |
| `nginx_markdown_decompression_io_error_total` | `nginx_markdown_decompression_events_total` |

The parse and replay families (`nginx_markdown_parse_timeouts_total`,
`nginx_markdown_parse_budget_exceeded_total`, and
`nginx_markdown_replay_buffer_errors_total`) no longer appear in the
Prometheus output. Remove dashboards and alerts that query them.

The 0.9.1 release renamed the conversion latency histogram to
`nginx_markdown_conversion_duration_seconds` with `_bucket`, `_sum`, and
`_count` suffixes. The legacy name `nginx_markdown_conversion_latency`
and its `_bucket_total` series are gone. Update dashboards and alerts
that reference the old name.

## Stability policy

The ten-family set is frozen for 0.9.2. A future 1.x family addition
requires a documented operator use case and a backward-compatible schema
review. New labels must remain bounded and must not introduce path, URI, host,
or other unbounded cardinality.

| Version | Change |
|---|---|
| 0.9.2 | Replaced legacy multi-format metrics with the ten-family Prometheus v1 contract. |
| 0.9.1 | Previous release-line metric migration guidance. |
