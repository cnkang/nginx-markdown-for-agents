# Frequently Asked Questions (FAQ)

This document is for quick answers and orientation.

For canonical directive syntax and defaults, use [Configuration Guide](guides/CONFIGURATION.md). For production diagnostics and monitoring, use [Operations Guide](guides/OPERATIONS.md). For runtime design details, use [Architecture Documentation](architecture/README.md).

## General Questions

### What is NGINX Markdown for Agents?

NGINX Markdown for Agents is an NGINX filter module. It converts HTML
responses to Markdown when a client sends `Accept: text/markdown`. The Markdown
form uses fewer tokens and keeps the page structure that agents need.

### Why would I use this?

- **Reduce token usage**: Markdown is more concise than HTML, reducing LLM API costs
- **Improve content quality**: Remove boilerplate markup and focus on actual content
- **Standard content negotiation**: Uses HTTP Accept headers, no custom scraping needed
- **Preserve existing infrastructure**: Works with existing HTML backends unchanged

### How does it compare to Cloudflare's Markdown for Agents?

This project draws inspiration from Cloudflare's announcement but provides a self-hostable solution:
- **Self-hosted**: Run on your own infrastructure
- **Open source**: Full control and customization
- **NGINX integration**: Works with existing NGINX deployments
- **Flexible configuration**: Fine-grained control over conversion behavior

---

## Installation and Setup

### What are the system requirements?

- **NGINX**: 1.24.0 or higher
- **Rust**: repository builds use the pinned 1.98.1 toolchain. The public
  source-build MSRV is 1.98 (for source builds only)
- **Operating System**: macOS or Linux (x86_64 or aarch64)
- **Memory**: Start with 512 MB per worker for typical documents. Large pages
  and full-buffer conversion can need more. Set
  `markdown_limits conversion_memory` to bound the conversion budget.

Your distribution can ship an older NGINX, such as 1.22.x or earlier. Upgrade NGINX to 1.24.0 or higher first. Custom source builds below 1.24.0 are not supported.

### Do I need to rebuild NGINX?

Not always.

- If you use one of the supported official NGINX builds and a matching release artifact exists, you can install the published dynamic module. You do not need to rebuild NGINX. Check the release assets for your version.
- Use a custom NGINX build or a runtime without an exact version match? Compile the module against the exact NGINX source tree that produced the running binary. Use the same `./configure` options (module paths, feature flags) as that build. A matching-version source tree is not enough: the module ABI depends on the exact source revision and configure options, not just the version string. This applies to custom builds of NGINX 1.24.0 or higher.

You can integrate the module as either:
- **Dynamic module** (recommended): Load with `load_module`
- **Static module**: Compile it into the NGINX binary

See [Installation Guide](guides/INSTALLATION.md) for details.

### Can I use pre-compiled binaries?

Yes. Use the [Linux quick start](guides/PACKAGE_INSTALLATION.md#linux-quick-start)
for signed DEB and RPM packages. Check the NGINX package source first.
Ubuntu archive builds require the Ubuntu-native module for the installed revision.
For automatic configuration on supported official builds, use the
[signed installer](guides/INSTALLATION.md#4-secondary-install-script).

However, NGINX dynamic modules are version-specific:
- The binary must match your `nginx -v` version exactly
- Release assets can group by major.minor for readability, but you must still use the exact patch version
- If your version is not published yet, build from source or switch to one of the available pre-built versions

### Why does the installer report `missing or untrusted: basename` on Ubuntu?

The v0.9.5 installer rejects the Rust coreutils target under
`/usr/lib/cargo/bin/coreutils/` on Ubuntu 26.04. Check it with
`readlink -f /usr/bin/basename`. Keep the system links and permissions intact.
For Ubuntu archive NGINX, set `SOURCE=ubuntu` and run the
[signed DEB procedure](guides/PACKAGE_INSTALLATION.md#download-and-install).
A successful checksum check verifies the downloaded installer. It cannot
establish compatibility with your NGINX build.

### Why does Bash report `RELEASE_KEY_PATH: set RELEASE_KEY_PATH`?

Older examples require a path to the project public key and a trusted signing
subkey fingerprint. The Bash expression `${RELEASE_KEY_PATH:?...}` checks
the variable without assigning it. Use the complete
[download and install block](guides/PACKAGE_INSTALLATION.md#download-and-install).
Confirm the fingerprint independently before you run it. Keep both the
signature and package checksum checks.

### Does it work with Docker?

Yes. The usual pattern is to add the published dynamic module or a source build step to your image. Then load it from `nginx.conf`.

This repository now ships an official-image source-build template:
- `examples/docker/Dockerfile.official-nginx-source-build`

It targets the common official tags:
- `nginx:mainline`
- `nginx:mainline-alpine`
- `nginx:stable`
- `nginx:stable-alpine`

The Dockerfile clones this repository in the build stage and compiles the module there. It then copies the built module into a clean official `nginx` runtime image. The build stage keeps the repository isolated from the runtime image. This produces a self-contained image.

See [Installation Guide](guides/INSTALLATION.md) for build and verification commands.

---

## Configuration

### How do I enable conversion for my entire site?

Set `markdown_filter on;` at the `http` or `server` level:

```nginx
http {
    markdown_filter on;
    # ... other settings
}
```

For rollout patterns and exceptions by path, see [Deployment Examples](guides/DEPLOYMENT_EXAMPLES.md).

### How do I exclude specific paths from conversion?

Use `markdown_filter off;` in specific locations:

```nginx
location /api/ {
    markdown_filter off;
}
```

### What happens if conversion fails?

By default, the module uses a fail-open strategy (`markdown_error_policy pass;`). It returns the original eligible HTML response for failures before the response commit. After the module sends headers for streaming output, it can no longer restore the original body. It finishes the remaining Markdown safely when it can. If safe completion is impossible, it aborts with truncated output. The same applies when the replay buffer overflows before the response commit. The module then falls back to the configured policy (safe streaming, full-buffer conversion, or fail-closed rejection) rather than replaying a partial body. If you want strict behavior instead, `markdown_error_policy fail_closed;` makes failures fail-closed.

For the canonical directive behavior, see [Configuration Guide](guides/CONFIGURATION.md). For the exact runtime branches, see [Request Lifecycle](architecture/REQUEST_LIFECYCLE.md).

### How do I adjust resource limits?

Use these directives:

```nginx
markdown_limits conversion_memory=10m conversion_timeout=5s parser_timeout=5s;
```

For defaults, examples, and tradeoffs, see [Configuration Guide](guides/CONFIGURATION.md) and [Configuration to Behavior Map](architecture/CONFIG_BEHAVIOR_MAP.md).

---

## Performance

### What is the performance impact?

There is no single fixed overhead number that applies to every deployment. Performance depends on:

- document size and complexity
- whether upstream responses need decompression
- enabled features such as token estimation or YAML front matter
- system resources, cache behavior, and concurrency

The full-buffer path buffers the eligible response before conversion. Large HTML bodies are the main driver of latency and memory use. Use your own workload to establish baselines, then tune limits and rollout scope accordingly.

### How can I improve performance?

1. **Enable HTTP caching**: Reuse converted variants through cache validators
   and `Vary: Accept`.
2. **Tune limits**: Set `markdown_limits conversion_memory=...` and
   `markdown_limits conversion_timeout=...` to bound resource use. Lower limits
   can reject work; they do not make conversion faster.
3. **Disable optional features**: Turn off token estimation and front matter if
   you do not need them.
4. **Use CommonMark**: Select `markdown_flavor commonmark` unless you need GFM
   tables or task lists.

See [Performance Tuning](guides/PERFORMANCE_TUNING.md) for details.

### Does it support streaming?

Yes. Bounded streaming applies only when you configure `markdown_streaming auto`
or `markdown_streaming force` explicitly. The unset default and
`markdown_streaming off` use bounded full-buffer processing. With `auto`, the
module prefers the bounded streaming engine for every eligible response,
independent of response size. A response that is eligible for conversion but
blocked from streaming uses the full-buffer engine. A response that is not
eligible for conversion passes through unchanged. `markdown_streaming force`
prefers streaming for every eligible response when no hard blocker applies.
`markdown_cache_validation full` is a hard blocker that routes to full-buffer
regardless of the streaming policy. Combining `force` with `full` fails
during `nginx -t`. See
[Request Lifecycle](architecture/REQUEST_LIFECYCLE.md) and
[ADR-0023](architecture/ADR/0023-single-streaming-policy.md) for the current
single-policy contract (ADR-0007 records the superseded v0.6.0 reasoning).

---

## Compatibility

### Does it work with PHP applications?

Yes. Enable conversion in the PHP location block:

```nginx
location ~ \.php$ {
    markdown_filter on;
    fastcgi_pass 127.0.0.1:9000;
    # ... other fastcgi settings
}
```

See [example configuration](../examples/nginx-configs/02-minimal-php-fpm.conf).

### Does it work with WordPress?

Yes, WordPress is a PHP application, so the PHP-FPM configuration applies.

### Does it work with reverse proxies?

Yes, it works with any HTTP backend. Just enable conversion in the proxy location:

```nginx
location / {
    markdown_filter on;
    proxy_pass http://backend;
}
```

If you want the simplest first rollout, you can temporarily disable upstream compression with `proxy_set_header Accept-Encoding "";`. Once you verify the path, the module can also handle upstream `gzip`, `br`, and `deflate` responses directly. Start with the disabled-compression setup, then enable compression handling. Verify the passthrough path first.

### Does it work with CDNs?

Yes, when the CDN forwards `Accept` and separates the two representations.
1. Make sure that the CDN passes the `Accept` header to the origin.
2. Configure the CDN to honor `Vary: Accept` or include `Accept` in its cache
   key. A URL-only cache mixes HTML and Markdown.
3. For bot-targeted conversion with `markdown_filter $var` and
   `markdown_accept force`, also include the bot selector or User-Agent in the
   key. The module does not emit `Vary: User-Agent`.
4. The module handles upstream compression from the origin. Keep
   `Vary: Accept-Encoding` separate from `Vary: Accept`.

See [CDN and Shared Caches](guides/DEPLOYMENT_EXAMPLES.md#cdn-and-shared-caches)
for the full contract, purge steps, and verification commands.

### What about compressed responses?

The module automatically detects and decompresses supported upstream compressed content (`gzip`, `br`, `deflate`). This happens as part of the conversion path through the `markdown_auto_decompress` directive (default: on). The decompression budget comes from `markdown_limits decompressed_size=<size>` and `decompression_ratio=<N>`. The module applies these limits to prevent zip-bomb amplification. This covers all three common encodings.

Decoding runs in both processing paths: the full-buffer path and the
streaming path (members stream through gzip/deflate/Brotli decoders with
cumulative budget enforcement and truncation rejection). Brotli streaming
requires a build with `NGX_HTTP_BROTLI` support. Without it, Brotli falls
back to bounded full-buffer decoding. See
[DECOMPRESSION.md](features/DECOMPRESSION.md) for the member-lifecycle and
budget model.

**Recommended decompression strategies** (in order of preference):

1. **Strip `Accept-Encoding` at the proxy** (zero decompression cost):
   ```nginx
   proxy_set_header Accept-Encoding "";
   ```
   Prevents upstream from compressing at all. Best for internal networks where bandwidth is not a concern.

2. **Use NGINX's `gunzip` module** (gzip only, lower overhead):
   ```nginx
   gunzip on;
   proxy_set_header Accept-Encoding gzip;  # only request gzip
   markdown_filter on;
   ```
   In the standard chain the markdown filter runs before `gunzip`, so `gunzip` does not decompress input for conversion. Use it only when your build explicitly orders `gunzip` before the markdown filter. It supports gzip only and does not handle `deflate` or `br`.

3. **Module's built-in `auto_decompress`** (gzip + deflate + brotli):
   ```nginx
   markdown_filter on;
   markdown_auto_decompress on;           # default
   markdown_limits decompressed_size=20m decompression_ratio=100;
   ```
   This fallback covers forced upstream compression. Use it if you cannot
   or do not want to modify proxy configuration. Handles all three formats.
   Slightly higher overhead than `gunzip` because it operates inside the
   module's conversion path.

**When to prefer `gunzip` over built-in decompression**: Use `gunzip on` with `markdown_auto_decompress off` only when your NGINX build includes `gunzip` and you have verified that it runs before the markdown filter. In the standard chain, the markdown filter runs first, so `gunzip` does not help conversion. A Markdown client that sends `Accept-Encoding: gzip` still receives a compressed response, and the module passes it through without conversion. Keep `markdown_auto_decompress on` for those clients and for brotli or deflate.

For operational guidance, see [Operations Guide](guides/OPERATIONS.md).

---

## Troubleshooting

### Why am I getting HTML instead of Markdown?

Common causes:
1. **Module not enabled**: Check `markdown_filter on;` is set
2. **Missing Accept header**: Make sure that the client sends `Accept: text/markdown`
3. **Variable map mismatch** (when using `markdown_filter $var`):
   - Exact `map $http_accept` strings often miss real-world multi-value `Accept` headers
   - Use regex map rules for `Accept` matching
   - Prefer `$uri` over `$request_uri` for extension checks (query strings can break matches)
   - If the map intentionally selects `text/*` clients, pair that scope with `markdown_accept force;`
4. **Response not eligible**: Must be 200 status with `text/html` content type
5. **Size limit exceeded**: Response larger than `markdown_limits conversion_memory=...`

If you need to trace the decision path rather than just the checklist, use [Request Lifecycle](architecture/REQUEST_LIFECYCLE.md). The [Configuration to Behavior Map](architecture/CONFIG_BEHAVIOR_MAP.md) also helps.

### Why is conversion failing?

Check the error log for specific error messages:

```bash
tail -f /var/log/nginx/error.log | grep markdown
```

Common issues:
- **Malformed HTML**: Invalid HTML structure
- **Timeout**: Conversion taking too long
- **Memory**: Insufficient memory for large documents

### How do I debug conversion issues?

1. **Enable debug logging**:
   ```nginx
   error_log /var/log/nginx/error.log debug;
   ```

2. **Check metrics**:
   ```bash
   curl -H "Accept: text/plain; version=0.0.4" http://localhost/markdown-metrics
   ```

3. **Test with curl**:
   ```bash
   curl -v -H "Accept: text/markdown" http://localhost/test
   ```

### Why is caching not working correctly?

The fix depends on where the cache sits.

- **NGINX `proxy_cache` in the same server as the module:** `proxy_cache`
  stores the upstream HTML before the markdown output filter runs. A cache hit
  replays that HTML and the module converts it again. The cache key does not
  need `$http_accept` when the upstream response does not vary on Accept.
  Check the actual response headers and the cache configuration first.
- **A CDN or other cache of the final response:** the cache must forward
  `Accept` and must honor `Vary: Accept` or include `Accept` in its key.
  Otherwise HTML and Markdown share one entry. Bot-targeted conversion with
  `markdown_accept force` also needs the User-Agent selector in the key.
  Purge the URL after you change the rule.

Both HTML and Markdown responses selected through Accept negotiation include
`Vary: Accept`. A skip path can omit the header. See
[CDN and Shared Caches](guides/DEPLOYMENT_EXAMPLES.md#cdn-and-shared-caches)
for the full cache contract.

---

## Security

### Is it safe to use in production?

Yes, the module includes multiple security protections:
- Memory-safe Rust implementation
- XSS prevention through sanitization
- XXE attack prevention
- SSRF protection for URLs
- Resource limits to prevent DoS

### Does it expose sensitive information?

No, the module only converts HTML to Markdown. It does not expose information that is not already present in the HTML response. The module changes response headers as part of conversion, including setting `Content-Type` to `text/markdown`, updating `ETag`, and adding `Cache-Control: private` for authenticated responses. These header changes reflect the converted content, not new information.

### When do I convert authenticated requests?

You can, but consider:
- Use `markdown_auth_policy deny;` to skip authenticated requests
- Or use `markdown_auth_policy allow;` with proper cookie detection
- The module automatically adds `Cache-Control: private` for Markdown responses generated from authenticated requests

See [Configuration Guide](guides/CONFIGURATION.md) for the canonical directive semantics.

### How do I secure the metrics endpoint?

The handler already enforces localhost-only access. In practice, keep explicit NGINX `allow`/`deny` rules on the metrics location. This further restricts access and makes the intended policy obvious in configuration:

```nginx
location /markdown-metrics {
    markdown_metrics;
    allow 127.0.0.1;
    allow ::1;
    deny all;
}
```

For response formats, metric fields, and monitoring usage, see [Configuration Guide](guides/CONFIGURATION.md) and [Operations Guide](guides/OPERATIONS.md).

---

## Features

### Which Markdown flavor does the module support?

The module supports two flavors:
- **CommonMark** (default): Standard Markdown specification
- **GFM** (GitHub Flavored Markdown): Includes tables, strikethrough, task lists

### Does it support tables?

Yes, when using GFM flavor:

```nginx
markdown_flavor gfm;
```

### Can it extract metadata?

Yes, enable YAML front matter:

```nginx
markdown_front_matter on;
```

This adds metadata (title, description, URL) at the beginning of the Markdown output.

### Does it estimate token counts?

Yes, enable token estimation:

```nginx
markdown_token_estimate on;
```

This adds an `X-Markdown-Tokens` header with the estimated token count.

### What about images and links?

- **Images**: Converted to Markdown image syntax `![alt](url)`
- **Links**: Converted to Markdown link syntax `[text](url)`
- **Relative URLs**: Resolved against the base URL derived from the request
  when one is available; otherwise preserved as-is
- **Absolute URLs**: Preserved as-is

---

## Development

### How do I contribute?

See [CONTRIBUTING.md](../CONTRIBUTING.md) for contribution guidelines.

### How do I report bugs?

Use the repository's issue tracker. Include:
- NGINX version
- Module version
- Configuration
- Error logs
- Steps to reproduce

### How do I request features?

Open a feature request in the issue tracker with:
- Use case description
- Expected behavior
- Why this is valuable

### Where is the source code?

The project organizes itself as:
- `components/rust-converter/` - Rust conversion library
- `components/nginx-module/` - NGINX C module
- `docs/` - Documentation
- `tests/` - Test suites

The layout separates the Rust conversion engine from the NGINX integration layer.

---

## Comparison with Alternatives

### vs. Custom HTML scraping

**Advantages:**
- Standard HTTP content negotiation
- No custom scraping logic needed
- Consistent output format
- Maintained and tested

**Disadvantages:**
- Requires NGINX module installation
- Some setup complexity

### vs. Client-side conversion

**Advantages:**
- Centralized conversion logic
- Consistent across all clients
- Reduced client complexity
- Better caching

**Disadvantages:**
- Server-side resource usage
- Requires module installation

### vs. Application-level conversion

**Advantages:**
- Works with existing applications
- No application changes needed
- Centralized at edge/proxy layer

**Disadvantages:**
- Additional NGINX module
- Some performance overhead

---

## Getting Help

### Where can I find more documentation?

- [README](../README.md) - Project overview and quick start
- [Deployment Examples](guides/DEPLOYMENT_EXAMPLES.md) - NGINX config examples and verification
- [Build Instructions](guides/BUILD_INSTRUCTIONS.md) - Building the module
- [Installation Guide](guides/INSTALLATION.md) - Installation steps
- [Configuration Guide](guides/CONFIGURATION.md) - Configuration reference
- [Operations Guide](guides/OPERATIONS.md) - Monitoring and troubleshooting
- [Architecture Documentation](architecture/README.md) - Structure, lifecycle, and design rationale

### How do I get support?

1. Check this FAQ
2. Review the documentation
3. Search closed issues
4. Open a new issue if needed

### Is there a community?

Check the repository for:
- Issue tracker
- Discussions (if enabled)
- Contributing guidelines

---

## License and Legal

### What is the license?

Licensed under the BSD 2-Clause "Simplified" License (`BSD-2-Clause`).

### Can I use this commercially?

Yes. BSD-2-Clause allows commercial use.

### Do I need to attribute?

Yes. Keep the copyright notice and license text in source and binary redistributions.

---

## Roadmap

### Where can I find future direction?

Use the roadmap section in [README](../README.md#roadmap) for broad project direction. Check the issue tracker for current feature requests and discussion.

### Can I sponsor development?

Check the repository for sponsorship information (if available).

---

*Last updated: August 18, 2026*


## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0.0-rc.3 | 2026-12-18 | Hermes | Clarified CDN caching requirements and separated local proxy_cache from CDN caching. |
| 0.9.2 | 2026-08-18 | Hermes | Require exact NGINX source tree + matching configure options for custom source builds |
| 0.9.1 | 2026-07-13 | Kang | Align legacy directive references with 0.9.0 Config V2 implementation (markdown_limits, markdown_error_policy, markdown_accept, markdown_cache_validation; retire markdown_large_body_threshold) |
| 0.7.0 | 2026-05-19 | Kang | Added decompression budget guidance, v0.7.0 error codes and directives |
| 0.6.2 | 2026-05-08 | Kang | Unified version narrative to 0.6.2 current release line |
| 0.5.0 | 2026-04-21 | docs-standardization | Standardized formatting, added mermaid diagrams where applicable, verified directive accuracy against code, added update tracking section |
