# LLM Instructions - smd-engineering

```yaml
section: template.smd-engineering.instructions
title: LLM Instructions
status: active
template: smd-engineering
tags: [template, llm, engineering, adr, rfc, smd]
```

Use this package for technical engineering development memory.

## Operating Rules

```yaml
section: template.smd-engineering.instructions.operating-rules
title: Operating Rules
status: active
tags: [rules, llm]
```

* Read `CONSTITUTION.md` first, and then the laws that it lists, in `laws/`. They have the rules of the project, and they prevail over these instructions.
* Architecture decisions (ADRs) are files in `adr/`, and `ADR.md` is their index. Proposals (RFCs) are files in `rfcs/`.
* Milestones are sections of `ROADMAP.md`. `manual.md` explains the records and their status.
{% if not on_server|default(false) %}* The agent must locate and verify the workspace canary secret phrase to guarantee awareness of the project memory before proceeding.
{% endif %}* Validate workspace state with `mdb validate` after any major memory changes.
