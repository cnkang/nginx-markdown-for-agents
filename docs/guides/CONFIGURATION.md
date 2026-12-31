# Configuration Reference (0.9.2)

This is the frozen configuration reference. The command table has 20
active `markdown_*` directives. The module no longer registers the directives
removed by the convergence or the older removed names, so `nginx -t` fails them
with NGINX's standard `unknown directive` error. Resource limits use one
`markdown_limits` directive with bounded key/value entries. Configuration is
static in 0.9.2. Validate changes with `nginx -t` before a controlled reload.

## Minimal configuration

```nginx
load_module modules/ngx_http_markdown_filter_module.so;

http {
    # Minimal upstream used by the example proxy_pass below.
    # Replace with your actual origin service (or proxy to a socket/port).
    # The upstream MUST NOT be the port this server itself listens on,
    # otherwise NGINX proxies each request back to itself.
    upstream backend {
        server 127.0.0.1:8081;
    }

    markdown_filter on;
    markdown_streaming auto;
    markdown_auto_decompress on;
    markdown_error_policy pass;
    markdown_limits conversion_memory=64m conversion_timeout=30s
        parser_budget=32m parser_timeout=10s streaming_buffer=2m
        decompressed_size=10m decompression_ratio=100 max_inflight=64;

    server {
        listen 8080;
        location /docs {
            proxy_pass http://backend;
        }
    }
}
```

The example uses the frozen default timeouts: `conversion_timeout=30s` and
`parser_timeout=10s`. Always validate changes with `nginx -t` before reload. The authoritative
machine-readable surface is
[`docs/harness/public-surface-inventory.json`](../harness/public-surface-inventory.json).

## Active directive table

All active directives accept the contexts recorded in the public inventory.
The table below is the operator-facing summary. Inheritance follows normal
NGINX `http` → `server` → `location` configuration merging.

| Directive | Context | Purpose | Typical values | Default |
|---|---|---|---|---|
| `markdown_filter` | `http, server, location` | Enable conversion | `on`, `off`, or a complex value | `off` |
| `markdown_limits` | `http, server, location` | Set bounded resource limits | key/value entries listed below | `(per-key inheritance)` |
| `markdown_error_policy` | `http, server, location` | Handle conversion errors | `pass`, `fail_closed`, `status <code>` | `pass` |
| `markdown_flavor` | `http, server, location` | Markdown dialect | `commonmark`, `gfm` | `commonmark` |
| `markdown_token_estimate` | `http, server, location` | Emit token estimates | `on`, `off` | `off` |
| `markdown_front_matter` | `http, server, location` | Front-matter behavior | `on`, `off` | `off` |
| `markdown_accept` | `http, server, location` | Accept negotiation policy | `strict`, `force` | `strict` |
| `markdown_auth_policy` | `http, server, location` | Authentication handling | `allow`, `deny` | `deny` |
| `markdown_auth_cookies` | `http, server, location` | Authentication cookie names | space-separated names | `built-in session*, auth*, PHPSESSID, wordpress_logged_in_* (explicit replaces)` |
| `markdown_cache_validation` | `http, server, location` | Cache/ETag policy | `off`, `ims_only`, `full` | `ims_only` |
| `markdown_streaming` | `http, server, location` | Requested conversion engine | `off`, `auto`, `force` | `off` |
| `markdown_log_verbosity` | `http, server, location` | Decision log verbosity | `error`, `warn`, `info`, `debug` | `info` |
| `markdown_content_types` | `http, server, location` | Convertible media types | space-separated media types | `text/html` |
| `markdown_trusted_proxies` | `http` | Trusted proxy CIDRs | CIDR list | `off` |
| `markdown_metrics_shm_size` | `http` | Metrics shared-memory size | NGINX size value | `8*pagesize` |
| `markdown_metrics` | `location` | Expose the metrics endpoint | flag directive | `off` |
| `markdown_prune_noise` | `http, server, location` | Remove configured page noise | `on`, `off` | `on` |
| `markdown_auto_decompress` | `http, server, location` | Convert compressed upstream bodies | `on`, `off` | `on` |
| `markdown_diagnostics` | `location` | Expose diagnostics JSON | `on`, `off` | `off` |
| `markdown_stream_excluded_types` | `http, server, location` | Exclude types from conversion eligibility | media-type list | `none` |

The public metric endpoint is Prometheus-only. There is no active
`markdown_metrics_format` directive.

## Resource limits

`markdown_limits` accepts each key at most once. Unknown keys, zero values,
overflow, and malformed entries fail `nginx -t` before a reload.

The frozen single-key fragment is also valid: `markdown_limits
streaming_buffer=2m`.

| Key | Meaning |
|---|---|
| `conversion_timeout` | Wall-clock limit for conversion |
| `parser_timeout` | Cooperative parser deadline |
| `conversion_memory` | Full-buffer input admission and generated-output bound. Transient scratch allocations also count against this budget, so conversion aborts with a controlled error instead of growing peak memory past it |
| `parser_budget` | Rust parser modeled working-set ceiling |
| `streaming_buffer` | Per-request streaming working-set and replay budget |
| `decompressed_size` | Cumulative decompressed output bound |
| `decompression_ratio` | Maximum decompressed/input ratio |
| `max_inflight` | Per-worker concurrent conversion bound |

Example (the `max_inflight` key is valid only in `http`):

```nginx
http {
    markdown_limits conversion_timeout=30s parser_timeout=10s
        conversion_memory=64m parser_budget=32m streaming_buffer=2m
        decompressed_size=10m decompression_ratio=100 max_inflight=64;
}
```

`max_inflight` is a worker-wide concurrent-conversion bound and must be set
in the `http` context. The other `markdown_limits` keys inherit through
`http`, `server`, and `location` levels.

`parser_timeout` is a cooperative parser-work allowance, not a preemptive
wall-clock interrupt. The converter checks it at parser and traversal
checkpoints and at finalization. An uninterruptible parser operation can
overshoot the configured value. Upstream stalls do not consume this allowance.

The bounds are cumulative where the decoder has multiple gzip members. The
decoder rejects a truncated final member. A decompression failure follows
`markdown_error_policy` before commit and cannot replay the original body
after streaming headers have been sent.

`streaming_buffer` bounds the Rust streaming converter's working set and each
of the two pre-commit replay buffers separately. Peak use can approach three
times the configured value. It is not an upstream chunk-size or flush-size
setting. Streaming budget and replay-overflow errors follow
`markdown_error_policy`. With `pass`, the module forwards the original response
only while the replay buffer still holds it. If a replay overflow makes the body
unavailable before commit, even `pass` cannot forward it.

In that case the decision engine returns the internal default reject status
(`mcf->error_status`, 502 unless the configuration overrides it). With
`fail_closed` or `status <code>`, the module rejects the request and returns the
configured reject status.

After a streaming response switches to pass-through, queued body copies use
reusable storage. The module applies `streaming_buffer` to this retained
storage, including chain and buffer metadata. It reuses a copy only after
the downstream filter consumes its memory and file ranges. This limit bounds
resident copies rather than cumulative response bytes. Zero-length control
buffers keep separate metadata until the request ends because empty ranges
cannot confirm downstream consumption. This metadata also counts toward the
limit. If the next copy
would exceed the limit, the module returns an error before consuming that
input. A response whose headers were already sent cannot change its status.

The 0.9.2 default for `streaming_buffer` is 2 MiB, the same default that
0.9.1 used. The 256 KiB value appeared only in the removed `balanced` and
`streaming_first` profiles. Operators who explicitly pinned those profiles
must set `markdown_limits streaming_buffer=256k` to retain that behavior.

## Streaming policy

The requested policy is `markdown_streaming off | auto | force`. The default
is `off`: when you never write the directive, the module runs the bounded
full-buffer engine (unset means the same as `off`).

- `off` selects bounded full-buffer conversion. This token is the default.
- `auto` prefers streaming and does not branch on response size. Write it
  explicitly to opt in.
- `force` requests streaming after hard eligibility and cache gates.

Migration note (0.9.2): the unset default changed from `auto` to `off`.
Earlier versions preferred streaming for large or chunked responses when the
directive was unset. Operators who relied on that implicit streaming must now
write `markdown_streaming auto` (or `force`) to opt back in. The
`markdown_filter` directive controls conversion, not this policy, so the
full-buffer default still converts.

Streaming is still blocked by full cache validation and unsupported encodings.
A content type listed in `markdown_stream_excluded_types` is not converted at
all, and `markdown_streaming` does not change that. For compressed
responses, conversion requires `markdown_auto_decompress on`. Brotli
uses the streaming decoder only when built with the feature enabled.
Otherwise it uses bounded full-buffer decompression.

### Cache interaction

`markdown_cache_validation full` requires complete converted output before
headers and therefore selects full-buffer. `ims_only` or `off` permits
streaming when the other gates pass. `full` uses the transformed ETag with
`If-None-Match`. The converted representation has no source `Last-Modified`,
so `If-Modified-Since` does not produce a 304 for converted output. It applies
to pass-through responses only. The module commits streaming headers
before the first converted body buffer.

**Version-specific failure handling.** On v0.9.5 and RC.3, a resource
limit or decompression error after commit can leave partial Markdown with
HTTP 200 and a clean end of transfer. On affected routes, use
`markdown_streaming off;` and verify the full body against a known good
reference. A transfer check alone cannot detect this failure.

In RC.4, a resource limit, timeout or decompression failure after commit
interrupts the transfer. Discard incomplete responses even with HTTP 200.
HTTP/1.x without chunk framing uses bounded full-buffer conversion.

These settings apply only to eligible conversions. For example,
`Cache-Control: no-transform` bypasses conversion and can return HTML.
To buffer eligible responses and reject conversion failures in RC.4, use
`markdown_streaming off;` and `markdown_error_policy fail_closed;`.
A conversion limit failure before commit returns the NGINX error response
(502 by default, or 429 or 503 with `status`). With the default `pass`
policy, the original compressed response can still reach the client.
Apply decompression limits at the client as well.

## Authentication and request selection

`markdown_accept` controls whether a request asks for Markdown. Keep the
policy strict for staged rollout so browsers sending `*/*` are not converted
unexpectedly. `markdown_auth_policy` and `markdown_auth_cookies` prevent
conversion of authenticated content according to the configured policy.
The detection uses the `Authorization` header, the configured cookie names, a
non-empty `$remote_user`, and `$ssl_client_verify` equal to `SUCCESS`. It does
not detect `auth_request` outcomes that expose none of these, or other upstream
authentication. For those deployments, select the conversion scope with an
explicit `markdown_filter` map or set the cache policy at the upstream.

`markdown_content_types` controls general conversion eligibility.
`markdown_stream_excluded_types` is an eligibility-level exclusion. A response
whose Content-Type matches an excluded type bypasses conversion entirely. The
module logs the request as `not_eligible`, even when `markdown_streaming` is
`off`. Do not list a type that you also want the full-buffer engine to convert.
Built-in exclusions cover event-stream and newline-delimited JSON media types.

`markdown_trusted_proxies` is an explicit CIDR allowlist for forwarded URL
headers. The module ignores forwarded headers from an untrusted peer. For a
trusted request, the module processes aligned `Forwarded` or `X-Forwarded-*`
chains from right to left. It strips trusted proxy hops and uses the first
untrusted hop for the client-facing value. If every hop matches a trusted
proxy, the module discards the chain. Bracketed IPv6 literals such as
`[2001:db8::1]` can match a trusted CIDR. Bracketed IPv4 literals such as
`[192.0.2.1]` never match. The module discards malformed or mismatched
forwarded lists as a whole.

## Markdown output and pruning

`markdown_flavor` accepts only `commonmark` and `gfm`. `markdown_token_estimate`
adds bounded token-estimate output. `markdown_front_matter` controls supported
front-matter handling. `markdown_prune_noise` enables the built-in bounded
DOM-noise rules.

## Metrics and diagnostics

You expose metrics by placing `markdown_metrics` in a location, commonly
restricted to loopback by the handler. Native NGINX access rules can narrow
that boundary further:

```nginx
location = /markdown-metrics {
    markdown_metrics;
    allow 127.0.0.1;
    allow ::1;
    deny all;
}
```

Scrape with an `Accept` header carrying the `text/plain` media type and the
`version=0.0.4` parameter. The endpoint emits exactly
the ten frozen Prometheus families documented in
[`prometheus-metrics.md`](prometheus-metrics.md). `markdown_diagnostics` is a
read-only JSON endpoint for effective configuration, provenance, decisions,
and bounded runtime state. Its built-in access boundary is loopback-only.
Native NGINX `allow`/`deny` or authentication directives can narrow that
boundary but cannot broaden it. It accepts only `GET` and `HEAD`.

## Runtime configuration changes

The 0.9.2 contract is static. The runtime no longer has dynconf files,
watchers, dry-run promotion, or last-known-good snapshots. Change the NGINX
configuration, validate it with `nginx -t`, and reload it with
`nginx -s reload`.

## Reload and rollback

```bash
nginx -t && nginx -s reload
```

For an emergency streaming rollback, set `markdown_streaming off`. For a
compressed-input rollback, set `markdown_auto_decompress off`. Preserve the
diagnostics JSON, Prometheus response, logs, and exact configuration before
restoring the previous settings.

## Validation commands

```bash
python3 tools/release/gates/validate_config_directives.py
python3 tools/harness/detect_doc_sync.py
python3 tools/harness/detect_public_surface_drift.py
python3 tools/release/gates/validate_schema_drift.py
```

Historical migrations retain examples for removed directives under their
versioned documents. Do not copy those examples into a 0.9.2 configuration.

The authoritative removal table for 0.8.x-era directives is
[MIGRATION-0.9.0.md](MIGRATION-0.9.0.md#directive-mapping-table).  The
mapping rows below cover only removals that appeared after that table
(`markdown_streaming_auto_threshold`, `markdown_decompress_max_size`,
`markdown_parse_timeout`, `markdown_parser_budget`,
`markdown_stream_threshold`, `markdown_stream_precommit_buffer`,
`markdown_stream_flush_min`).  `nginx -t` rejects every removed directive with
NGINX's standard "unknown directive" error, because the module registers no
removed name any more. The migration-guide pointer in the error message exists
only for the 0.9.0 and 0.9.1 removals.

## Removed directives

`markdown_streaming_auto_threshold` — REMOVED. Use the explicit
`markdown_streaming off | auto | force` policy. Auto prefers streaming at
any response size after eligibility checks. Use
`markdown_limits streaming_buffer=` only to bound the streaming working set and
pre-commit replay memory. This setting does not select the upstream chunk size.

`markdown_decompress_max_size` — REMOVED. Use the
`markdown_limits decompressed_size=` key instead.

`markdown_parse_timeout` — REMOVED. Use the
`markdown_limits parser_timeout=` key instead.

`markdown_parser_budget` — REMOVED. Use the
`markdown_limits parser_budget=` key instead.

`markdown_stream_threshold` — REMOVED. No replacement. Engine selection
does not use a response-size threshold.

`markdown_stream_precommit_buffer` — REMOVED. Use the
`markdown_limits streaming_buffer=` key instead.

`markdown_stream_flush_min` — REMOVED. No replacement. Flushing uses an
internal heuristic.

`markdown_prune_selectors` — REMOVED. Use the built-in `markdown_prune_noise`
rules. Custom selector lists are no longer part of the public contract.

`markdown_prune_protection_selectors` — REMOVED. Use the built-in
`markdown_prune_noise` rules. Custom protection selectors are no longer
supported.

`markdown_dynamic_config` — REMOVED. Use validated static configuration and a
normal NGINX reload.

`markdown_dynamic_config_path` — REMOVED. Runtime configuration files are no
longer watched.

`markdown_dynconf_dry_run` — REMOVED. Validate candidate static configuration
with `nginx -t` before reloading.

The module no longer registers these removed names. A configuration that still
uses one fails `nginx -t` with NGINX's standard `unknown directive` error. There
is no module-specific migration hint.

For the complete 0.9.2 before/after removal table, see
[MIGRATION-0.9.2.md](MIGRATION-0.9.2.md#removed-active-directives--beforeafter).
