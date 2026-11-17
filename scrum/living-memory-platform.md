# Living Memory Platform

```yaml
section: living-memory-platform
record_type: product-specification
title: Living Memory Platform
status: replaced
owner: gresendesa
created: "2026-07-16"
last_updated: "2026-11-17"
```

> **Replaced (2026-11-17):** DEC-007 replaces the local-first MVP described
> here with the remote Memory Server direction. This document is kept as
> history; the replacement specification will supersede it.

This document defines the target architecture and first MVP for evolving MdBind
into a shared living-memory platform for software projects and AI agents.

MdBind is owned by Guilherme Resende Sá (`gresendesa`) and remains the primary
codebase and authoritative project-memory system. Backlog.md is an upstream
reference implementation and a source of workflow, CLI, web, and Kanban ideas
and components. The platform must preserve MdBind-native Markdown as its
canonical storage contract.

## Product intent

```yaml
section: living-memory-product-intent
status: active
owner: gresendesa
```

The platform must let people and agents plan, execute, review, and preserve
project work without depending on private conversation history or a proprietary
database.

Project memory must remain fully represented by ordinary Markdown files and Git
objects. Every durable result produced by a person, an agent, a CLI command, or
a web interaction must be materialized in files and versioned.

The database, search index, graph index, Kanban board, metrics, and dashboards
are projections. They may be deleted and rebuilt without loss of authoritative
information.

## Non-negotiable principles

```yaml
section: living-memory-principles
status: active
owner: gresendesa
```

1. Markdown files are the authoritative memory.
2. Git is the authoritative revision and provenance mechanism.
3. The Git integration is internal and transparent to the user.
4. Core Git operations must use a library-backed Git API behind a platform
   abstraction. Core behavior must not depend on users manually executing Git
   commands.
5. No persistent state may exist only in a database.
6. Every projection must identify its source repository, memory branch, file,
   section, and commit.
7. Deleting the projection database must not delete or damage memory.
8. Branches may represent permanent and independent memory lines; they are not
   required to merge into a main branch.
9. Local IDs remain short and readable, such as `B-001`, `SPR-001`, `ADR-001`,
   and `SYN-001`.
10. A coding agent may perform planning and implementation in the same workflow.
11. The web interface is optional. The system must remain useful through files,
    CLI, IDE integrations, and agent clients.
12. AI-generated durable results must be written to files.
13. Consolidation is semantic synthesis, not necessarily a Git merge.
14. Consolidation must preserve provenance and must never overwrite source
    memories.

## Source repositories and implementation boundary

```yaml
section: living-memory-source-repositories
status: active
owner: gresendesa
```

The first MVP is developed primarily in `gresendesa/mdbind`.

The Codex workspace must also include `MrLesk/Backlog.md` as a sibling source
repository for study and selective reuse.

The repositories have these roles:

- **MdBind:** canonical Markdown syntax, section identity, graph operations,
  validation, context retrieval, schemas, CLI foundation, and project memory.
- **Backlog.md:** reference for task semantics, acceptance criteria, Definition
  of Done, implementation plans, execution notes, final summaries, terminal
  Kanban, browser interaction, agent workflow, and reusable web components.

The first MVP must not run two independent writers against the same Markdown
files. All persistent writes must pass through the new MdBind command service.
Backlog.md code may be adapted or ported when useful, with its MIT attribution
preserved, but Backlog.md frontmatter is not the canonical memory format.

## Memory branch model

```yaml
section: living-memory-branch-model
status: active
owner: gresendesa
```

Each memory line is associated with a Git branch and has a permanent short
identifier stored in the branch itself:

```yaml
# .mdb/branch.yaml
memory_id: BR-017
name: feature-auth
aliases:
  - authentication
created: "2026-07-16"
created_by: gresendesa
```

The branch name is a mutable alias. `BR-017` is the permanent identity.
Renaming or recreating a branch name must not silently change the identity of
an existing memory.

An internal Git ref such as `refs/mdbind/registry` may coordinate sequential
`BR-XXX` allocation and aliases. This ref is administrative infrastructure,
not a main memory branch. It must be reconstructible by scanning branch
descriptors.

A branch may represent a team, hypothesis, product direction, implementation
line, research context, or independent perspective. The platform must never
assume that every branch will be merged.

## Artifact identity and URIs

```yaml
section: living-memory-identity
status: active
owner: gresendesa
```

Artifact IDs are local to a memory branch. The same local ID may exist in many
branches without collision.

Examples:

- Friendly identity: `feature-auth/B-001`
- Canonical identity: `BR-017/B-001`
- Logical URI: `mdb://BR-017/B-001`
- Section URI: `mdb://BR-017/B-001#execution-evidence`
- Immutable revision URI: `mdb://BR-017/B-001@a72f91c#execution-evidence`

The canonical logical identity is:

```text
(repository identity, memory_id, artifact_id)
```

The canonical revision identity is:

```text
(repository identity, memory_id, artifact_id, commit_sha)
```

Cross-branch readers must preserve every qualified identity. They must not
select a single winner merely because two branches contain `B-001`.

## Git as an internal versioning service

```yaml
section: living-memory-git-service
status: active
owner: gresendesa
```

Git is a native platform service, not a sequence of instructions exposed to the
user.

The implementation must provide a `GitRepository` port or equivalent internal
API supporting at least:

- repository discovery and validation;
- ref and branch enumeration;
- immutable commit resolution;
- tree and blob reads without checking out every branch;
- branch descriptor creation and inspection;
- atomic file mutations;
- commit creation;
- compare-and-swap ref updates;
- history and provenance queries.

A persistent command follows this transaction:

1. Resolve the target memory and expected branch head.
2. Read the authoritative Markdown from the expected commit or working tree.
3. Apply a semantic patch while preserving unknown metadata and body content.
4. Validate the resulting MdBind structure and references.
5. Create the required Git blobs, trees, and commit.
6. Atomically update the target ref only when its head still matches the
   expected commit.
7. Reindex the accepted commit.
8. Return the new commit and qualified artifact identity.

A concurrent ref movement must produce an explicit conflict. The platform must
not silently overwrite another writer.

The default user experience must not require `git add`, `git commit`, branch
checkout, worktree management, or knowledge of Git internals. History may be
exposed for inspection, but versioning operations are performed by the
platform.

## MdBind-native artifacts

```yaml
section: living-memory-artifacts
status: active
owner: gresendesa
```

The first supported artifact types are:

- `B-XXX`: living work contract or backlog item;
- `SPR-XXX`: sprint or execution cycle;
- `ADR-XXX`: architectural or governance decision;
- `SYN-XXX`: cross-memory synthesis.

The first MVP must fully implement `B-XXX`. Other types may initially be read
as generic MdBind records while preserving their metadata and graph edges.

A backlog item is a living work contract containing or referencing:

1. intention and context;
2. scope and acceptance criteria;
3. implementation plan;
4. implementation evidence;
5. tests performed;
6. result review;
7. deviations and blockers;
8. subsequent learning;
9. newly discovered backlog items;
10. related commits and modified files.

The file must remain valid Markdown and use MdBind section metadata. Writers
must preserve fields and sections they do not understand.

## Command service

```yaml
section: living-memory-command-service
status: active
owner: gresendesa
```

All writers use one semantic command service shared by CLI, MCP, web, IDE, and
agent integrations.

The first MVP command surface must support operations equivalent to:

```text
memory branch create
memory branch list
memory artifact create
memory artifact get
memory artifact update
memory artifact transition
memory artifact record-execution
memory index rebuild
memory index status
memory serve
```

Command responses must have deterministic JSON representations suitable for
agents. A command that changes durable state must return the affected files,
previous commit, new commit, qualified identities, and validation result.

Direct database-only mutation endpoints are forbidden.

## Rebuildable projection

```yaml
section: living-memory-projection
status: active
owner: gresendesa
```

The first MVP uses SQLite as a disposable local projection.

The projection must be rebuildable from Git refs and Markdown files using a
single command. It stores no authoritative content that cannot be recovered
from Git.

The minimum projected entities are:

- repositories;
- memory branches and aliases;
- commits;
- artifacts;
- artifact revisions;
- sections;
- graph edges;
- backlog fields used by Kanban and search;
- index runs and diagnostics.

Every projected row representing content must retain source coordinates:

```text
repository
memory_id
branch_name_at_index_time
commit_sha
file_path
section_id
content_hash
```

The system must still read and validate the active memory directly from files
when the database does not exist.

## Web and Kanban projection

```yaml
section: living-memory-web
status: active
owner: gresendesa
```

The first web experience is a local browser application adapted from useful
Backlog.md concepts and components.

It must provide:

- selection and filtering by memory branch;
- qualified IDs such as `BR-017/B-001`;
- Kanban columns derived from Markdown metadata;
- artifact detail and Markdown rendering;
- editing of supported metadata and living-contract sections;
- drag-and-drop status transition;
- display of source branch, file, and commit;
- reindex status and validation errors.

Every edit must call the semantic command service, produce a Markdown change,
validate it, create a Git commit, and update the projection. The browser must
never treat the database as the writable source of truth.

## Agent workflow

```yaml
section: living-memory-agent-workflow
status: active
owner: gresendesa
```

A coding agent may perform the complete cycle:

1. read the target qualified artifact and relevant graph context;
2. refine intent, scope, acceptance criteria, and plan;
3. update the living work contract;
4. implement code;
5. execute tests;
6. record modified files, commits, evidence, deviations, blockers, and results;
7. transition status;
8. create follow-up backlog items when necessary.

The agent must not depend on private conversation history for continuity. A new
agent session must be able to reconstruct relevant state from the repository,
qualified artifact, and linked memory.

## Consolidation model

```yaml
section: living-memory-consolidation
status: planned
owner: gresendesa
```

Cross-branch consolidation is outside the first MVP implementation, but the MVP
identity and provenance model must not block it.

A future consolidation agent will read multiple qualified artifacts and create
a new `SYN-XXX.md` file. It must:

- preserve all source memories;
- cite immutable commit-qualified URIs;
- identify equivalent content;
- report divergence and contradiction explicitly;
- identify cross-branch dependencies;
- produce semantic synthesis without silently selecting a winner.

A synthesis is a new artifact, not an overwrite and not necessarily a Git merge.

## First MVP scope

```yaml
section: living-memory-mvp-scope
status: active
owner: gresendesa
```

The first MVP is an end-to-end local-first demonstration with these capabilities:

1. Open the MdBind repository and use an API-backed internal Git service.
2. Create or recognize independent memory branches with permanent `BR-XXX` IDs.
3. Create the same local artifact ID in two branches and preserve both qualified
   identities.
4. Read and index artifacts from several branches without merging them.
5. Create and update MdBind-native living backlog contracts.
6. Automatically validate and commit every persistent memory mutation.
7. Rebuild a SQLite projection from Git and Markdown.
8. Display all qualified backlog items in a local browser Kanban.
9. Move a card and persist the status change back to Markdown and Git.
10. Provide deterministic JSON commands usable by Codex and other agents.

The first MVP does not include:

- production multi-user authentication;
- hosted SaaS deployment;
- PostgreSQL;
- semantic consolidation execution;
- embeddings as an authoritative retrieval mechanism;
- automatic merging of independent memories;
- complete support for every Backlog.md feature;
- replacement of MdBind syntax by Backlog.md frontmatter.

## MVP acceptance scenario

```yaml
section: living-memory-mvp-acceptance
status: active
owner: gresendesa
```

The MVP is accepted when the following scenario passes without requiring the
user to run Git commands:

1. Create memory branch `feature-auth` with permanent identity `BR-001`.
2. Create `BR-001/B-001` as a MdBind-native living work contract.
3. Create an independent memory branch `infrastructure` with identity `BR-002`.
4. Create another local `B-001`, resulting in `BR-002/B-001`.
5. Rebuild the projection database from Git and Markdown.
6. Open the browser and see both qualified items as separate cards.
7. Move `BR-002/B-001` from `todo` to `doing`.
8. Verify that the target Markdown file changed and a new commit was created on
   the correct branch.
9. Delete the SQLite database.
10. Rebuild it and obtain the same cards, graph identities, statuses, and source
    provenance.
11. Query each artifact through JSON and receive memory ID, branch alias, file,
    section, and commit.
12. Run the automated suite and documented manual regression scenario
    successfully.

## Implementation backlog

```yaml
section: living-memory-implementation-backlog
status: active
owner: gresendesa
```

The first MVP is decomposed into the following project-memory items:

- `B-053`: bootstrap the dual-repository MVP architecture;
- `B-054`: implement the internal Git repository service;
- `B-055`: implement branch descriptors and permanent memory IDs;
- `B-056`: implement qualified cross-branch identity and reads;
- `B-057`: implement the MdBind-native living work contract;
- `B-058`: implement the rebuildable SQLite projection;
- `B-059`: implement the semantic command service and JSON CLI;
- `B-060`: adapt the local web Kanban and artifact browser;
- `B-061`: validate the end-to-end agent and recovery scenario.

The detailed records under `scrum/backlog/` are the authoritative execution
contracts for these items.
