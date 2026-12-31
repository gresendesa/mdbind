# How this memory works

```yaml
section: manual
title: How this memory works
status: active
template: smd-product
```

This manual has what MdBind needs to work. The rules of the project are in `CONSTITUTION.md` and in the laws that
it lists, in `laws/`. If this manual disagrees with them, they prevail.

## Files

```yaml
section: manual.files
title: Files
status: active
```

- [@ref: PITCHES.md](PITCHES.md#product-pitches): the proposals of features.
- [@ref: decisions.md](decisions.md#product-decisions): the decisions of the product.
- [@ref: instructions/LLM.md](instructions/LLM.md#template.smd-product.instructions): instructions for AI agents.
- [@ref: mdb.md](mdb.md#template.smd-product.mdb): the commands of `mdb`.

Specifications are in `specs/`, and the work of each cycle in `cycles/`.

## Records

```yaml
section: manual.records
title: Records
status: active
```

- A pitch is a section of `PITCHES.md`. Status: `proposed`, `doing`, `blocked`, `done`, `dropped`.
- A cycle is a file in `cycles/`, linked in the pitches chosen for it. Status: `doing`, `done`, `obsolete`.
- A specification is a file in `specs/`, linked in its pitch. Status: `active`, `obsolete`.
- A decision is a section of `decisions.md`. Status: `proposed`, `approved`, `replaced`, `obsolete`.
- The fields of every record: `status`, `owner`, `created`, and `last_updated`. The formats of the IDs are in the laws.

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
