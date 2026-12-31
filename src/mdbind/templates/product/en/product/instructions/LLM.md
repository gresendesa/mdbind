# LLM Instructions - smd-product

```yaml
section: template.smd-product.instructions
title: LLM Instructions
status: active
template: smd-product
tags: [template, llm, product, shape-up, smd]
```

Use this package for product-driven Shape Up style development memory.

## Operating Rules

```yaml
section: template.smd-product.instructions.operating-rules
title: Operating Rules
status: active
tags: [rules, llm]
```

* Read `CONSTITUTION.md` first, and then the laws that it lists, in `laws/`. They have the rules of the project, and they prevail over these instructions.
* Pitches are sections of `PITCHES.md`, and decisions, of `decisions.md`. Specifications are files in `specs/`, and cycles, in `cycles/`.
* `manual.md` explains the records and their status.
{% if not on_server|default(false) %}* The agent must locate and verify the workspace canary secret phrase to guarantee awareness of the project memory before proceeding.
{% endif %}* Validate workspace state with `mdb validate` after any major memory changes.
