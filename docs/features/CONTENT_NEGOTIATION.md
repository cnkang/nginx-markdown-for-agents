# Content Negotiation

## Overview

```mermaid
flowchart TD
    Client["Client Request"] --> Accept{"Accept Header?"}
    Accept -->|"text/markdown"| Convert["Convert to Markdown"]
    Accept -->|"text/html"| PassHTML["Pass HTML Through"]
    Accept -->|"*/* or text/*"| PassHTML
    Accept -->|"application/json"| PassHTML
    Convert --> Response["Response with<br/>Content-Type: text/markdown"]
    PassHTML --> Response2["Response with<br/>Content-Type: text/html"]
    style Convert fill:#009639,color:#fff
```

Wildcards (`*/*`, `text/*`) pass through under the default `strict`
policy. Only an explicit `markdown_accept force` converts a wildcard-only
Accept header.

This module implements HTTP content negotiation to serve Markdown representations of HTML content. Clients request Markdown using the standard `Accept` header. The module then decides whether to convert the response. Eligibility rules and configuration drive that decision.

## How It Works

### Basic Flow

```
Client Request
  └─> Accept: text/markdown
       └─> NGINX receives request
            └─> Proxy to backend
                 └─> Backend returns HTML
                      └─> Module checks eligibility
                           └─> Convert to Markdown
                                └─> Return with Content-Type: text/markdown
```

### Accept Header Parsing

The module parses the `Accept` header to determine if the client wants Markdown:

**Explicit Request (Default Behavior)**:
```http
Accept: text/markdown
```

**With Quality Values**:
```http
Accept: text/html, text/markdown;q=0.9
```

**Multiple Types**:
```http
Accept: text/html, application/json, text/markdown
```

The module looks for `text/markdown` in the Accept header. The module evaluates quality values (q-parameters) per RFC 9110 §12.5.1. The
Rust negotiation engine (`markdown_negotiate_accept`) compares the q-values of
`text/markdown` and `text/html` only. It ignores other media types. Equal
q-values select Markdown. For example, `Accept: text/html;q=0.8, text/markdown;q=0.9` correctly selects Markdown.

### Accept Policy

By default, wildcard Accept headers do NOT trigger conversion:

```http
Accept: */*           → No conversion (returns HTML)
Accept: text/*        → No conversion (returns HTML)
```

Use `markdown_accept force` only for a scope where conversion should proceed
regardless of the incoming `Accept` header:

```nginx
location /docs/ {
    markdown_filter on;
    markdown_accept force;
}
```

With `markdown_accept force`, all eligible media types follow the conversion
path, including requests with wildcard or missing `Accept` headers:
```http
Accept: */*           → Conversion enabled
Accept: text/*        → Conversion enabled
Accept: text/markdown → Conversion enabled
```

## Configuration

### Basic Enablement

```nginx
location /api/ {
    markdown_filter on;
    proxy_pass http://backend;
}
```

### Variable-Driven Negotiation

For more control, use NGINX variables:

```nginx
# Define Accept header matching
map $http_accept $markdown_accept {
    default 0;
    "~*(^|,)\\s*text/markdown(\\s*;|,|$)" 1;
    "~*(^|,)\\s*text/\\*(\\s*;|,|$)" 1;
}

# Define path matching
map $request_uri $markdown_path {
    default 0;
    "~*\\.html$" 1;
}

# Combine conditions
map "$markdown_accept:$markdown_path" $enable_markdown {
    default 0;
    "1:1" 1;  # Both Accept and path match
}

server {
    location / {
        markdown_filter $enable_markdown;
        proxy_pass http://backend;
    }
}
```

## Response Headers

### Content-Type

The module sets the Content-Type header for converted responses:

```http
Content-Type: text/markdown; charset=utf-8
```

The charset is always UTF-8, as the converter produces UTF-8 output.

### Vary Header

The module automatically adds the `Vary` header to indicate that the response varies based on the Accept header:

```http
Vary: Accept
```

This is critical for correct caching behavior. Without it, caches might serve the wrong variant to clients.

If the upstream response already has a `Vary` header, the module adds `Accept`
to the existing list:

```http
Upstream:  Vary: User-Agent
Module:    Vary: User-Agent, Accept
```

The module does not add a duplicate when the list already contains `Accept`.
It also leaves `Vary: *` unchanged. The wildcard tells caches not to reuse the stored
response without successful revalidation. It does not list request headers.

## Eligibility Rules

Not all requests are eligible for conversion. The module checks:

### Request Method
- `GET` → Eligible
- `HEAD` → Eligible
- `POST`, `PUT`, `DELETE`, and so on → Not eligible

### Response Status
- `200 OK` → Eligible
- `3xx`, `4xx`, `5xx` → Not eligible

### Content-Type
- `text/html` → Eligible
- `text/html; charset=utf-8` → Eligible
- `application/json` → Not eligible
- `image/png` → Not eligible

### Response Size
- The module uses the selected `markdown_streaming off|auto|force` mode:
  - **Full-buffer engine**: Responses within `markdown_limits conversion_memory=<size>` are eligible for conversion.
  - **Streaming engine**: `auto` prefers streaming for every response that
    clears the eligibility gates, falling back to the full-buffer engine when a
    response stays eligible for conversion but cannot stream. `force` selects
    streaming where the request is otherwise eligible. The working buffer stays
    bounded by `markdown_limits streaming_buffer=<size>`.
    `conversion_memory` remains the hard cumulative input limit for the
    streaming path: the total bytes buffered across the request (pending
    input plus replay window) never exceeds it, so a large response that
    would exceed `conversion_memory` is not eligible for streaming either.
- Responses with a known size that exceed all applicable limits → Not
  eligible (passthrough). `markdown_limits conversion_memory=<size>`
  bounds chunked responses and responses without a Content-Length. On
  those paths, an overrun triggers `markdown_error_policy` with reason
  `memory_budget_exceeded` instead of the size-based passthrough gate.

### Other Conditions
- Range requests → Not eligible (bypass)
- Chunked responses with excluded content types → May bypass conversion (see
  `markdown_stream_excluded_types`)

## Testing Content Negotiation

### Test Markdown Conversion

```bash
curl -H "Accept: text/markdown" http://localhost/page.html
```

Expected response:
```http
HTTP/1.1 200 OK
Content-Type: text/markdown; charset=utf-8
Vary: Accept

# Page Title

Content in Markdown format...
```

### Test HTML Passthrough

```bash
curl -H "Accept: text/html" http://localhost/page.html
```

Expected response:
```http
HTTP/1.1 200 OK
Content-Type: text/html

<!DOCTYPE html>
<html>...
```

### Test Accept Policy

```bash
# Without markdown_accept (default: strict)
curl -H "Accept: */*" http://localhost/page.html
# Returns HTML

# With markdown_accept force (intentional unconditional conversion).
# Prerequisite: configure `markdown_accept force;` in the http/server/location
# block and reload NGINX before running this probe.
curl -H "Accept: */*" http://localhost/page.html
# Returns Markdown
```

## Common Patterns

### Bot-Targeted Conversion (User-Agent Based)

Some AI crawlers and agent bots do not send `Accept: text/markdown` in their requests. If you want these bots to receive Markdown automatically when they fetch `text/html` pages, use a variable-driven `markdown_filter` together with the supported `markdown_accept force` policy. This keeps the override in the module's request-selection path.

This approach is useful because:

- Many AI crawlers (ClaudeBot, GPTBot, and so on) request pages with a standard browser-like `Accept` header and have no built-in mechanism to ask for Markdown.
- Selecting the module with `markdown_filter` and `markdown_accept force` lets the module's existing eligibility logic handle the rest, without rewriting the upstream request headers.
- Operators retain full control over which bots receive Markdown and can add or remove User-Agent patterns through configuration alone.

```nginx
map $http_user_agent $markdown_for_bot {
    default         0;
    "~*ClaudeBot"   1;
    "~*GPTBot"      1;
    "~*Googlebot"   1;
}

server {
    listen 80;

    location / {
        markdown_filter $markdown_for_bot;
        markdown_accept force;
        proxy_pass http://backend;
    }
}
```

With this configuration:

- Requests from ClaudeBot, GPTBot, or Googlebot select the module and use `markdown_accept force`, which causes eligible `text/html` responses to convert to Markdown.
- Requests from all other clients skip the module through the variable-driven filter. Their upstream Accept headers are not rewritten.

The module's standard eligibility checks (status code, content type, size limits, and so on) still apply. Only responses that pass all checks get converted.

Because the module derives the selection variable from `$http_user_agent`, a shared
cache must keep bot and non-bot variants separate. Either emit
`Vary: User-Agent` at the caching boundary or include the normalized bot
selection (for example `$markdown_for_bot`) in the cache key. Do not let a
Markdown response selected for a bot populate the cache entry served to an
ordinary browser, or vice versa.

```nginx
map $http_user_agent $is_ai_bot {
    default         0;
    "~*ClaudeBot"   1;
    "~*GPTBot"      1;
}

location / {
    markdown_filter $is_ai_bot;
    markdown_accept force;
    proxy_pass http://backend;
}
```

This enables the module only for matching bots, so non-bot requests skip the filter entirely.

### API Gateway Pattern

Serve Markdown to agents, HTML to browsers:

```nginx
location /docs/ {
    markdown_filter on;
    markdown_accept strict;  # Explicit opt-in only
    proxy_pass http://docs-backend;
}
```

### Content API Pattern

Serve multiple formats based on Accept:

```nginx
map $http_accept $response_format {
    default "html";
    "~*text/markdown" "markdown";
    "~*application/json" "json";
}

location /content/ {
    markdown_filter on;
    # Additional logic for JSON responses
    proxy_pass http://content-backend;
}
```

### Path-Based Negotiation

Only convert specific paths:

```nginx
map $request_uri $markdown_eligible {
    default 0;
    "~*/articles/" 1;
    "~*/docs/" 1;
}

server {
    location / {
        markdown_filter $markdown_eligible;
        proxy_pass http://backend;
    }
}
```

## Troubleshooting

### Conversion Not Happening

Check:
1. `markdown_filter on` is set
2. Client sends `Accept: text/markdown`
3. Response is `200 OK` with `Content-Type: text/html`
4. Response size is within `markdown_limits conversion_memory=<size>`

Debug with verbose curl:
```bash
curl -v -H "Accept: text/markdown" http://localhost/page.html
```

### Wrong Variant Served from Cache

Check:
1. `Vary: Accept` header is present
2. Cache key includes Accept header
3. Upstream cache respects Vary header

For NGINX proxy cache:
```nginx
proxy_cache_key "$scheme$request_method$host$request_uri$http_accept";
```

### Variable-Driven Filter Not Working

Check:
1. Variable resolves to expected value (use `add_header X-Debug $var;`)
2. The module evaluates the variable at the correct phase
3. Map syntax is correct

Debug variable values:
```nginx
add_header X-Markdown-Filter $enable_markdown always;
```

## Performance Considerations

### Accept Header Parsing

Accept header parsing is lightweight and happens early in the request lifecycle. The performance impact is negligible.

### Variable Evaluation

Using variables for `markdown_filter` adds minimal overhead. NGINX evaluates variables efficiently.

### Caching

Proper content negotiation with `Vary: Accept` ensures correct caching:
- The cache stores HTML and Markdown variants separately
- Clients receive the correct variant
- Cache hit rates remain high

## Related Documentation

- [CONFIGURATION.md](../guides/CONFIGURATION.md) - Configuration directives
- [REQUEST_LIFECYCLE.md](../architecture/REQUEST_LIFECYCLE.md) - Request processing flow
- [CACHE_AWARE_RESPONSES.md](CACHE_AWARE_RESPONSES.md) - Caching and ETags
- [OPERATIONS.md](../guides/OPERATIONS.md) - Troubleshooting guide

## Implementation Details

The content negotiation logic lives in:
- `components/nginx-module/src/ngx_http_markdown_accept.c` - Accept header parsing
- `components/nginx-module/src/ngx_http_markdown_eligibility.c` - Eligibility checks
- `components/nginx-module/src/ngx_http_markdown_filter_module.c` - Main filter logic

For implementation details, see the source code and inline comments.


## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 0.9.2 | 2026-08-18 | Hermes | Document conversion_memory as the hard cumulative input limit for the streaming path |
| 0.9.1 | 2026-07-13 | Kang | Align legacy directive references with 0.9.0 Config V2 implementation (markdown_limits, markdown_error_policy, markdown_accept, markdown_cache_validation; retire markdown_large_body_threshold) |
| 0.6.2 | 2026-05-08 | Kang | Unified version narrative to 0.6.2 current release line |
| 0.5.0 | 2026-04-21 | docs-standardization | Standardized formatting, added mermaid diagrams where applicable, verified directive accuracy against code, added update tracking section |
