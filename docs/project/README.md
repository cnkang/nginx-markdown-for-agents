# Project Documentation

> The project published v0.9.5 on 2026-12-15 as the latest stable release.
> Use release-tag downloads.
> The project published 1.0.0-rc.3 as a prerelease on 2026-12-15.
> The 1.0.0-rc.4 artifacts will become available after publication.
> v0.9.4 was the previous stable release (2026-11-22). v0.9.2 remains the
> final planned breaking release before v1.0.

> The v0.9.5 release notes and compatibility guide describe the current
> stable release and its supported package targets.

This directory contains project-level status and maintenance-oriented documentation.

## Contents

- [PROJECT_STATUS.md](PROJECT_STATUS.md) - current implementation and validation status (aligned to code and recent verification)
- [HARNESS_HISTORY.md](HARNESS_HISTORY.md) - why the repo-owned harness exists, which failures it is meant to prevent, and what remains intentionally out of scope
- [VERSION_PLANNING.md](VERSION_PLANNING.md) - the v0.9.4 release, previous releases, and the v1.0 frozen compatibility contract
- Historical planning and release-gate records live under
  [`history/`](history/). They remain available for audit context, not as
  active compatibility or release instructions.
- Recent Git/steering analysis reports (consumed by `harness-check`):
  - [recent-git-harness-steering-analysis-2026-04-24.md](recent-git-harness-steering-analysis-2026-04-24.md)
  - [recent-git-harness-steering-analysis-2026-05-03.md](recent-git-harness-steering-analysis-2026-05-03.md)

### Subdirectories

- `release-gates/` — reusable release-gate governance templates.
- `history/` — historical 0.5.x–0.7.0 planning, test, and release-gate
  records. Current release validation uses the feature-oriented targets in the
  repository Makefile.
- `../archive/project-history/` — local historical notes only (gitignored,
  per `docs/DOCUMENTATION_DUPLICATION_POLICY.md`: not source-of-truth and not
  referenced as current guidance). Contains release-past working drafts such as
  `0.5.5-*`, `0.6.3-*`, `0.7.0-*`, `0.9.0-migration-tracking`,
  `v070-deprecated-directives-verification`, `documentation-audit-2026-04-25`,
  release-notes templates, and `release-notes-0-6-*`. These are intentionally
  **not tracked** — treat the `docs/project/` top-level set as the maintained
  surface.
- `../archive/release-0.4.0/` — legacy 0.4.0 release records (gitignored local
  copy): `GO_NO_GO_0.4.0.md`, `RELEASE_CHECKLIST_0.4.0.md`.

`PROJECT_STATUS.md` and the dedicated pages summarize the harness-related
repository posture. The details live in `docs/project/HARNESS_HISTORY.md`, `docs/harness/`,
`docs/architecture/HARNESS_ARCHITECTURE.md`, and
`docs/harness/HARNESS_MAINTENANCE.md`.

Use this section for repository-wide status and maintenance posture. Keep other project-level notes aligned with the current tracked codebase.

## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 0.9.2 | 2026-10-08 | Hermes | Unified the release date to 2026-10-08 |
| 0.9.2 | 2026-10-03 | Codex | Align documentation with current implementation and release publication state |
| 0.6.2 | 2026-05-08 | Kang | Unified version narrative to 0.6.2 current release line |
| 0.5.0 | 2026-04-21 | docs-standardization | Added update tracking section |
