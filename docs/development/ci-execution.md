# CI execution and evidence reuse

These changes target future development on `main`. They do not change the
`v0.9.3` tag or its release run.

## One short-soak measurement per release candidate

The release package workflow measures the candidate in the independent
short-soak step, then uploads its manifest and qualification record. The final
release gates reuse that record instead of running another 30-minute soak.

The `verify` mode checks the existing record against the manifest and an
explicit candidate -- `--candidate-sha <sha>` or `--git-head` -- and refuses to
run without one. It checks duration, concurrency, scenario results, worker RSS,
and peak memory. Missing evidence, skipped runs, stale candidates, and failed
thresholds block the gate. Verification does not launch NGINX or write a record.
The earlier measurement and the final evidence therefore use the same record.

An artifact path is version-bound, not SHA-bound. `artifacts/release/1.0.0-rc.1/`
is the same directory for every build of that version, so it can hold a record
written by a different commit: the RC.1 `weekly-soak` artifact did hold
`candidate_sha 5e18b3e5`. Never accept soak evidence by path. The consumer
states the candidate it expects, and the validator rejects a manifest or record
whose `candidate_sha` differs.

For a record from the current checkout, run:

```sh
python3 tools/release/gates/validate_soak_qualification.py \
  --mode verify \
  --candidate-sha "$(git rev-parse HEAD)" \
  --manifest /path/to/short-soak-scenario-manifest.json \
  --record-input /path/to/soak-qualification-record.json
```

Use `--mode real` to create new measurements. Fixture mode remains a test-only
entry point that permits explicit skip records. Real measurements print the
load duration and concurrency, progress after each load chunk, and the start
of RSS drain sampling. Each progress message flushes immediately.

Removing the second soak saves about 31 minutes per release gate. This estimate
uses the first successful soak in [release run 41395399789][release-run], which
took 31 minutes and 12 seconds. Actual times vary.

## Observation rows that do not execute

A GitHub Actions job conclusion has no "not run" value. A policy-excluded
matrix row therefore ends `success` with every execution step skipped, which
reads like a pass in the run list. The observation workflows publish the row
status explicitly instead of relying on the conclusion.

- `sanitizer` rows: the job name carries the row outcome
  (`Sanitizer msan — NOT_RUN (policy-excluded)`), the resolver writes
  `run_status=not_run`, and the `Publish sanitizer row outcome` step writes a
  `NOT_RUN (policy-excluded)` row to the job summary together with its
  `skip_reason` and `policy_reference`.
  `release/scope/sanitizer-support-matrix.json` declares the same value in
  `execution_status`. The resolver fails closed when the job label and the
  scope matrix disagree. A NOT_RUN row is not evidence that a sanitizer ran,
  and it remains non-blocking by policy.
- `ClusterFuzzLite Corpus Prune`: the workflow skips `run_fuzzers` when
  `vars.CFLITE_STORAGE_REPO` is unset. The `Publish corpus prune outcome`
  step derives the reported status from that step's actual outcome, so the
  job summary reads `NOT_RUN (disabled: no corpus repository configured)`
  instead of implying a prune. The workflow configures no external corpus
  storage.

## Coverage and fuzz smoke are not implicitly gated

The nightly observation job names its steps for what they do. `make
coverage-gate` runs the same `coverage-c`/`coverage-rust` measurements the
job used to call directly and then enforces the AGENTS.md Rule 25 floor
(80% aggregate, 90% critical) through `tools/ci/coverage_gate.py`. A green
step now means the gate checked the floor, not that `lcov --summary` printed a
number. The workflow labels the fuzz step a 14-target, 5-second-per-target harness
smoke: it proves the targets build and start, not that a campaign searched
for crashes.

## Independent checks and obsolete PR revisions

- Runtime Regressions builds its own NGINX runtime and can overlap Rust Quality.
  Both required checks retain their names and results. In [CI run
  41401844181][ci-run], runtime checks took 2 minutes and 29 seconds after Rust
  Quality finished. Available runners determine the actual time saved.
- SonarCloud restores the Rust cache before native analysis and C coverage,
  because both paths also compile the Rust converter. Cache hits determine
  the benefit. Both coverage runs remain required.
- ClusterFuzzLite PR and Homebrew PR checks cancel superseded runs of the same
  PR. Different PRs keep separate groups. Homebrew push runs use unique run
  IDs, so each main-branch revision retains its validation.

## Audit decisions

The audit covered all workflow files. CodeQL already separates language jobs
and restores Rust caches before its C build. Nightly performance gates already
reuse their measured raw report.

The release Docker job still waits for fuzz qualification. The workflow tests
encode this resource policy, and final release gates consume producer evidence.
Changing that dependency needs a separate policy decision. CI and SonarCloud
also retain separate coverage collection because their triggers, credentials,
and evidence consumers differ. The small repeated Doctor fixture checks do not
justify a broader change.

[release-run]: https://github.com/cnkang/nginx-markdown-for-agents/actions/runs/41395399789/job/125199748043
[ci-run]: https://github.com/cnkang/nginx-markdown-for-agents/actions/runs/41401844181
