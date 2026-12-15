# Post-publication verification: v1.0.0-rc.3

The project published the RC.3 prerelease on 2026-12-15 at 15:46:48 UTC. The
verification below ran against the published GitHub Release, not against CI
artifacts.

| Item | Result |
|------|--------|
| Release | `v1.0.0-rc.3`, draft false, prerelease true |
| Tag object | `a6653572fa512bf5e47e1786951f472a0f802d8e` |
| Peeled commit | `7de44d63b997114edfbe7b4213c35d9fa526df2a` |
| Assets | 82 |
| `SHA256SUMS` entries | 80 |
| Checksum verification | 80 of 80 entries match the GitHub API asset digests; 0 mismatches; 0 missing assets; no asset sits outside `SHA256SUMS` except `SHA256SUMS` and `SHA256SUMS.asc` |
| `SHA256SUMS.asc` signature | Good signature from `15C792438EAA762B421E60D21E8D41E7D19A8A75`, primary key `7A3743687FEEE0313128355038724643EA12C02A` |
| `release-manifest.json` | `version` 1.0.0-rc.3; `git.commit` `7de44d63…`; `ref` `refs/tags/v1.0.0-rc.3`; workflow run `49574306899`; 76 packages |
| Source archive | Digest `4e296693e4a406ab3eac629ad9ead635a36a9e62e3aee68bf1aac15a6d7daaa9` matches the manifest and the signed checksums |
| Installer | Digest `02f7d79f6f55e89440fad219ea5a4b355913265936e8a9c39fa16a622eb705a0` matches the manifest and the signed checksums |
| Embedded DEB signature (sample) | Ubuntu 24.04 `1.24.0-2ubuntu7.23` amd64 package: `_gpgorigin` valid from the pinned subkey |
| Embedded RPM signature (sample) | `nginx1.24.0` aarch64 package: `rpmkeys --checksig` reports `digests signatures OK` in an isolated rpmdb with the release key |
| Latest release endpoint | `v0.9.4` at RC.3 publication; the prerelease does not replace the stable installer default |
| Qualification binding | Candidate run `49516441555` at `8ae8d6d6`; final-metadata run `49528981907` at `7de44d63`; publication run `49574306899` at `7de44d63`. The tag run reused the qualification bundle: `Fuzz Qualification` completed in 25 seconds and `Release Gate` in 6 minutes |

Records: `asset-verification.json`.

## Observation day 1

Run `49581507324` ran on 2026-12-15 as a `workflow_dispatch` on the
`v1.0.0-rc.3` tag with `candidate_sha=7de44d63…`. The tag assertion executed.
The full test suite, ASan+UBSan, LSan, and the pre-LTS maintenance branch
contract passed. MSan is `NOT_RUN (policy-excluded)`. The ledger at
`observation-ledger.jsonl` records 2026-12-15 as day 1 of 21, with 0 gaps and 0
errors. The RC.2 ledger and days do not carry over.
