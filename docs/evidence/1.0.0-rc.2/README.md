# 1.0.0-rc.2 evidence

The directory has two parts with different authority.

| Path | Subject | Authority |
|------|---------|-----------|
| `pre-publication/` | SBOM gate and inventory rehearsals prepared before publication | Supplemental. Some records are bound to the RC.1 rehearsal tree or an earlier candidate. They are not the RC.2 publication record. |
| `post-publication/` | Published `v1.0.0-rc.2` assets and candidate-bound qualification | Authoritative for the published candidate, together with the workflow run and artifact IDs named inside each record. |

## Post-publication records

| File | Holds |
|------|-------|
| `asset-verification.json` | Release identity, 66-asset inventory, 64 recomputed checksums, detached signature, embedded DEB/RPM signatures, manifest validation, source-bundle identity, package ordering, same-SHA qualification reuse, SBOM bindings, and discrepancies |
| `compatibility-matrix.json` | 48 candidate-bound compatibility rows with six checks each |
| `lifecycle-ledger.jsonl` | Ten operator lifecycle targets with baseline, candidate, and rollback identities, assertion counts, native or emulated execution, and evidence paths |
| `lifecycle/` | Per-target assertion records and the target-definition notes |
| `observation-ledger.jsonl` | Exact-SHA observation runs and the RC.2 observation clock |
| `performance.json` | Canonical release-run module baseline plus the non-canonical local module-on/off supplement |

The candidate is tag `v1.0.0-rc.2` (annotated tag object `63840e30`),
peeled commit `fe484b4a1ad3bf44f1c64828dc419a43a74efafd`.

The authoritative SBOM index is the `sbom-index` workflow artifact from run
`49131807905`, attempt 1. Do not cite the copies under `pre-publication/sboms/`
as the published closure. They are rehearsals.
