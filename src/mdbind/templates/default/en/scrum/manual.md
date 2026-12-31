# How this memory works

```yaml
section: manual
title: How this memory works
status: active
template: smd-default
```

This manual has what MdBind needs to work. The rules of the project are in `CONSTITUTION.md` and in the laws that
it lists, in `laws/`. If this manual disagrees with them, they prevail.

## Files

```yaml
section: manual.files
title: Files
status: active
```

- [@ref: backlog.md](backlog.md#backlog): the summary of the backlog; each item has its file in `backlog/`.
- [@ref: sprints.md](sprints.md#sprints): the summary of the sprints; each sprint has its file in `sprints/`.
- [@ref: decisions.md](decisions.md#decisions): the format of the decisions; each has its file in `decisions/`.
- [@ref: experience.md](experience.md#experience): the format of the lessons; each has its file in `experience/`.
- [@ref: architecture.md](architecture.md#architecture): the design of the system.
- [@ref: instructions/LLM.md](instructions/LLM.md#template.smd-default.instructions): instructions for AI agents.
- [@ref: mdb.md](mdb.md#template.smd-default.mdb): the commands of `mdb`.

## IDs

```yaml
section: manual.ids
title: IDs
status: active
```

The formats of the IDs, and their rules, are in the laws. The Memory Server gives the next ID.

## Scales

```yaml
section: manual.scales
title: Scales
status: active
```

- `po_priority` has the priority of an item, and `risk` its risk, as numbers.
- The meaning of the numbers, and the risk of a sprint, are in the laws.

## Records

```yaml
section: manual.records
title: Records
status: active
```

- Status of an item: `todo`, `refined`, `planned`, `doing`, `review`, `blocked`, `done`, `obsolete`.
- Status of a sprint: `planned`, `doing`, `review`, `blocked`, `done`, `cancelled`, `obsolete`.
- Status of a decision: `proposed`, `approved`, `replaced`, `obsolete`.
- Status of a lesson: `open`, `mitigated`, `resolved`, `obsolete`.
- The fields of every record: `status`, `owner`, `created`, and `last_updated`.

## For AI agents

```yaml
section: manual.agents
title: For AI agents
status: active
```

- Read and change this memory with `mdb`, or with the tools of the Memory Server.
- Every section has a block of YAML metadata after its heading. Sections are linked with `@ref` and
  `@include`. Run `mdb validate` after a change.
- To cite a rule, link its article: `[@ref: Article 1](CONSTITUTION.md#constitution.art-1)`. In a law, the section
  has the name of its file: `law.<name>.art-1`.
- The path of a link starts at the folder of the file that has it. From a file in a subfolder, the same rule is
  `../CONSTITUTION.md#constitution.art-1`.
- In each article, `change` says how it changes: `free` (like any text), `process` (as the constitution
  says), or `never`. A law changes only with the approval of the person.
