# ADR-0008: Noise Pruning Enabled by Default

**Status**: Accepted
**Date**: 2026-04-28
**Context**: v0.6.0 Production Readiness Release

> **Superseded in part (0.9.2):** The selector directives `markdown_prune_selectors` and `markdown_prune_protection_selectors` left the command table. Only `markdown_prune_noise` remains.

## Context

v0.5.x ships noise pruning as an opt-in Cargo feature (`prune_noise_regions`).
When enabled, it removes the built-in structural selectors `nav`, `footer`,
and `aside`, which have little value for AI-agent consumption. This typically
reduces output volume by 15–60% depending on page noise ratio. Pruning does
**not** guarantee that it touches only non-content regions. This is because
tag-name matching also removes meaningful content inside those regions. For
example, it removes inline text from a navigation block.

The decision below resolved v0.5.x limitations 1–3 in the 0.6.0 design.
0.9.2 later removed the custom selector directives, so only limitation 1
(default-enabled pruning) and limitation 4 remain current:

1. Pruning is opt-in at compile time — operators must rebuild with `--features prune_noise_regions` (resolved: default-enabled, see Feature Gate Change)
2. No runtime configuration — selectors stay hardcoded defaults (historical 0.6.0 resolution via `markdown_prune_selectors`, removed in 0.9.2)
3. No protection mechanism — operators cannot exclude specific subtrees from pruning (historical 0.6.0 resolution via `markdown_prune_protection_selectors`, removed in 0.9.2)
4. No empty-output fallback — if pruning removes everything, the result is an empty Markdown string (still true, see "Empty-Output Fallback")

## Decision

Make noise pruning a default-enabled feature in v0.6.0 with runtime
configuration and protection selectors. The sections below record that
0.6.0 design. 0.9.2 removed the custom selector directives, so only
`markdown_prune_noise` remains current.

### Feature Gate Change

- Cargo.toml: `default = ["prune_noise_regions"]` (was `default = []`)
- `prune_noise_regions` remains a Cargo feature for conditional compilation, but is now included in default features

### New C Configuration Directives (0.6.0 design)

`markdown_prune_noise` remains current. The two selector directives in this
table are historical: 0.9.2 removed them from the command table.

| Directive | Default | Context | Description | Current status |
|---|---|---|---|---|
| `markdown_prune_noise` | `on` | http, server, location | Enable/disable noise pruning at runtime | Current |
| `markdown_prune_selectors` | built-in defaults | http, server, location | Tag names for regions to prune (replaces defaults) | Historical (removed in 0.9.2) |
| `markdown_prune_protection_selectors` | (empty) | http, server, location | Tag names for regions to protect from pruning | Historical (removed in 0.9.2) |

### Default Prune Selectors

```
nav, footer, aside
```

> **v0.6.0 scope**: Pruning matches by HTML tag name only. CSS
> selector syntax (`.class`, `#id`, `[role="..."]`) defers to a
> future release. Operators should use tag-name selectors.

### Protection Selectors

When an element matches both a prune selector and a protection selector, protection wins. This allows operators to keep entire tag-name families (for example all `nav` elements) while pruning others.

Tag-name-only selectors apply to **all** elements matching the selected tag names. A protection selector such as `nav` protects every `nav` element, not a specific instance. Tag-name selectors alone cannot protect individual nav or footer instances. Class/id-based protection (`.class`, `#id`) defers to a future release.

### Empty-Output Fallback (Deferred)

Not implemented in 0.9.x. If pruning removes all content from the output, the
module delivers the empty Markdown string as a converted result and reports the
normal `converted` outcome. The delivered zero-length body and the conversion
metrics make the emptied output observable. The reason registry defines no
prune-specific reason code.

> **Future behavior (deferred)**: a future implementation MUST compare the
> pruned output with the unpruned result before commit and preserve the
> unpruned result when pruning removes all meaningful content, so an empty
> result is never committed as a successful converted response.

The fallback design below stays deferred because it needs all three of the
following, and none fits the 0.9.2 freeze:

1. A `prune_empty_fallback` reason code in the reason registry with a
   `log_decision()` callsite
2. A `prune_empty_fallback_total` metric family outside the frozen v1 set of
   exactly 10 families
3. Replay-capable rollback: return the unpruned conversion result only when
   the converter has not committed output and all consumed input remains
   fully replayable

Independent of pruning, streaming conversion failures after the replay window
**always enforce fail-closed behavior**. Replay-window exhaustion is a hard
safety boundary, not a policy choice. The configured streaming failure policy
(including fail-open) applies only when the pre-commit replay precondition
remains satisfied. Operators who need to avoid empty results should set
`markdown_prune_noise off`. Custom protection selectors left the command
table in 0.9.2, so they are no longer an available mitigation.

### New FFI Fields

| Struct | Field | Type | Description |
|---|---|---|---|
| `MarkdownOptions` | `prune_noise` | `u32` | 0=off, 1=on |
| `MarkdownOptions` | `prune_selectors_ptr` | `*const c_char` | NUL-delimited selector string (pool-allocated) |
| `MarkdownOptions` | `prune_selectors_len` | `usize` | Byte length of selectors string |
| `MarkdownOptions` | `prune_protection_selectors_ptr` | `*const c_char` | NUL-delimited protection selector string |
| `MarkdownOptions` | `prune_protection_selectors_len` | `usize` | Byte length of protection selectors |

### Rust PruneConfig

```rust
pub struct PruneConfig {
    pub enabled: bool,
    pub selectors: Vec<CssSelector>,
    pub protection_selectors: Vec<CssSelector>,
}
```

## Rationale

1. Noise pruning is the highest-impact feature for AI agent consumers — reducing output volume improves token efficiency and response quality.
2. Making it default-enabled removes the build-time opt-in barrier that prevented most deployments from using it.
3. Runtime configuration (on/off, custom selectors) provides escape hatches for operators who need different behavior.
4. Protection selectors solve the "pruning too much" problem without requiring operators to rebuild with different defaults.
5. The empty-output fallback (see Empty-Output Fallback above) stays deferred. In 0.9.x aggressive pruning can produce an empty result, and operators mitigate with `markdown_prune_noise off`.

## Consequences

- **Positive**: AI agents get cleaner, more focused Markdown by default. Output volume decreases 15–60%. The historical 0.6.0 design also allowed runtime selector customization without a rebuild. 0.9.2 removed those selector directives.
- **Negative**: Default behavior change from 0.5.x (where pruning was opt-in). Some HTML pages may have content removed that operators expect to see.
- **Mitigation**: `markdown_prune_noise off` restores 0.5.x behavior. Custom protection selectors are unavailable after 0.9.2. No empty-output fallback exists in 0.9.x (see Empty-Output Fallback above). Migration guide documents the change.

## Compatibility Contract

| Default | 0.5.x | 0.6.0 |
|---|---|---|
| `prune_noise_regions` feature | opt-in | default-enabled |
| `markdown_prune_noise` | N/A | `on` |

**Rollback**: Set `markdown_prune_noise off;` at http level, or rebuild with `--no-default-features`.

## Implementation Sketch

1. Cargo.toml: add `prune_noise_regions` to default features
2. Add `prune_noise`, `prune_selectors_ptr/len`, `prune_protection_selectors_ptr/len` to `MarkdownOptions` FFI struct
3. Add `PruneConfig` struct in Rust `pruning.rs`
4. Add `markdown_prune_noise`, `markdown_prune_selectors`, `markdown_prune_protection_selectors` directives in C
5. Add `prune_noise`, `prune_selectors`, `prune_protection_selectors` fields to `ngx_http_markdown_conf_t`
6. Implement protection-selector priority (protection wins over prune)
7. A future line would implement the deferred empty-output fallback. See
   Empty-Output Fallback above. It would use a `prune_empty_fallback` reason
   code and metric outside the frozen v1 set.
8. Update `ngx_http_markdown_prepare_conversion_options()` to set FFI fields
9. Update `decode_options()` in Rust to read new fields
10. Add unit tests for selector matching and protection priority (the
    empty-output fallback stays deferred, see Empty-Output Fallback above,
    and the tests exclude it)
11. Add E2E tests for pruning with custom/protection selectors

## Relationship to Other ADRs

- [ADR-0007](0007-streaming-default.md): pruning applies in both streaming and full-buffer paths. In streaming, pruned subtrees skip at tokenizer level. In full-buffer, pruned nodes drop out during DOM traversal.
- [ADR-0004](0004-streaming-bounded-memory-conversion.md): pruning reduces output volume, which helps streaming stay within memory budget.

## References

- Pruning implementation: `components/rust-converter/src/converter/pruning.rs`
- FFI ABI: `components/rust-converter/src/ffi/abi.rs`
- FFI options: `components/rust-converter/src/ffi/options.rs`
- Current migration guidance: [MIGRATION-0.9.2](../../guides/MIGRATION-0.9.2.md).
  The earlier temporary archive guide is not part of the tracked documentation.

## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 0.6.0 | 2026-04-28 | v060-prod | Initial ADR for noise-pruning-default |
