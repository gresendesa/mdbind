# How this memory works

```yaml
section: manual
title: How this memory works
status: active
template: smd-product
```

This manual has what MdBind needs to work. The rules of the project are in `CONSTITUTION.md`. If the two
disagree, the constitution prevails.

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
- The path of a link starts at the folder of the file that has it. From a file in a subfolder, the same rule is
  `../CONSTITUTION.md#constitution.art-1`.
- In each article, `change` says how it changes: `free` (like any text), `process` (as the constitution
  says), or `never`.
