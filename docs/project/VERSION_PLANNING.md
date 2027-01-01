# Version Planning: v1.0 Freeze and LTS Maintenance

## Purpose

This document is the active version-planning contract for the final pre-v1.0
release and the compatibility policy that follows it. Older 0.4.x through
0.6.x plans describe completed historical work. They no longer define current
compatibility or release scope.

## Current Release State

- The maintainer cancelled the planned v0.9.6 release. Routine 0.9.x
  release work has stopped. Use v0.9.5 as the stable upgrade and rollback
  baseline. The latest published prerelease is v1.0.0-rc.3.
- 1.0.0-rc.4 is a release candidate. Publication pending. The
  [qualification plan](../development/1.0.0-rc.4-qualification.md) requires
  independent package checks and a new observation window.

- v0.9.5 is the current published compatibility maintenance release
  (2026-12-15). Download its assets and checksums from the v0.9.5 tag.
- v0.9.4 was the previous published compatibility maintenance release
  (2026-11-22). It keeps the v0.9.2 contracts.
- v0.9.3 was the previous published release (2026-11-02). It is a
  compatibility maintenance release, so it keeps the v0.9.2 contracts.
- v0.9.2 was the previous published release (2026-10-08). It consolidates the
  v0.9.1 baseline and resets compatibility.
- v0.9.1 was the published stable release before v0.9.2 (2026-07-29).
- The project published `1.0.0-rc.3` as a prerelease on 2026-12-15, frozen at
  `7de44d63`. It provides artifacts for NGINX 1.30.9 and 1.31.11 and the
  refreshed Ubuntu-native revisions. GA is not authorized. The maintainer
  decisions needed before GA are in
  [1.0.0-lts-decision-package.md](1.0.0-lts-decision-package.md).
- The project published `1.0.0-rc.2` as a prerelease on 2026-12-14, frozen at
  `fe484b4a`.
- The intended v1.0 contract freeze begins following the v0.9.2 release.
- v0.9.3 is a controlled compatibility maintenance exception. It is not a
  second breaking release. It does not reopen the v0.9.2 contract. Its scope is
  the NGINX compatibility surface, Ubuntu LTS support, release engineering, and
  the documentation that follows from those changes.
- The v0.9.4 release continues that compatibility-only scope. The 20 active
  directives, defaults, HTTP representation, metrics, diagnostics, reason
  codes, and FFI ABI version 3 stay unchanged.

At the time v0.9.0 shipped, the plan intended it to be the last breaking release
before v1.0. The project deliberately extended that freeze through v0.9.1
because v1.0 had not shipped and adoption remained limited. The final toolchain,
dependency, configuration, and ABI audit gave another reason for the extension.
It found cleanup worth completing before the long-lived compatibility contract
begins.

## v0.9.2 Release Objective

The release delivers harness consolidation, documentation corrections, and
release-gate hardening on top of the v0.9.1 baseline. It also completes the
final pre-v1 public-surface reset. The release removes retired directives and
unused profile/conflict FFI snapshots. It advances the bundled internal ABI to
version 3. These are intentional pre-v1 compatibility changes, not a claim of
ABI or configuration stability across 0.9.1 and 0.9.2.

### Scope

- OTel ADR-0006 factual correction (the historical proposal selected OTLP
  HTTP/JSON, not protobuf). OTel tracing is not built into the 0.9.2 product.
  No request-pool or worker-owned exporter state is part of the release.
- 0.9.2 removes dynconf: configuration is static, and operators
  restore the backed-up, versioned configuration tree atomically
  (not a single static configuration file).
- Release-gates-check-092 target with public-surface drift, version
  consistency, and reason-code registry completeness gates.
- Retired generic 0.5.0 and 0.9.0/0.9.1 release-chain validators. Focused
  0.7.0/0.8.0 checks remain only as compatibility regressions.
- VERSION_PLANNING / PROJECT_STATUS 0.9.2 sections.
- README consistency verification (English ↔ Chinese).
- One shared lowercase reason-code registry serves Rust, C, logs, metrics, and
  diagnostics. The project removed the former C-only uppercase mirror.

### Release Evidence

Publish v0.9.2 only after the merge lands, the exact branch head passes the
release-gates-check-092 evidence chain, and maintainers review the release
artifacts. Passing local gates alone does not declare
a published stable release.

## Historical v0.9.1 baseline

The [0.9.1 release notes](../releases/0.9.1-release-notes.md), the
[migration guide](../guides/MIGRATION-0.9.1.md), and the changelog document
the completed baseline and compatibility reset. These are historical evidence
for the current plan, not an active release objective.

## v1.0 Contract Freeze

After v0.9.2 publication, v1.0 preparation becomes a stabilization phase
rather than another baseline reset.

### Freeze Rules

- Existing supported directives keep their meaning, defaults, inheritance,
  and failure behavior.
- Existing structures and exported functions at the bundled internal Rust/C
  boundary retain their documented layout and ownership rules. This is an
  internal bundled boundary, not a public external ABI. Additions must stay
  append-only or take a versioned form within that contract.
- Diagnostics, metrics, and reason labels follow their declared stability
  level, stable names are not repurposed.
- Supported NGINX/OS/libc/architecture targets do not shrink silently.
- Toolchain or dependency changes must preserve the published compatibility
  floor unless a later release explicitly announces and documents a change.
- Security and correctness fixes take priority over strict behavioral
  compatibility when no safe compatible fix exists. The change must state the impact
  plainly.

### Allowed v1.0 Preparation Work

- correctness, security, and backpressure hardening,
- test, coverage, release-evidence, and diagnostics improvements,
- documentation and migration clarity,
- performance improvements that preserve observable output and contracts, and
- additive capabilities that do not weaken existing guarantees.

New experimental surfaces must be clearly labeled and must not appear
as part of the frozen stable contract.

### Required v1.0 Work: Cross-Release Compatibility Gate

The current public-surface detector proves that the implementation and its
inventory agree with each other. It cannot prove that the project still
satisfies the contract a previous stable release published. One change can edit
both the source and its inventory. They can still look consistent while a
contract breaks.

The repository now carries that gate. `make compatibility-contract-check`
compares a candidate against frozen manifests of the published release tags.
The manifests live in `tools/compatibility/contracts/`, and the extractor that
produces them lives in `tools/compatibility/`. The gate covers:

- directives,
- metrics, both the declared registry and the emitted wire set,
- reason-code discriminants and their stable metadata,
- diagnostics compatibility rules,
- the behavioral HTTP contract, bound to the tests that execute it,
- the package identity, install layout, and support tiers, and
- the FFI ABI and versioning policy.

Three properties make the comparison trustworthy.

- A manifest records the tag, the tag object, the commit, and a digest per
  surface. The gate re-extracts each anchor from its tag, so a manifest cannot
  drift from the release it describes.
- A missing tag, a missing manifest, a digest mismatch, or an unparseable
  source fails closed. None of those conditions can produce a pass.
- The negative fixtures under `tools/compatibility/tests/` edit one contract
  input at a time in an isolated worktree. One fixture edits the
  implementation and the current inventory together and still fails the gate.
  The earlier detector cannot catch that case.

Additive extensions stay permitted under a per-surface policy. A breaking
change needs an explicit maintainer decision. The approval file that records it
can waive a review finding but never a breaking finding.

The historical audit of v0.9.2 against v0.9.4 found most frozen contract
surfaces identical. It recorded documented REVIEW_REQUIRED deltas for the
directive source and the HTTP tests, a reduction of the support matrix, and one
non-behavioral test edit. `INDEX.json` records those deltas with their
rationale, so the audit reports what changed instead of claiming a zero diff.

## v1.0 LTS Operating Model (Proposed)

This section proposes the practical solo-maintainer operating model for the
v1.0 LTS line. It does not take effect until the maintainer approves its
public commitments. The current policy in `SECURITY.md` and this document
governs the 0.9.x line until GA. The decision list and consistency review are
in [1.0.0-lts-decision-package.md](1.0.0-lts-decision-package.md).

### Support period and maintenance line

The model separates three commitments that earlier text ran together. The
0.9.2 release notes already promise that all 1.x releases maintain backward
compatibility for a minimum of 24 months. That promise stands, and this model
does not shorten it.

- **Backward compatibility:** at least 24 months from the GA date of v1.0.0.
  A 1.x release does not remove or reinterpret a documented directive,
  default, metric, reason code, diagnostic field, or FFI contract inside that
  window.
- **Active maintenance:** 12 months from the GA date of v1.0.0 as the initial
  commitment. The maintainer reviews the maintenance cost after six months and
  extends active maintenance toward 24 months where it stays sustainable.
- **Security support:** best-effort response consistent with `SECURITY.md`,
  without a commercial SLA. A security fix can ship after the active
  maintenance period ends when a supported NGINX or Ubuntu target needs it,
  and the release notes say so.
- One active 1.0.x maintenance line. No simultaneous maintenance of multiple
  active release branches.
- Security and critical correctness fixes receive priority.
- Compatible NGINX and Ubuntu updates remain supported according to the
  existing compatibility support policy.
- The initial LTS stabilization period carries no routine feature development.
  A compatible opt-in feature needs a separate maintainer decision under the
  Post-v1.0 rules.
- There is no generic breaking-change waiver. The compatibility contract gate
  still fails on a breaking delta.

### Release eligibility

| Release type | Criteria | Cadence |
|---|---|---|
| Patch (1.0.x) | Security fix, crash or memory-safety defect, HTTP contract regression, streaming corruption, resource leak, supported-platform install failure, broken published package, or material performance regression against the GA baseline. | As needed. Target <= 30 days from triage for security. |
| Minor (1.y.0) | Not planned. If a compatible opt-in feature is necessary, it follows the semantic versioning rules in the Post-v1.0 section and requires a separate maintainer decision. | Not applicable unless approved. |

### Security release procedure

1. Receive report via GitHub Security Advisories or the private channel in
   `SECURITY.md`.
2. Acknowledge within 14 calendar days. Complete initial triage within 45
   calendar days when sufficient detail is available.
3. If critical: prepare a minimal fix on the 1.0.x branch, run the full
   qualification (build, test, release gates, cross-release compatibility,
   install verification, performance regression check), and publish a patch
   release with CVE reference in the release notes.
4. If lower severity: fix in the next planned patch or evaluate a minor
   release if the fix requires an additive API.
5. Coordinate disclosure and release timing with the reporter.

### Upstream NGINX update procedure

1. The weekly discovery workflow (`update-matrix.yml`) adds new nginx.org
   stable/mainline versions as `best-effort`, `pending`.
2. Maintainer runs the release workflow on a branch to build, load, and
   request-check the new target.
3. The maintainer promotes the evidence:

   ```bash
   python3 tools/release/matrix/promote_matrix.py \
     --evidence <record> --demote-superseded
   ```

   Add `--keep-previous <nginx-version>` only for a documented retention
   exception, as the 0.9.3 plan does for 1.30.4.
4. The maintainer regenerates the matrix and `make release-matrix-check` passes.
5. The new row becomes `supported` and release-blocking.

This is the existing procedure. The LTS model does not change it.

### Ubuntu package ABI update procedure

When Ubuntu publishes a new NGINX revision in the same ABI, update the matrix
revision and the evidence before the next release. When Ubuntu publishes a
revision with a new ABI, rebuild the module, publish a new package, and write
an operations note before the next release. This is the existing procedure.

### Dependency update policy

- The maintainer defers routine dependency updates during the LTS freeze window unless
  they address a security advisory or a demonstrated compatibility regression.
- Security-critical updates: prepare a minimal fix and run the full qualification.
  Require a candidate when the change touches a shipped dependency on a
  reachable path, changes package or installer behaviour, or alters a public
  contract surface. Ship directly as a patch only when none of those conditions
  apply, the qualification is exact-SHA, and no public contract moves. Record
  that decision in the patch release notes. Do not reuse an earlier
  prerelease's decision framework by name.
- The `dependabot-sync.yml` workflow and `sync_dependency_surfaces.py` tooling
  remain the single source of truth for surface drift and notices coverage.

### Supported, best-effort, and experimental tiers

The three tiers defined in the Compatibility Support Policy remain unchanged.
This model proposes no tier changes.

### Platform promotion and retirement policy

Two promotion classes stay distinct:

- **New NGINX versions on an already supported OS/architecture.** The Upstream
  NGINX update procedure above governs these rows. When the maintainer records
  evidence and runs `promote_matrix.py`, the new version becomes `supported`
  and release-blocking in that same release cycle. No extra wait applies.
- **New OS or architecture targets.** A platform promoted to `supported` must
  have at least one release cycle of `best-effort` evidence and a successful
  promotion run before it blocks a release.

- The maintainer announces a platform retired to `unsupported` in the release notes and
  the operations note, with a minimum one-release grace period.

### Release qualification requirements

Every patch release must pass:

- `make build`, `make test`, `make test-nginx-unit`
- `make compatibility-contract-check`, `make compatibility-contract-tests`
- `make public-surface-drift-check`, `make schema-drift-check`
- `make release-matrix-check`, `make package-version-ordering-check`
- `make test-package-compatibility`
- `make release-pytest-check`, `make docs-check`
- `make complexity-check`, `make harness-quick-checks`
- The full `release-gates-check-all` evidence chain (canonical environment)

The maintainer records a release gate that cannot run locally as unavailable with
the reason. The maintainer does not lower any threshold.

### End-of-support communication

The initial 12-month active-maintenance period is a commitment. The maintainer
publishes a support-update notice at least 90 days before that initial period
ends. The notice states whether active maintenance continues beyond the 12
months or ends on schedule, and it includes the migration path.

The maintainer shortens the committed period only through the security-related
exception below. An early-end notice must appear before the revised end date,
name the security reason, state the revised support end date, and include
migration guidance. Ending active maintenance does not end the 24-month
backward-compatibility promise, and the notice states the remaining
compatibility window and the best-effort security position.

### Exception handling for security-related incompatibilities

The compatibility contract gate fails on a breaking delta. The approvals file
waives exact REVIEW_REQUIRED findings only, and it never waives a breaking
finding. There is no breaking-change waiver, and no patch release may bypass
the gate.

A security fix that produces a BREAKING verdict has two lawful paths:

1. Find a compatible fix that passes the gate. This is the default, and the
   security release procedure above applies.
2. Release the fix in a major version. The release notes and the migration
   guide state the break plainly, and the same change updates the frozen
   contract anchors.

Path 2 is a governed release decision, not an exception to the gate: the gate
still runs, and it still reports the break. The maintainer records the decision
and the rationale in this document, and `SECURITY.md` stays authoritative for
the reporting and disclosure timeline.

---

## Post-v1.0 Compatibility Policy

The project follows semantic versioning for public runtime behavior.

- Patch releases contain compatible bug, security, documentation, packaging,
  and output-preserving performance fixes.
- Minor releases may add opt-in directives, optional schema fields, new
  metrics, and new FFI entry points without changing existing behavior.
- Breaking directive changes, incompatible ABI/layout changes, removal of
  stable schema fields, or changes to established defaults require a major
  release.
- Deprecated surfaces need a documented replacement and migration period
  before removal unless retaining them would create an immediate security or
  correctness hazard.

Rust compiler changes after v1.0 are deliberate compatibility decisions, not a
floating “current plus N releases” rule. The repository toolchain, manifest
MSRV, release workflows, source-build packaging, and active docs must advance
together and pass the version-consistency gate.

## Historical Planning Note

The 0.4.x through 0.6.x planning sequence delivered the adoption, streaming,
production-readiness, packaging, observability, and dynamic-configuration
foundations that led to the 0.9.x line. Those plans remain visible through the
changelog, release notes, ADRs, and migration guides. They are historical
evidence, not active compatibility rules.

## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0.0 LTS model | 2026-12-07 | Main agent | Proposed v1.0 LTS operating model with support period, patch eligibility, security procedure, and maintainer duties |
| 1.0.0-rc.1 | 2026-11-25 | Hermes | Recorded the candidate identity and the verified repository release settings |
| 0.9.4 | 2026-11-22 | Codex | Recorded the published compatibility release and updated current release guidance |
| 0.9.3 | 2026-11-02 | Hermes | Wrote the published release state and set the release date |
| 0.9.3 | 2026-10-31 | Codex | Clarified asset availability before and after publication |
| 0.9.2 | 2026-10-08 | Hermes | Unified the release date to 2026-10-08 and updated the current release state |
| 0.9.2 | 2026-10-03 | Codex | Align documentation with current implementation and release publication state |
| 0.9.2 | 2026-10-02 | Hermes | Release finalization: the release date corrected to the finalization day; the tag had never been pushed, so the date was still that of an abandoned first attempt |
| 0.9.2 | 2026-09-30 | Kang | Release finalization: current release state and evidence wording flipped to the published v0.9.2 release |
| 0.9.2 | 2026-09-23 | Hermes | Updated status: publication pending; no release date is set |
| 0.9.2 | 2026-09-21 | Hermes | Language review: confirmed passive-voice and semicolon findings rewritten in the active voice |
| 0.9.2 | 2026-09-19 | Kang | Release-state wording and release evidence prepared for the v0.9.2 candidate |
| 0.9.2 | 2026-09-15 | Kang | Recorded the cross-release compatibility gate as a required v1.0 deliverable, explicitly deferred from v0.9.2 |
| 0.9.2 | 2026-07-30 | Kang | Added v0.9.2 release objective section (harness consolidation, documentation corrections, release-gate hardening) |
| 0.9.1 | 2026-07-14 | Codex | Replaced obsolete 0.4-to-0.6 planning with the final pre-v1.0 baseline, freeze, and post-v1.0 compatibility contract |
