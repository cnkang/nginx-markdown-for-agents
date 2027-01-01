# LTS Maintenance Cost Ledger

This ledger records the measurable maintenance cost for the v1.0 LTS line. The
maintainer updates this ledger at each release and review cycle. The goal is to
keep the model grounded in observed effort, not estimates.

Keep RC.3 costs and observation dates in their original period. Record
RC.4 qualification and post-publication observation separately.

All time is in wall-clock hours for the maintainer. Agent execution and CI
runtime are separate columns.

| Period | Human (hrs) | Agent (hrs) | CI runs | CI runtime (hrs) | Failed runs | Upstream compat incidents | Dependency incidents | Release approval work (hrs) | Platform-specific work (hrs) | Manual troubleshooting (hrs) | Notes |
|--------|-------------|-------------|---------|------------------|-------------|---------------------------|----------------------|-----------------------------|------------------------------|------------------------------|-------|
| 2026-12 (Week 5 closeout) | 0 measured | ~17.5 wall clock (09:54–03:30 +08), includes background waits | 105 | ~62.1 job-hours | 19 non-success (6 failures: 2 metadata dispatch-input, 1 perf-gate branch false positive, 3 macOS Smoke runner; 13 cancelled or superseded) | 1 (USN-9796-1 Ubuntu archive move; 1.30.9/1.31.11 carried from Week 4) | 1 (BLAKE3 1.8.7 review; Option B deferred) | 0 measured | Published RC.3 lifecycle: 4 native amd64 passed, 1 native amd64 stalled, 5 arm64 blocked by registry mirror | Lifecycle runner defects (allowlist, phase labels, digest duplicates, site restore, RPM member prefix), perf gate branch false positive, metadata mode inputs | v0.9.5 and v1.0.0-rc.3 published 2026-12-15; 66+82 assets verified; RC.3 observation day 1 of 21; Week 5 results record |
| 2026-12 (Week 4 closeout) | 0 measured | ~8.9 wall clock (03:36–12:32 +08), includes background waits | 50 | ~4.9 | 2 (1 failure, 1 cancelled; both PR #385 pre-merge and superseded) | 1 (six NGINX CVEs; 1.30.9/1.31.11 released) | 2 (#385 merged; #386/#387 pins) | 0 (no tag) | 5 native arm64 targets, 5 emulated amd64 targets | Ubuntu summary mapping, Debian sampler label, Alpine target selection, nginx.org AlmaLinux repo path | Ten-target lifecycle, asset and SBOM verification, observation day 0, GA/LTS records; figures read from `gh run list` and session timestamps |
| 2026-12 (Week 3) | 0 measured | ~1.5 wall clock, 8 workstreams | 4 RC.1-bound | ~0.3 | 2 | 0 | 1 | 0 | arm64 emulation | install regex, demo config | — |
| 2026-12 (RC.1 publication) | | | 2 | | 0 | 0 | 0 | | | | 47261278708 qualification; 47297663773 publication |
| 2026-11 (v0.9.4) | | | | | | | | | | |  |

## Selected successful runs, December 2026

The Actions API supplied the workflow and job timestamps for attempt 1.
Wall time runs from creation to the final update. Job minutes sum the
elapsed time of non-skipped jobs. Parallel jobs overlap. The December 24
lifecycle run falls outside Week 5 (December 14–20). Its 3.8 job minutes
are separate from that cycle. Billing, human hours and intervention
counts remain unknown. Read historical “0 measured” as unmeasured.

| Run | Blocking targets | Passed / skipped / failed | Wall minutes | Job minutes |
|---|---:|---|---:|---:|
| v0.9.5 final metadata `49526954560` | 48 | 140 / 2 / 0 | 216.3 | 365.2 |
| v0.9.5 tag `49571067397` | 48 | 142 / 0 / 0 | 240.3 | 388.8 |
| RC.3 content `49516441555` | 56 | 177 / 2 / 0 | 230.6 | 387.4 |
| RC.3 final metadata `49528981907` | 56 | 177 / 2 / 0 | 229.8 | 398.8 |
| RC.3 tag `49574306899` | 56 | 179 / 0 / 0 | 27.4 | 193.1 |
| RC.3 lifecycle `51567595033` | 10 native tests | 2 / 0 / 0 | 2.0 | 3.8 |

The RC.3 tag reused the qualification bundle. The v0.9.5 tag repeated
the full pipeline. Neither workflow needed another attempt on its tag.

## Definitions

- **Human**: Maintainer time making decisions, reviewing evidence, running local
  gates, writing documentation, communicating approvals.
- **Agent**: Autonomous agent execution time (this session and delegates).
- **CI runs**: Number of GitHub Actions workflow runs triggered for this period.
- **CI runtime**: Sum of wall-clock time across all CI jobs in the period.
- **Failed runs**: Runs that concluded `failure` or `cancelled` without a
  superseding success on the same commit.
- **Upstream compat incidents**: nginx.org or Ubuntu archive changes that
  required a matrix update or rebuild outside a scheduled release.
- **Dependency incidents**: Dependabot PRs that required investigation or a
  notice-coverage fix before they could merge.
- **Release approval work**: Time from qualification to tag push, including
  protected environment approvals and signing.
- **Platform-specific work**: Time spent on a single architecture, libc, or
  NGINX origin that the maintainer cannot generalize (for example arm64 emulation quirks,
  musl toolchain issues).
- **Manual troubleshooting**: Time reproducing a CI failure locally that the
  automation did not catch.

## How to use

At the end of each cycle (Week N, each RC, GA, each patch), add a row with
actual numbers. The maintainer reviews the trend before committing to the next
support period. If the average human hours per cycle exceed the sustainable
budget, the maintainer adjusts the model (scope reduction, automation investment,
or support period change).

## Current observations

- The 56 blocking rows on the 1.0 line share one promotion workflow. The
  promotion tooling and the release workflow handle them in batch. The
  promotion decision and the release approval gate dominate the human cost.
- CI runtime is the largest measurable cost. The canonical environment runs on
  ubuntu-latest. Local runs on macOS arm64 are non-canonical and not a
  substitute for the gates.
- Dependency incidents so far are notice-coverage syncs, not security
  advisories. The tooling catches drift. The fix is a lockfile update and a
  notice file refresh.
- Platform-specific work concentrates on arm64 emulation in Docker for
  amd64 targets. The maintainer uses native arm64 hardware for the native column.
