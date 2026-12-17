# Harness Maintenance Guide

This guide explains how to maintain the repo-owned harness without turning it
into a second product or a local-only workflow.

Use it when you need to:

- update agent-facing repository rules
- add or refine a risk pack
- wire new validation paths into the harness
- reconcile public repo truth with optional local adapter helpers

## What the Harness Owns

The harness owns repository-level execution guidance for spec-driven work:

- spec resolution policy
- routing and pack selection
- verification family wiring
- conflict and escalation policy
- cheap and full validation entrypoints

It does **not** own:

- runtime NGINX semantics already documented elsewhere
- private local spec details outside tracked repository contracts
- ephemeral task logs that belong in local state, not tracked docs

## Public Source of Truth

When you change harness behavior, update repo-owned truth first:

- `AGENTS.md`
- `docs/harness/`
- `tools/harness/`
- `Makefile`
- `.github/workflows/ci.yml`

Optional local files may summarize or refine behavior, but they must follow the
tracked contract instead of inventing one.

## Startup instructions

Keep cross-domain safeguards and mandatory verification triggers in
`AGENTS.md`. Leave room for more specific instructions within the
[default Codex project instruction budget](https://developers.openai.com/codex/guides/agents-md/)
of 32 KiB. Put domain details in [rules](rules/README.md).

Keep rule IDs and owners consistent across the [rule index](rules/rule-index.md),
domain map, YAML frontmatter and rule headings. Each ID must have one owner.
Keep retired IDs with their historical rules. Use one row per rule in the
index or a bounded range such as `FUZZ-001..007` for a fuzz rule family.

`make harness-check` verifies the root size, links, rule ownership and
detector bindings. It cannot verify that a summary preserves the intent
of a rule. Review changes to mandatory language against the domain text.

## Normal Maintenance Workflow

1. Bind the change to a concrete task or spec when possible.
2. Decide whether the change is:
   - sync work
   - rule evolution
   - or a new risk surface
3. Update tracked harness truth first.
4. Run cheap validation:

```bash
make harness-check
```

5. Run the full check for broad documentation changes, release-gate wiring
   or changes to the validation process:

```bash
make harness-check-full
```

6. If optional local adapters exist, keep them aligned after the
   tracked change is correct.

The cheap path is intentional. Do not automatically widen every maintenance
change into replay scans, history analysis, or release-level checks unless the
change actually touches those surfaces.

For changes to agent guidance, compare the same tasks at the same reasoning
effort. Vary one style rule at a time. Check the resulting behavior against
the task requirements, project conventions and required output format.

## Adding or Changing a Risk Pack

Create or update a risk pack only when the surface is distinct and durable.

Good reasons:

- repeated historical failures in the same technical area
- a new cross-boundary hazard that needs explicit checks
- an existing pack becoming too broad to reason about safely

Poor reasons:

- renaming a pack without changing behavior
- copying runtime docs into harness docs
- adding a pack only because a single task felt inconvenient

When updating a pack:

1. keep the pack focused on task overlays and verification, not domain restatement
2. update the canonical routing manifest
3. update the readable manifest summary if needed
4. add or update targeted regression tests
5. run `make harness-check`

## Evolving Rules from Evidence

The harness should learn from repeated mistakes, but it should not promote
every noisy warning into a permanent rule.

Preferred evidence sources:

1. repeated fixes in git history, especially against `main...HEAD`
2. cross-spec replay recurrences
3. explicit user policy decisions
4. repeated drift or warning patterns captured in local state

Before promoting a rule, ask:

- is the pattern repeated rather than isolated
- does it cross tasks or specs
- would a stronger rule or pack actually prevent the mistake

Use bounded scans for this work. Start with the highest-signal history and the
most relevant spec subset instead of scanning every commit and every replay
artifact by default.

## Optional Local Inputs

The project deliberately allows richer local workflows without making them a
public requirement.

Supported optional inputs include local spec pointers and adapter summaries.

Rules for optional inputs:

- the harness reports absence as `SKIP_NOT_PRESENT`, not failure
- presence may enable stricter local checks
- repo-owned truth still wins if there is disagreement
- local spec inputs are read-only, not a cache or annotation store
- malformed local pointer files, malformed local spec metadata, and damaged
  user-local state files should degrade explicitly rather than crash the tool
  with a raw traceback

## Optional Local Skill Accelerator

For local agent execution choreography, use the repo-tracked skill:

- `skills/nginx-markdown-harness-maintenance/SKILL.md`
- Contributor setup and install options:
  [HARNESS_SKILL_SETUP.md](HARNESS_SKILL_SETUP.md)

Rules for this skill:

- it accelerates routing and verification only
- it does not own durable repository semantics
- it must read routing and checks from `docs/harness/routing-manifest.json`
- it must keep repo-owned truth surfaces authoritative

## Outside Voice

Use outside voice when the harness stops converging cleanly:

- the route keeps flipping
- warnings recur without narrowing
- drift fires more than once
- a safe path exists, but the harness cannot choose confidently

Prefer a different model family than the current driver so the second opinion
is more likely to challenge the current assumptions.

Outside voice is most valuable after repeated drift, ambiguous routing, or
warning triage that does not converge. Use it as a challenge mechanism, not as
the first step for routine maintenance.

## Open-Source Documentation Expectations

When you add harness behavior, document it in the right layer:

- `docs/architecture/` for system design and decision rationale
- `docs/guides/` for maintenance and contributor procedure
- `docs/harness/` for the canonical execution overlays themselves
- `docs/project/` for current status if the change materially alters repository
  posture

Do not leave important design rationale only in ephemeral review threads or
private local notes.

## Verification Checklist

Before closing substantial harness work:

- run `make harness-check`
- run `make harness-check-full` when broader docs or release wiring changed
- make sure new docs link from the relevant index pages
- make sure the readable summary matches the structured manifest
- make sure local-only helpers are still optional rather than required
- add regression coverage for malformed optional inputs and degraded-state paths
  when you touch harness parsing or validation logic
- keep the sync gate healthy: tracked truth, Make targets, CI wiring, and local
  adapters should all reflect the same public contract

## References

- [../harness/README.md](../harness/README.md)
- [../harness/core.md](../harness/core.md)
- [../architecture/HARNESS_ARCHITECTURE.md](../architecture/HARNESS_ARCHITECTURE.md)
- [../architecture/ADR/0005-repo-owned-harness.md](../architecture/ADR/0005-repo-owned-harness.md)


## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 0.9.2 | 2026-08-28 | Kang | Introduced this guide as part of the canonical feature-guides consolidation |
| 0.6.2 | 2026-05-08 | Kang | Unified version narrative to 0.6.2 current release line |
| 0.5.0 | 2026-04-21 | docs-standardization | Standardized formatting, verified directive accuracy against code, added update tracking section |
