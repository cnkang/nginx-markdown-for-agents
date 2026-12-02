# Observability Contract v3 (Internal)

Existing references use this filename as a compatibility link.

**Status**: repository-internal model for the 1.0 line (v3 introduced in 0.9.2)

This document records the ownership boundaries for the frozen observability
surfaces. It is not an external Rust SDK or an additional wire-schema source.
The 0.9.0 compatibility contract documented `schema_version 1` in
[observability-schema-v1.md](observability-schema-v1.md). The 0.9.2
diagnostics endpoint below intentionally emits schema_version: 3 and the
breaking-release migration guide defines the consumer transition.

The authoritative production surfaces are:

- Diagnostics JSON: `components/nginx-module/src/ngx_http_markdown_diagnostics.c`,
  validated by the canonical machine validator `schemas/diagnostics.schema.json`.
- Prometheus text: `components/nginx-module/src/ngx_http_markdown_metrics_v1_renderer.h`,
  documented by [Prometheus Metrics](../guides/prometheus-metrics.md).
- Reason taxonomy: `components/rust-converter/reason_registry.toml`, with
  generated Rust/C accessors checked by `make reason-codegen-check`.
- The combined public inventory:
  [Public Surface Inventory](PUBLIC_SURFACE_INVENTORY.md).

Changes to these surfaces and their tests/documentation must remain
synchronized. Internal Rust helpers must not add undocumented operator fields,
metric families, labels, or configuration directives.

## Diagnostics Schema v3

The NGINX C renderer is the single implementation of the live diagnostics
endpoint. The response carries seven required top-level fields plus an optional
`extensions` container:

- `schema_version`: integer constant `3`
- `product_version`
- `worker`: `pid` and `scope="worker-local"`
- `build`: build kind, source SHA, NGINX/Rust versions, feature-manifest
  digest, and feature list
- `configuration`: static digest, effective values, and per-field sources
- `runtime`: `diagnostics_recording`, worker-local `inflight` and `pending_output`, plus the bounded
  `module_metrics` counters used by local performance evidence collection
- `recent_decisions`: bounded worker-local decision entries

The schema rejects unknown top-level fields and malformed types. The permitted
top-level fields are the ones this schema names, plus the optional `extensions`
object. A release publishes additive state inside `extensions`, which accepts
any keys. Consumers must ignore keys they do not recognise: a release adds
state there instead of adding a top-level field. The handler is
read-only: the endpoint accepts GET and HEAD. HEAD computes the complete body
length without sending a body. Other methods from authorized peers return 405.
The handler accepts IPv4 loopback (`127.0.0.0/8`), IPv4-mapped IPv6 loopback
(`::ffff:127.0.0.0/104`), `::1`, and UNIX-domain socket peers (local by
construction). It denies missing, unknown, and non-loopback
peers before checking the method. Configure native NGINX access
controls on the diagnostics location to narrow that boundary further, for
example:

```nginx
location = /nginx-markdown/diagnostics {
    markdown_diagnostics on;
    allow 127.0.0.1;
    allow ::1;
    deny all;
}
```

Native NGINX access/auth directives can further restrict access, but they
cannot broaden the built-in loopback boundary.

Legacy `config_snapshot`, profile, streaming, duplicated metrics, and
rollback-mutation fields are not part of v3.

The required `runtime.module_metrics` object is a structured evidence bridge,
not a second public metrics surface. It carries exact integer
counters for streaming requests, pre-commit fail-open decisions, and copied
output. The benchmark adapter fails closed when the object is absent rather
than inferring these values from unrelated Prometheus labels.

## Prometheus Metrics v1

The endpoint emits Prometheus text format 0.0.4 and exactly these ten
families:

```text
nginx_markdown_requests_total
nginx_markdown_conversion_attempts_total
nginx_markdown_conversion_deliveries_total
nginx_markdown_conversion_duration_seconds
nginx_markdown_input_bytes_total
nginx_markdown_output_bytes_total
nginx_markdown_streaming_events_total
nginx_markdown_conversion_peak_memory_bytes
nginx_markdown_decompression_events_total
nginx_markdown_build_info
```

Labels stay bounded allowlists. Raw paths, URIs, hosts, users, profiles, and
per-path dimensions are not emitted. Histogram rendering includes
`_bucket`, `_sum`, `_count`, and `+Inf`. Delivery and output-byte
counters advance only after downstream acceptance. Request terminal outcomes
and inflight cleanup get accounted for independently.

## Internal Rust helpers and ABI

Rust metrics-label helpers, generated C headers, FFI structs/functions, and
numeric discriminants are internal implementation boundaries. They do not
constitute a supported third-party SDK or an append-only public ABI promise.
The C/Rust/header changeset and ABI handshake remain covered by the generated
header, layout, ownership, panic-containment, and feature-build checks.
