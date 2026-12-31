# LLM Instructions - smd-minimal

```yaml
section: template.smd-minimal.instructions
title: LLM Instructions
status: active
template: smd-minimal
tags: [template, llm, minimal, smd]
```

Use this package for lightweight development memory.

## Operating Rules

```yaml
section: template.smd-minimal.instructions.operating-rules
title: Operating Rules
status: active
tags: [rules, llm]
```

* Read `CONSTITUTION.md` first, and then the laws that it lists, in `laws/`. They have the rules of the project, and they prevail over these instructions.
* The list of tasks is in `todo.md`, and the log of changes, by date, in `CHANGELOG.md`.
{% if not on_server|default(false) %}* The agent must locate and verify the workspace canary secret phrase to guarantee awareness of the project memory before proceeding.
{% endif %}* Validate workspace state with `mdb validate` after any major memory changes.
