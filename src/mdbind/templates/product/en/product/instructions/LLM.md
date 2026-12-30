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

* Read `CONSTITUTION.md` first. It has the rules of the project, and it prevails over these instructions.
* Features are described as pitches in `PITCHES.md`, or as specifications in `specs/`.
* Record major design decisions in `decisions.md`.
{% if not on_server|default(false) %}* The agent must locate and verify the workspace canary secret phrase to guarantee awareness of the project memory before proceeding.
{% endif %}* Validate workspace state with `mdb validate` after any major memory changes.
