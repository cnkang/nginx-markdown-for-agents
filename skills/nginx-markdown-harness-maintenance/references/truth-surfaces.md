# Truth Surfaces

Tracked files own the repository contract, not local adapters.

## Owner Layers

- Contract map: `AGENTS.md`
- Harness overlays: `docs/harness/`
- Executable checks: `tools/harness/`, `Makefile`, `.github/workflows/ci.yml`

## Evidence Records

- Perf evidence gate output: `perf/reports/evidence-<version>.json`
  (written by `make perf-evidence-check` /
  `tools/perf/evidence_gate.py --output`)
- Steering-analysis closeout reports:
  `docs/project/recent-git-harness-steering-analysis-*.md`
  (validated by `make harness-check` via `check_harness_sync.py`)
- Escalation records: user-local state carrier per `docs/harness/core.md`
  step 7, using the `harness-remediation` risk pack for closeout
  artifacts (stable finding IDs, final status, changed files,
  verification evidence).

## Optional Local Inputs

- `.kiro/active-spec.json`
- `.kiro/active-spec.txt`
- `.kiro/steering/*.md`

Missing optional inputs must degrade as `SKIP_NOT_PRESENT`.
For `WARN_NEEDS_AUTHOR_REVIEW`, record the resolution from the request and
current evidence. Ask only when missing information affects correctness
or authorized scope. Pause only dependent work.

## Maintenance Rules

1. Update repo-owned truth first.
2. Keep skill content focused on execution choreography.
3. Do not duplicate runtime semantics already documented in architecture docs.
4. Run `make harness-check` for normal harness maintenance.
5. Run `make harness-check-full` when broader docs/release wiring changes.

For behavior changes, check the affected rules, tools, Make targets and CI
consumers together. Update only the affected files. Follow
`docs/harness/core.md` for drift recovery. Include redacted evidence and
the affected surfaces if escalation is necessary.


## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 0.9.2 | 2026-10-03 | Codex | Align documentation with current implementation and release publication state |
| 0.6.2 | 2026-05-08 | Kang | Unified version narrative to 0.6.2 current release line |
| 0.5.0 | 2026-04-21 | docs-standardization | Added update tracking section |
