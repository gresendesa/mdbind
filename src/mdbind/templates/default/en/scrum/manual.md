# How this memory works

```yaml
section: manual
title: How this memory works
status: active
template: smd-default
```

This manual has what MdBind needs to work. The rules of the project are in `CONSTITUTION.md`. If the two
disagree, the constitution prevails.

## Files

```yaml
section: manual.files
title: Files
status: active
```

- [@ref: backlog.md](backlog.md#backlog): the summary of the backlog; each item has its file in `backlog/`.
- [@ref: sprints.md](sprints.md#sprints): the summary of the sprints; each sprint has its file in `sprints/`.
- [@ref: decisions.md](decisions.md#decisions): the decisions.
- [@ref: experience.md](experience.md#experience): retrospectives and incidents.
- [@ref: architecture.md](architecture.md#architecture): the design of the system.
- [@ref: instructions/LLM.md](instructions/LLM.md#template.smd-default.instructions): instructions for AI agents.
- [@ref: mdb.md](mdb.md#template.smd-default.mdb): the commands of `mdb`.

## IDs

```yaml
section: manual.ids
title: IDs
status: active
```

| Record | Format | Example |
|--------|--------|---------|
| Backlog item | `B-YYYY-MM-NNN` | `B-2027-01-001` |
| Sprint | `SPR-YYYY-MM-NNN` | `SPR-2027-01-001` |
| Task of a sprint | `TXX`, cited with its sprint | `T03` |

The numbers restart each month. An ID is never used again. The Memory Server gives the next one.

## Scales

```yaml
section: manual.scales
title: Scales
status: active
```

- `po_priority`: 1 = critical, 2 = high, 3 = medium, 4 = low.
- Risk of a task: low = 1, medium = 2, high = 3.
- Risk of a sprint: the average of its tasks. Up to 1.4 is low, up to 2.3 is medium, and above it is high.

## Records

```yaml
section: manual.records
title: Records
status: active
```

- Status: `todo`, `doing`, `blocked`, `done`, `obsolete`.
- Every record has `status`, `owner`, and its dates.
- An old record is not deleted: it becomes `obsolete`, with the date and the reason.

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
