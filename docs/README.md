# Documentation Guide

This directory contains the maintained documentation for `nginx-markdown-for-agents`.

If you are new to the project, start with [README.md](../README.md). It explains what the module does, why you would use it, and how to verify a first deployment quickly.

The directory holds the guides, feature notes, architecture records, and
testing references that support that landing page.

## Choose a Starting Point

[Linux quick start](guides/PACKAGE_INSTALLATION.md#linux-quick-start) covers package selection, signature verification, setup and HTTP checks.

| If you want to... | Start here |
|-------------------|------------|
| Understand the project quickly | [../README.md](../README.md) |
| Find answers to common questions | [FAQ.md](FAQ.md) |
| Install or deploy the module | [guides/README.md](guides/README.md) |
| Configure directives and behavior | [guides/CONFIGURATION.md](guides/CONFIGURATION.md) |
| Audit the public surface for the 1.0 contract | [architecture/PUBLIC_SURFACE_INVENTORY.md](architecture/PUBLIC_SURFACE_INVENTORY.md) |
| Operate and troubleshoot a deployment | [guides/OPERATIONS.md](guides/OPERATIONS.md) |
| Understand the architecture and design rationale | [architecture/README.md](architecture/README.md) |
| Understand agent routing, risk packs, and harness checks | [harness/README.md](harness/README.md) |
| Maintain repo-owned harness rules and local adapter workflow | [harness/HARNESS_MAINTENANCE.md](harness/HARNESS_MAINTENANCE.md) |
| Understand implementation details | [features/README.md](features/README.md) |
| Check standard terminology and naming style | [glossary.md](glossary.md) |
| Review tests and validation references | [testing/README.md](testing/README.md) |
| Check current status and maintenance notes | [project/README.md](project/README.md) |
| Understand why the repo-owned harness was added and what it intentionally does not do | [project/HARNESS_HISTORY.md](project/HARNESS_HISTORY.md) |
| Follow the contributor writing policy | [WRITING_GUIDE.md](WRITING_GUIDE.md) |

## Documentation Sections

### `guides/`

Canonical user and operator documentation:

- installation and deployment
- source builds and local verification
- directive reference
- deployment examples and runbooks
- rollout, rollback, upgrade, and migration guidance

Index: [guides/README.md](guides/README.md)

### `features/`

Feature-focused technical notes for behavior that is too detailed for the top-level guides:

- decompression and charset handling
- deterministic output behavior
- security protections and sanitization
- token estimation and YAML front matter

Index: [features/README.md](features/README.md)

### `knowledge-base/`

Maintained contracts and project context used to keep configuration semantics
and repository knowledge aligned:

- configuration contract and compatibility notes
- canonical knowledge-base maintenance guidance

Index: [knowledge-base/README.md](knowledge-base/README.md)

### `architecture/`

System structure, component boundaries, and decision rationale:

- runtime architecture overview
- configuration-to-behavior mapping
- repository structure
- harness architecture and design rationale
- ADRs for major technical choices

Index: [architecture/README.md](architecture/README.md)

### `harness/`

Repo-owned harness overlays for agent execution:

- spec resolver and conflict policy
- routing manifest and verification families
- risk-pack index and high-risk overlays

Index: [harness/README.md](harness/README.md)

### `testing/`

Test strategy and verification references:

- integration and E2E coverage
- directive validation
- decompression validation
- performance baselines

Index: [testing/README.md](testing/README.md)

### `project/`

Project-level status and maintenance-oriented references.

- current project status
- version planning
- harness rationale, boundaries, and historical context

Index: [project/README.md](project/README.md)

### `releases/`

Per-version release notes and release checklists (one file per release line).

- release notes, checklists, and deployment records for the current 0.9.5 stable release
- release notes, deployment recommendation, and upgrade-and-rollback record for the 1.0.0-rc.3 prerelease, plus the [1.0.0-rc.3 qualification record](development/1.0.0-rc.3-qualification.md)
- policy matrix source: [`tools/release-matrix.json`](../tools/release-matrix.json)
  (the sole manually maintained support and artifact policy source)
- generated release-contract projection:
  [release-matrix.json](releases/release-matrix.json)
  (ABI/feature-bound schema 1 projection generated from the policy source and
  checked for freshness by the release gate)

### `development/`

Implementation plans for in-flight release lines (for example the 0.9.2
implementation plan). Consumed during development and archived when the
release ships. Contributor writing policy lives at the top level in
[WRITING_GUIDE.md](WRITING_GUIDE.md).

### `evidence/`

Machine-readable evidence artifacts referenced by feature docs (for example
corpus-diff tables). Treated as read-only reference data.

### `operations/`

Deployment-oriented reference material that is not part of the canonical
user guide (for example production-configs.md, validated by release gates).

## Reader Paths

- Operators and deployers: start with `guides/`
- Readers evaluating the design: start with `architecture/`
- Contributors changing behavior: use `guides/` plus `features/`
- Contributors validating behavior: use `testing/`
- Maintainers checking repository posture: use `project/`

## Documentation Rules

- Prefer stable behavior and operational guidance over transient progress notes.
- Keep commands copy-paste friendly.
- Link to the canonical source instead of duplicating volatile details.
- Keep archived or historical notes out of the maintained path.

For duplication policy and mirrored-doc rules, see [DOCUMENTATION_DUPLICATION_POLICY.md](DOCUMENTATION_DUPLICATION_POLICY.md).

## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0.0-rc.3 | 2026-12-19 | Hermes | Distinguished the 1.0.0-rc.3 release records from the 0.9.5 checklist and linked the RC.3 qualification record |
| 1.0.0-rc.3 | 2026-12-18 | Hermes | Refreshed the release records description for the current 0.9.5 and 1.0.0-rc.3 lines |
| 0.9.2 | 2026-08-28 | Hermes | Moved harness maintenance to docs/harness/; added WRITING_GUIDE entry; refreshed guide index |
| 0.6.2 | 2026-05-08 | Kang | Unified version narrative to 0.6.2 current release line |
| 0.5.0 | 2026-04-21 | docs-standardization | Added update tracking section |
