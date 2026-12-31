# LLM Instructions - smd-kanban

```yaml
section: template.smd-kanban.instructions
title: LLM Instructions
status: active
template: smd-kanban
tags: [template, llm, kanban, smd]
```

Use this package for continuous flow-based AI-operated memory.

## Operating Rules

```yaml
section: template.smd-kanban.instructions.operating-rules
title: Operating Rules
status: active
tags: [rules, llm]
```

* Read `CONSTITUTION.md` first, and then the laws that it lists, in `laws/`. They have the rules of the project, and they prevail over these instructions.
* Each card is a file in `cards/`. `BOARD.md` explains the format, and has the limits of the columns in `wip_limits`; it holds no list.
* Each decision is a file in `decisions/`. `decisions.md` explains the format.
* Each lesson is a file in `lessons/`. `lessons.md` explains the format.
{% if not on_server|default(false) %}* The agent must locate and verify the workspace canary secret phrase to guarantee awareness of the project memory before proceeding.
{% endif %}* Validate workspace state with `mdb validate` after any major memory changes.
