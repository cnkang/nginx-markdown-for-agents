# Candidate observation automation audit

**Subject:** candidate-bound observation for `v1.0.0-rc.2` at
`fe484b4a1ad3bf44f1c64828dc419a43a74efafd`
**Audited:** 2026-12-14, repository `main` at `affb666f`
**Authoritative sources:** the two workflow files, the RC.2 ledger, and the
Week 4 closeout. Run history came from the GitHub API through `gh run list`
and `gh run view`. The audit labels API numbers as such and stores none of
them in the repository.

This audit is report-only. This change set modifies no workflow file.

## 1. What actually runs

| Trigger | Workflow | Cron / ref | Jobs | Job-time ceiling |
|---|---|---|---|---|
| `schedule` | `nightly-observation.yml` | `0 4 * * *`, default branch (`:4-5`) | pre-LTS contract, full suite, 3 sanitizer rows | 20 + 120 + 3 x 60 min (`:19,:53,:131`) |
| `schedule` | `weekly-observation.yml` | `0 5 * * 1` Monday, default branch (`:4-5`) | pre-LTS contract, 14 fuzz targets, soak, perf | 20 + 14 x 180 + 120 + 60 min (`:19,:53,:105,:285`) |
| `workflow_dispatch` | both | caller-supplied `observation_ref`, falling back to `github.ref` (`weekly:26`, `nightly:60`) | same jobs | same |

Both workflows declare `permissions: {}` at the top level (`weekly:13`,
`nightly:13`) and grant `contents: read` per job (`weekly:20-21`,
`nightly:20-21,54-55,107-108,132-133`). No workflow can write the repository,
so no workflow can append its own ledger row.

The only supported manual dispatch today is:

```bash
gh workflow run weekly-observation.yml --ref v1.0.0-rc.2 \
  -f observation_ref=v1.0.0-rc.2
```

`docs/development/1.0.0-week4-results.md:132-135` holds that command.
The workflow declares the `observation_ref` input optional and never
validates it (`weekly:7-11`). When the caller omits it, each job checks out
`github.ref`, which for a `workflow_dispatch` from `main` is `main` and not
the tag.

## 2. Candidate binding has no assertion

This is the central gap.

- Checkout uses `ref: ${{ inputs.observation_ref || github.ref }}`
  (`weekly:26`, repeated at `:66,:115,:292`, `nightly:60`, repeated at
  `:153`). Nothing validates the value.
- No step compares `git rev-parse HEAD` with a pinned SHA. The only
  `git rev-parse --verify HEAD` calls print the checkout for the log
  (`weekly:47`, `nightly:47`).
- The workflow generates the soak manifest from whatever it checked out
  (`weekly:234-236`, `--candidate-sha "$(git rev-parse HEAD)"`). A checkout
  of `main` would faithfully bind the wrong commit.
- `schedule` cannot be a candidate observation at all. GitHub always executes
  scheduled workflows on the default branch, so the nightly *schedule* never
  observes the tag even when `main` points at the candidate commit. A
  `workflow_dispatch` of either workflow on the tag ref can observe it, but
  only the weekly dispatch is the documented RC.2 procedure. The RC.2
  ledger's first row is exactly the schedule case: run `49014785137` on
  2026-12-12, `event: schedule`, `head_branch: main`, commit `fe484b4a`
  (`observation-ledger.jsonl:1`), with
  `counts_as_rc2_observation_day: false`.
- `main` has since moved to `bb74a63c` (`docs/development/1.0.0-ga-readiness.md:51`),
  so a default-branch run today would not even share the candidate's commit.

Consequence: provenance lives only in the ledger row's `candidate_sha` and
`head_branch` fields, which a human types. The ledger needs its own validator
because the workflow cannot prove what it ran.

`validate_candidate_observation.py` enforces the missing assertion after the
fact. Every row must carry the pinned SHA. A `schedule` row can never cover a
day. A row whose refs are not the candidate tag gets a note and does not
count.

## 3. The daily dispatch is manual and unpinned in time

- The workflow carries the name "Weekly Observation" and a weekly cron
  (`weekly:4-5`), but the RC.2 procedure dispatches it **daily** against the
  tag. Each dispatch runs all four jobs, including the 14-target fuzz matrix
  (`weekly:58-61`) at `-max_total_time=3600` per target (`weekly:89`).
- `gh workflow run` returns immediately and prints nothing useful. The
  operator must poll for the run ID, then read `head_sha`, `head_branch`, and
  `conclusion`, then append the ledger row. The workflow emits no row, no
  summary comment, and no machine-readable observation record.
- The run's UTC date is not the cron date. GitHub's schedule queue is
  routinely hours late:

  | Workflow | Cron | Observed `createdAt` | Delay |
  |---|---|---|---|
  | nightly | 04:00 UTC | 2026-12-13T18:47:14Z | 14 h 47 m |
  | nightly | 04:00 UTC | 2026-12-12T19:13:35Z | 15 h 13 m |
  | nightly | 04:00 UTC | 2026-12-11T20:24:44Z | 16 h 24 m |
  | weekly | 05:00 UTC Mon | 2026-12-07T16:39:23Z | 11 h 39 m |

  The ledger's `date_utc` must therefore come from the run
  (`gh run view <id> --json createdAt`), never from the clock at recording
  time. `record_observation.py --date` exists for exactly that reason and its
  documentation says so.

## 4. Ledger updates are manual, and only the last row is a clock

`docs/evidence/1.0.0-rc.2/post-publication/observation-ledger.jsonl` holds
three lines:

| Line | Kind | Date | Run | Meaning |
|---|---|---|---|---|
| 1 | context | 2026-12-12 | `49014785137` | nightly schedule on `main` at the candidate SHA, `counts_as_rc2_observation_day: false` |
| 2 | observation | 2026-12-14 | `49208643082` | tag dispatch on `v1.0.0-rc.2`, `counts_as_rc2_observation_day: true` |
| 3 | window summary | none | none | `status: IN_PROGRESS`, `elapsed_days: 0`, `target_window_days: "21-30"` |

Row 2 matches the API exactly: `headSha=fe484b4a...`,
`headBranch=v1.0.0-rc.2`, `event=workflow_dispatch`,
`conclusion=success`, `completedAt=2026-12-14T04:57:21Z`. The record is
honest. The risk is that nothing forces the next row to be.

Two day counters are in play and they disagree by one:

- row 3's `elapsed_days: 0` means "publication day is day 0"
- the validator counts **distinct covered UTC dates**, so 2026-12-14 already
  counts as one covered day

Day 0 is 2026-12-14 (`docs/development/1.0.0-ga-readiness.md:29`). The target
is 21-30 days (`:29`, `docs/development/1.0.0-week4-results.md:129`) and RC.1
days do not carry over (`week4:129-130`, `ga-readiness:11-12`). The validator
implements the definition it was given: `--min-days 21` means 21 daily
observations, so 2026-12-14 through 2027-01-03. A GA decision that reads the
summary row's `elapsed_days` instead would land one day later. Pick one
definition before GA and state it in the closeout. Do not let two counters
drift.

## 5. Duplicate-run risk

- Neither workflow declares `concurrency:`. A `grep` for it returns nothing.
  Two dispatches on the same tag run concurrently, both produce artifacts,
  and both look like plausible ledger rows.
- The ledger has no uniqueness constraint of its own. `record_observation.py`
  now refuses a second row with the same tag + SHA + UTC date, and the
  validator reports a duplicated date as an error.
- A GitHub **re-run** of the same run ID differs from a second dispatch. It
  keeps the run ID and increments the attempt. The row contract stores
  `run_attempt` so a re-run becomes an attempt bump on the existing row and
  not a new row. `record_observation.py` documents this. `--force` is the
  escape hatch that preserves a genuinely duplicated dispatch for forensics,
  and the validator then flags it.

## 6. Failure notification has no mechanism

- Neither workflow has an `if: failure()` step, a notification action, an
  issue creation step, or a webhook. A `grep` for
  `concurrency|slack|notify|notification|issues:|pagerduty|webhook|if: failure`
  returns nothing. The only conditional steps are `if: always()` uploads
  (`weekly:92,:263,:271`, `nightly:118,:280`).
- The sanitizer job publishes its row outcome to the job summary
  (`nightly:279-311`) and emits a `::notice` (`:310`). Only someone already
  looking at the run can see either one.
- A failed observation run is therefore silent, and it does not move the
  clock. Only success rows cover a day, so a red run becomes a hole in the
  21-day window that nobody hears about.

Observed evidence: the weekly schedule failed on **12 consecutive runs** from
2026-08-31 to 2026-11-16 (`gh run list --workflow weekly-observation.yml
--event schedule`). Eleven of the twelve failed in
`Soak Qualification / Build module-enabled NGINX`. Four of them also failed
all 14 fuzz targets at `Install cargo-fuzz`. The streak ended only when the
next successful run landed on 2026-11-23. Neither workflow recorded or
escalated three months of red weekly observation.

## 7. Artifact retention versus the window

| Artifact | Workflow/line | Retention |
|---|---|---|
| `weekly-fuzz-<target>` (14) | `weekly:91-100` | 90 days (`:100`) |
| `weekly-soak` | `weekly:270-280` | 30 days (`:280`) |
| `nightly-coverage` | `nightly:117-126` | 30 days (`:126`) |

The window is 21-30 days. Fuzz artifacts survive it. Soak and coverage
artifacts from day 0 expire on day 30, which is the last day the policy
allows a GA decision, so a day-30 closeout can read artifacts that no longer
exist. The weekly performance job uploads nothing at all
(`weekly:282-313`, `make perf-evidence-check` only), and its evidence is the
job log, which follows the repository's log retention.

The soak artifact path carries the version and not the run
(`artifacts/release/${SOAK_VERSION}/...`, `weekly:258-259,:276-277`). The
manifest binds the checked-out HEAD (`weekly:234-236`), so a record from a
different commit can sit under the same version path. The `candidate_sha`
inside the record is the only discriminator. Verify it before citing the
artifact, as the RC.1 ledger already had to
(`docs/evidence/1.0.0-rc.1/week3/observation-ledger.jsonl:22-23`).

## 8. Actions consumption

Measured from run `49208643082`, the day-0 tag dispatch, by summing job
durations:

| Group | Job-minutes |
|---|---|
| 14 fuzz targets | 863.0 |
| soak | 32.4 |
| performance | 0.6 |
| pre-LTS contract | 0.3 |
| **total** | **896.3 (14.94 job-hours)** |

Wall clock for the run was 62 minutes because the fuzz matrix runs in
parallel. Billed runner time is the job sum.

A daily dispatch of the weekly workflow therefore costs about
**15 runner-hours per day**: 105 hours per 7 days, 314 hours over a 21-day
window, 448 hours over the maximum 30-day window. Under the weekly cron the
same workflow costs 15 hours per week. The RC.2 procedure multiplies weekly
observation cost by seven. That is the price of daily coverage and it should
be a deliberate decision, not a side effect.

The nightly workflow is cheap in practice. Run `49149014659` summed to
14.1 job-minutes because the full suite hit a warm build cache. Its ceilings
(20 + 120 + 3 x 60 minutes) are worst-case, not typical.

## 9. Candidate transition and stop conditions

- **Start:** publication of the candidate tag. Day 0 is the publication date
  (`ga-readiness:9-12`). For RC.2 that is 2026-12-14, run `49208643082`
  (`week4:126-127`).
- **Count:** one covered day per distinct UTC date with a candidate-bound
  success. Failures, cancellations, summary rows, and default-branch schedules
  never count.
- **Stop (success):** stop dispatching once 21 covered days exist and the
  team starts preparing the GA record. Do not keep dispatching to 30 days by
  default. It adds no evidence and costs about 15 job-hours per extra day.
- **Stop (policy ceiling):** 30 days is the upper bound. If the window has not
  reached 21 covered days by then, GA is not ready. Record the holes
  (`--json` `gap_dates`) and decide explicitly whether to extend or reset.
- **Reset:** any new candidate commit resets the window. A new RC, a GA cut
  from `main`, or any change to the release tree is a new candidate with a new
  ledger and a new `--expected-sha`.
  `docs/development/1.0.0-ga-readiness.md:60-63` already requires
  re-qualification at the GA SHA even though `main`'s only reachable runtime
  delta is a decoder fix.
- **Never:** patch the RC.2 tag, reuse an RC.1 day, or count a default-branch
  schedule. The ledger itself forbids all three
  (`observation-ledger.jsonl:1,:3`), and `week4:129-138` states the same.

## 10. How the new tools close the gap

Both tools use only the standard library and share one contract module
(`tools/release/observation/observation_contract.py`).

```bash
# Is the window complete? Exit 0 = yes, 1 = no. Integrity errors also exit 1.
tools/release/observation/run_validate_candidate_observation.sh \
  --candidate-tag v1.0.0-rc.2 \
  --expected-sha fe484b4a1ad3bf44f1c64828dc419a43a74efafd \
  --check-elapsed

# Record the day after the dispatch succeeds. The SHA must equal the pin.
tools/release/observation/run_record_observation.sh \
  --tag v1.0.0-rc.2 \
  --sha fe484b4a1ad3bf44f1c64828dc419a43a74efafd \
  --expected-sha fe484b4a1ad3bf44f1c64828dc419a43a74efafd \
  --run-id <run id> --attempt 1 \
  --date <run createdAt UTC date> \
  --workflow weekly-observation.yml \
  --scope "14 fuzz targets" --scope "30-minute soak" \
  --scope "weekly performance regression" \
  --scope "pre-LTS maintenance contract"
```

The validator rejects a row whose `candidate_sha`/`head_sha` is not the
pinned SHA, a duplicate UTC date, a missing required field, an unparsable
line, an unknown status, a `counts_as_*` flag that claims a day the row cannot
cover, and a `schedule` row that claims the candidate tag ref.

The recorder refuses a SHA that is not the pin (never overridable), a
`schedule` event (it cannot be tag-bound), a duplicate tag + SHA + date
(`--force` covers only this case), and an append to an already-corrupt
ledger.

## 11. Recommended workflow changes (not applied)

This section lists the changes for the maintainer. This change set does not
touch `.github/workflows`:

1. Add a candidate guard as the first step of every job after checkout.
   Compare `git rev-parse HEAD` with the pinned SHA and fail closed when the
   dispatch ref is not the tag.
2. Add
   `concurrency: {group: observation-${{ github.ref }}, cancel-in-progress: false}`
   so duplicate dispatches serialise instead of racing.
3. Make `observation_ref` required for `workflow_dispatch`, or default it to a
   repository variable that names the current candidate tag.
4. Add an `if: failure()` notification for the weekly and nightly workflows so
   a red observation becomes visible the day it happens.
5. Raise soak and coverage artifact retention above the 30-day policy ceiling.
6. Emit the observation row as a workflow artifact or job summary so a machine
   can update the ledger instead of a human reading the run page.

The applyable patch at `tools/release/observation/proposed-workflows.patch`
covers items 1-5 and applies cleanly with `git apply -p1`. Item 6 needs a
decision on the record format first.
