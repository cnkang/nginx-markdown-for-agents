# Agent negotiation demo

This demo shows one documentation URL serving HTML to a browser and Markdown to
an agent. It uses the published `v1.0.0-rc.3` module tarball, verifies the signed
`SHA256SUMS` file, and changes no CMS or application template.

## Run

```bash
bash docs/examples/agent-demo/run.sh
```

Requirements: Docker, curl, gpg, python3, and `sha256sum` or `shasum`. The
script selects `linux/amd64` or `linux/arm64` from `uname -m`, pulls the
official `nginx:1.26.3` image, and removes its container and temporary files on
exit. Override `DEMO_PORT` (default `18080`) or `TAG` when needed. The default
`TAG` is the published release that this demo verified. Set `TAG` to another
published release tag to exercise its artifacts. The `IMAGE` override must
stay on NGINX 1.26.3 with a glibc build, because the script downloads the
fixed `1.26.3-glibc` module tarball.

## What it proves

| Claim | How |
|-------|-----|
| The artifact comes from the published release | `SHA256SUMS.asc` is verified and its `VALIDSIG` fingerprint must equal the pinned release subkey, then the tarball digest is checked against `SHA256SUMS` |
| The same URL negotiates both representations | `Accept: text/html` and `Accept: text/markdown` are requested from one `location` |
| The response is the claimed media type | The HTML response must be `text/html`, the Markdown response must be `text/markdown`, and the Markdown `Vary` must list `Accept` |
| Content is preserved | The Markdown body has a level-one heading and is not the original HTML document |
| The response is smaller | The script prints bytes and a token estimate |

The token figure uses `tiktoken` (`cl100k_base`) when the host has it. Otherwise
the script prints a `bytes / 4` estimate and labels it as a heuristic. Treat
that fallback as an estimate, not a tokenizer measurement.

## Measured output

Run on 2026-12-14 against the published `v1.0.0-rc.2` artifact with
`nginx:1.26.3` on arm64 and `tests/corpus/complex/documentation.html`:

```text
Content-Type: text/html
Content-Type: text/markdown; charset=utf-8
Vary: Accept
HTML bytes: 5222
Markdown bytes: 2505
byte reduction: 52.0%
token estimate (bytes/4 heuristic): HTML 1306, Markdown 626
token reduction: 52.1%
PASS: same URL served HTML and Markdown from v1.0.0-rc.2
```

The default `TAG` now points to `v1.0.0-rc.3`. Its `SHA256SUMS.asc` verifies
with the same pinned subkey and its tarball digest matches `SHA256SUMS`, but
this cycle did not re-run the container demo for RC.3. The maintainer host has
no Docker and the remote runner could not reach GitHub release downloads.
Treat the byte and token figures above as the RC.2 measurement, not a fresh
RC.3 measurement.

## Disable or uninstall

- **Disable conversion:** remove `markdown_filter on;` from the `location` and
  reload NGINX. Clients then receive the original HTML again.
- **Uninstall:** remove the `load_module` line from `nginx.conf`, run
  `nginx -t`, and restart NGINX. Then remove the module package or delete the
  module file. The demo removes its container and temporary files on exit.

## Limits

This is a single-page demonstration, not a benchmark. It does not measure
latency, throughput, or memory, and it does not exercise a CMS, a CDN, or a
production TLS terminator. The Markdown output may keep inline HTML where the
source semantics need it. That is valid Markdown, not a failed conversion.
