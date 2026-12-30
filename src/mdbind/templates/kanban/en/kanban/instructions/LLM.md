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

* Read `CONSTITUTION.md` first. It has the rules of the project, and it prevails over these instructions.
* Keep one file for each card in `cards/`, and change its `status` as soon as the work moves. `BOARD.md` explains the format; it holds no list.
* Respect the limits of work in progress in `wip_limits`, in `BOARD.md`, when there are any.
* Record each decision in its own file in `decisions/`. `decisions.md` explains the format.
* Record each lesson in its own file in `lessons/`. `lessons.md` explains the format.
{% if not on_server|default(false) %}* The agent must locate and verify the workspace canary secret phrase to guarantee awareness of the project memory before proceeding.
{% endif %}* Validate workspace state with `mdb validate` after any major memory changes.
