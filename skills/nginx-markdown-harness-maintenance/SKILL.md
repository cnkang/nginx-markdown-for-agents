---
name: nginx-markdown-harness-maintenance
description: Use when changing this repository's agent rules, harness routing, checks, skill instructions or their Make and CI wiring. Also use for explicit spec resolution or verification planning.
---

# NGINX Markdown Harness Maintenance

Follow the current user request over skill workflow defaults. Reviews and plans
do not authorize writes. If this skill causes a pause, link this file,
quote the applicable instruction, and explain the unresolved dependency.

Use `AGENTS.md` and `docs/harness/` for the contract.
For broad edits, resolve the spec with
`python3 tools/harness/resolve_spec.py --hint "<task summary>"`.
Use [truth surfaces](references/truth-surfaces.md) for scope, optional
inputs, escalation and evidence requirements.

Route changes from the repository root:

```sh
python3 skills/nginx-markdown-harness-maintenance/scripts/harness_route.py --from-git
```

Use `--file <path>` for planned changes. Inspect the current matches and
commands. An empty plan does not establish that the task needs no checks.
Use the [verification map](references/verification-map.md) and
`docs/harness/rules/checklist.md` to select the applicable checks.
Keep required production gates and report results and unresolved risks.

## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 0.9.2 | 2026-08-24 | Hermes | Split long Definition of Done bullets into concise statements while keeping all evidence paths and requirements |
| 0.9.2 | 2026-08-08 | Kang | STE-inspired writing-style cleanup (long instruction, passive voice) |
| 0.6.2 | 2026-05-08 | Kang | Unified version narrative to 0.6.2 current release line |
| 0.5.0 | 2026-04-21 | docs-standardization | Added update tracking section |
