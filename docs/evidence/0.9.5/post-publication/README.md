# Post-publication verification: v0.9.5

The project published the v0.9.5 stable release on 2026-12-15 at 19:05:07 UTC.
The verification ran against the published GitHub Release assets, not against
workflow artifacts. The machine-readable record is `asset-verification.json`.

| Item | Result |
|------|--------|
| Release | `v0.9.5`, draft false, prerelease false |
| Tag object | `46d004dd5cad1841c615208bdb8e1f917d657204` |
| Peeled commit | `b703031a275cd39aab2596591c145804fdc251f6` |
| Published assets | 66 |
| `SHA256SUMS` entries | 64, all matching both the local files and the GitHub API asset digests |
| Assets outside `SHA256SUMS` | `SHA256SUMS`, `SHA256SUMS.asc` |
| Detached signature | `SHA256SUMS.asc` verifies from the pinned subkey `15C792438EAA762B421E60D21E8D41E7D19A8A75` under primary key `7A3743687FEEE0313128355038724643EA12C02A` |
| Source archive | `nginx-markdown-for-agents-source-v0.9.5.tar.gz` matches its manifest and checksum digest |
| Embedded DEB signature | `_gpgorigin` verifies from the same subkey on a sampled Ubuntu/native DEB |
| Embedded RPM signature | `rpm --checksig` reports the Header OpenPGP V4 RSA/SHA512 signature as OK on a sampled RPM |
| `release-manifest.json` | version `0.9.5`, tag `v0.9.5`, commit `b703031a`, 60 package entries |
| `releases/latest` endpoint | resolves to `v0.9.5`, so the installer default selects the stable release rather than the RC.3 prerelease |

The published assets include 7 NGINX versions (1.24.0, 1.26.3, 1.28.3, 1.30.7,
1.30.9, 1.31.9, 1.31.11) across glibc and musl, amd64 and arm64, plus the four
Ubuntu-native DEB targets for revisions `1.24.0-2ubuntu7.23` and
`1.28.3-2ubuntu1.16`.

Run `49450325467` at `c21c5cb1` supplied individual installation and loading
results. Its Release Gate failed because the dispatch selected candidate
mode for finalized metadata. Final-metadata run `49526954560` passed at
`b703031a`. Tag run `49571067397` at the same commit repeated the full
pipeline, including fuzz and soak, before publication. See the
[run history](../../../development/1.0.0-week5-results.md).
