# mdb — MdBind CLI Synthetic Reference Manual

```yaml
section: template.smd-kanban.mdb
title: mdb CLI Synthetic Manual
status: active
template: smd-kanban
tags: [template, manual, mdb, smd]
```

This manual provides a synthetic reference of the `mdb` CLI tool for AI agents and developers operating in this workspace. AI agents MUST use `mdb` as the primary tool to browse, query, validate, and compose the memory graph.

## 1. Core Concepts

- **Section URI**: Every section in a Markdown file is a node in the graph, identified by `path/to/file.md#section-id`.
- **Metadata Block**: Every valid section starts with a YAML header immediately after its heading:
  ```text
  section: section-id
  title: Section Title
  status: active
  ```
- **Directives**:
  - `[@ref: label](path/to/file.md#section-id)`: Creates a directional dependency link.
  - `[@include: label](path/to/file.md#section-id)`: Indicates an inclusion/transclusion to embed target content during composition.

## 2. CLI Reference & Command Directory

### Graph Queries & Retrieval
- `mdb get <URI>`: Extracts the original markdown content of a section with 100% fidelity.
- `mdb tree <URI>`: Shows the hierarchy of inclusions and references starting from a node.
- `mdb compose <URI> [--deduplicate]`: Resolves inclusions recursively to build a single composed document.
- `mdb backlinks <URI>`: Discovers all sections pointing to the target URI.
- `mdb search <predicate>`: Searches sections by metadata key/value pairs (e.g., `tags=rules`, `status=todo`).
- `mdb query <expression>`: Performs advanced query expression matching.
- `mdb neighbors <URI> [--depth N]`: Discovers adjacent nodes in the memory graph.
- `mdb explain <URI_A> <URI_B>`: Traces paths and connections between two nodes.
- `mdb impact <URI>`: Shows downstream nodes affected by changes to a section.
- `mdb diff <URI> [--since <git-ref>]`: Compares semantic changes against git history.

### Context Generation for LLMs
- `mdb context <URI>`: Builds a structured prompt payload with the target section and direct dependencies.
- `mdb context-compose <URI> [--token-limit N]`: Recursively composes descendant sections within a token budget.

### Validation & Scaffolding
- `mdb validate [--root <path> | --file <path.md>]`: Validates schema conformity, detects cycles, broken references, and verifies template conformity (all markdown files reachable from `CONSTITUTION.md`).
- `mdb init --template <package|URL>`: Scaffolds a new workspace from a template.
- `mdb pack <directory> --output <filename.zip>`: Packages a workspace directory into a template package.
- `mdb metadata get|update|unset <URI>`: Interacts with the dynamic metadata of a section.

## 3. Recommended Navigation Workflow for AI Agents

1. **Orientation**: Run `mdb validate` to ensure workspace integrity.
2. **Constitutional Check**: Run `mdb get CONSTITUTION.md#constitution` to read the rules, `mdb get laws/done.md#law.done` for each law that it lists, and `mdb get manual.md#manual.files` to know the files.
3. **Task Tracking**: Run `mdb search status=doing` to list the cards in progress. `BOARD.md#kanban-board` explains the cards and the columns.
4. **Context Retrieval**: Use `mdb context-compose` or `mdb compose` on active task nodes to build complete context before executing code changes.
