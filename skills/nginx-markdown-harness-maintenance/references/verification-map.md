# Verification Map

Source of truth:
`docs/harness/routing-manifest.json -> verification_families`.

Use this map as a fast lookup, then trust the manifest for final values.
If this file and the manifest disagree, the manifest wins.

## Common families

- `harness-sync` (`cheap-blocker`)
  - `make harness-check`
- `docs-tooling` (`cheap-blocker`)
  - `make docs-check`
- `rust-streaming` (`focused-semantic`)
  - `make test-rust-streaming`
- `nginx-streaming` (`focused-semantic`)
  - `make test-nginx-unit-streaming`
- `ffi-boundary` (`focused-semantic`)
  - `make build`
  - `make test-rust`
- `observability-metrics` (`focused-semantic`)
  - `make docs-check`
  - `make release-gates-check`
- `runtime-e2e` (`umbrella`)
  - `make verify-chunked-native-e2e-smoke`
  - `make verify-streaming-failure-cache-e2e`
- `release-quality` (`umbrella`)
  - `make harness-check-full`

## Recommended Order

1. `cheap-blocker`
2. `focused-semantic`
3. `umbrella` (only when required by touched surfaces)

For routing changes, run the router tests against the current manifest:

```sh
python3 -m pytest skills/nginx-markdown-harness-maintenance/scripts/test_harness_route.py
```

Run `make harness-check` before a broad retry. Repeat checks only for
new edits, failures or unresolved risks.

## Sync Note

After changing this file, run `make harness-check` to validate harness contract
alignment.

## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 0.9.2 | 2026-10-03 | Codex | Align documentation with current implementation and release publication state |
| 0.6.2 | 2026-05-08 | Kang | Unified version narrative to 0.6.2 current release line |
| 0.5.0 | 2026-04-21 | docs-standardization | Added update tracking section |
