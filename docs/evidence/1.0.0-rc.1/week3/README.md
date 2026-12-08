# Week 3 evidence: v1.0.0-rc.1

These records support
[1.0.0-week3-results.md](../../../development/1.0.0-week3-results.md) and
[1.0.0-ga-readiness.md](../../../development/1.0.0-ga-readiness.md).

The subject is tag `v1.0.0-rc.1` at commit
`3c1238516cb18f5f94544e9b56c6c85f3f6f5d5f`, published 2026-12-04.

| File | Holds |
|------|-------|
| `asset-verification.json` | Per-asset size and SHA-256 for all 66 release assets, the signature result, the pinned fingerprints, the manifest cross-check, and the negative-check results |
| `logs/rollback-inode-proof.log` | Corrective rollback run: a reload keeps the previous module inode mapped, and a restart switches to the new one |
| `logs/*.log` | Each `evidence_path` is relative to this directory. batchB has one file per step, batchA cites one full transcript per target (three files), the four batchC rollback rows share `logs/rollback-inode-proof.log`, and the 24 batchA Ubuntu 24.04 arm64 rows carry no retained transcript (`evidence_status`) |
| `lifecycle-ledger.jsonl` | Ten targets across four execution batches: install, upgrade, reload, restart, rollback, and wrong-ABI checks. The `batch` field names the run that produced each row |
| `observation-ledger.jsonl` | RC.1-bound observation rows, each with its run ID and source SHA. Later rows supersede earlier NOT_RUN rows where a run exists |
| `soak-qualification-record.json` | Candidate-bound soak record from run `47789054526` |
| `short-soak-scenario-manifest.json` | The soak scenario manifest for that run |
| `quality-assertions.txt` | Output-level link and heading assertions, including the table behaviour per Markdown flavor |
| `perf-comparison.json` | The canonical CI measurement and the local comparator deltas |
| `quality-report.json` | Markdown fixture results |

## What is not stored here

- Release packages and module tarballs. They come from the GitHub Release, and
  their digests are in the signed `SHA256SUMS`.
- Raw command logs that no ledger row cites. batchB stores one step log per
  row, batchA cites one full transcript per target, and the batchC rollback
  rows share one proof file, so a reviewer can read the output behind each
  result. The exception is the batchA Ubuntu 24.04 arm64 run, whose transcript
  was not retained. Those rows carry `evidence_status: not_retained` instead of
  pointing at another run.
- Workflow artifacts. Each observation row carries its run ID, so you can
  download the artifact from that run.

## How to reproduce

The signature check needs the release signing key in your keyring. Fetch the
key from the repository's published guide
([GPG key management](../../../guides/GPG_KEY_MANAGEMENT.md)), or import the
published key asset, then confirm the fingerprints before you trust it.

```bash
gh release download v1.0.0-rc.1 -R cnkang/nginx-markdown-for-agents -D release-assets
cd release-assets
shasum -a 256 -c SHA256SUMS
gpg --import nginx-markdown-for-agents-release.asc
gpg --verify SHA256SUMS.asc SHA256SUMS
```

The signature must report the signing subkey
`15C792438EAA762B421E60D21E8D41E7D19A8A75`, issued by the primary key
`7A3743687FEEE0313128355038724643EA12C02A`.

The observation rows come from runs `47745310945`, `47745322990`,
`47745334979`, and `47745346787`, and from the candidate-bound
`rc-release-evidence` artifact in run `47297663773`.
