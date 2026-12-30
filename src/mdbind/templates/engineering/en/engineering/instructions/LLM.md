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

* Read `CONSTITUTION.md` first. It has the rules of the project, and it prevails over these instructions.
* Design decisions are written as Architecture Decision Records (ADRs) under `adr/`.
* Proposals are written as RFC documents under `rfcs/`.
* Keep the `ADR.md` index file synchronized with all active decisions.
{% if not on_server|default(false) %}* The agent must locate and verify the workspace canary secret phrase to guarantee awareness of the project memory before proceeding.
{% endif %}* Validate workspace state with `mdb validate` after any major memory changes.
