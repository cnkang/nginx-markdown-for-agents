# Pre-publication qualification evidence: v1.0.0-rc.3

This directory holds qualification records produced before the RC.3 tag
exists. They are not an observation record and do not start the public
observation clock.

The subject is the candidate commit
`8ae8d6d6be317e4fc3e182650714662ce301ce78` on `release/v1.0.0-rc.3`.

| File | Holds |
|------|-------|
| `performance-experiments.json` | Supplemental, non-canonical module overhead, mixed-traffic, and slow-client measurements on candidate `8ae8d6d6` for NGINX 1.30.9 glibc x86_64, with three repeats per arm |

## Observations recorded here

| Run | Date (UTC) | Ref | SHA | Result | Scope |
|-----|------------|-----|-----|--------|-------|
| `49458725974` | 2026-12-15 | `release/v1.0.0-rc.3` | `8ae8d6d6be317e4fc3e182650714662ce301ce78` | success | Full Test Suite, ASan+UBSan, LSan, and the pre-LTS maintenance branch contract. MSan is `NOT_RUN (policy-excluded)` |

Run `49458725974` is pre-publication evidence only. It is not a
post-publication observation day. The run executed a branch ref, not the
candidate tag. The `candidate_sha` input was empty, so the run did not execute
the binding assertion steps. The RC.3 observation ledger starts after
publication.

## Limits of the performance evidence

- The record is supplemental and `canonical: false`. The canonical
  eight-scenario baseline comes from the release qualification workflow.
- Measurements cover native x86_64 only. Candidate-bound arm64 supplemental
  runs are `NOT_RUN`.
- The record has no latency or throughput threshold. Do not derive a pass
  verdict from it.
- Mixed-traffic arms record no error-rate field. Pending-output cleanup is not
  measured directly. The builder base used a local AlmaLinux image instead of
  the pinned release digest.
