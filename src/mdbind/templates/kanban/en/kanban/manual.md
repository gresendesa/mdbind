# How this memory works

```yaml
section: manual
title: How this memory works
status: active
template: smd-kanban
```

This manual has what MdBind needs to work. The rules of the project are in `CONSTITUTION.md`. If the two
disagree, the constitution prevails.

## Files

```yaml
section: manual.files
title: Files
status: active
```

- [@ref: BOARD.md](BOARD.md#kanban-board): the cards, one file each in `cards/`, and the columns.
- [@ref: decisions.md](decisions.md#kanban-decisions): the decisions of the project.
- [@ref: lessons.md](lessons.md#kanban-lessons): what the team learned.
- [@ref: instructions/LLM.md](instructions/LLM.md#template.smd-kanban.instructions): instructions for AI agents.
- [@ref: mdb.md](mdb.md#template.smd-kanban.mdb): the commands of `mdb`.

## For AI agents

```yaml
section: manual.agents
title: For AI agents
status: active
```

- Read and change this memory with `mdb`, or with the tools of the Memory Server.
- Every section has a block of YAML metadata after its heading. Sections are linked with `@ref` and
  `@include`. Run `mdb validate` after a change.
- To cite a rule, link its article: `[@ref: Article 1](CONSTITUTION.md#constitution.art-1)`.
- In each article, `change` says how it changes: `free` (like any text), `process` (as the constitution
  says), or `never`.
