# Memory Server

```yaml
section: memory-server
record_type: product-specification
title: Memory Server
status: active
owner: gresendesa
created: "2026-11-17"
last_updated: "2026-11-17"
```

This document defines the target architecture of MdBind 2.0: a self-hosted
Memory Server that owns project memory, with the `mdb` CLI and MCP as clients.
It replaces the local-first Living Memory MVP.

[@ref: DEC-007 and DEC-008](decisions.md#project-decisions)
[@ref: Replaced Living Memory Platform](living-memory-platform.md#living-memory-platform)

## Product intent

```yaml
section: memory-server-intent
status: active
owner: gresendesa
```

Several people and agents must be able to read and change the same project
memory at the same time, and anyone with access must be able to see the state
of the project (done vs pending, sprint progress, risk) without reading files.

Making progress visible is a core goal: a web dashboard showing project and
sprint progress is essential. It is sequenced after the core server, but the
direction is not accepted without it.

The command line remains the main working interface for humans and agents. Agents may
also connect directly to the server through MCP. No client writes memory files;
the server is the only writer.

## Principles

```yaml
section: memory-server-principles
status: active
owner: gresendesa
```

1. Markdown files are the authoritative memory.
2. Git is the authoritative revision and provenance mechanism. Each project
   memory is a bare Git repository held by the server.
3. The server is the only writer. Clients send semantic commands, never files.
4. Databases and indexes are disposable projections, rebuildable from Git.
5. History is never rewritten. Rollbacks create new commits.
6. Every write records its author and the code version it was made against.
7. Memory lives in a repository separate from the code repository and is
   linked to it through version anchors.
8. The same server binary runs locally (single user) or on a team host.
9. A memory repository can always be cloned with plain Git for audit, backup,
   or exit.
10. The web dashboard is an essential, first-class client, not an optional
    extra. Project progress (done vs pending, sprint progress, risk) must be
    visible and shareable with people who do not use the CLI. The direction
    is not accepted without it.

## Topology

```yaml
section: memory-server-topology
status: active
owner: gresendesa
```

```text
human --- mdb (CLI) ---+
                       +-- HTTP/JSON --+
browser - dashboard ---+               +--> command service --> Git storage (authority)
agent ---- MCP ------------------------+          |
                                                   +--> projection (SQLite, disposable)
```

- **Command service:** the single semantic core. Every transport calls it.
- **Transports:** HTTP/JSON for the CLI and dashboard; MCP for agents. Both are
  generated from one command schema so semantics cannot diverge.
- **Git storage:** one bare repository per project, accessed through a
  library-backed Git API.
- **Projection:** index for search, graph, Kanban, and metrics.

The only local file the CLI writes in a code repository is `.mdb/remote.yaml`
(server URL and project identity) plus the Git hook used for anchoring.

## Concurrency model

```yaml
section: memory-server-concurrency
status: active
owner: gresendesa
```

- Each command declares the revision of the artifact (and section, when
  applicable) it read.
- If the memory head moved but the target artifact or section did not change,
  the server reapplies the command on the new head automatically.
- If the same section changed, the server returns a typed conflict with the
  current content and a diff. It never overwrites silently.
- Sequential IDs (`B-XXX`, `SPR-YYYY-NN`, ...) are allocated atomically by the
  server.
- Consolidated files such as `backlog.md` and `sprint.md` are generated from
  item records, not edited by hand, removing the main write hotspot.

## Code and memory version synchronization

```yaml
section: memory-server-sync
status: active
owner: gresendesa
```

An **anchor** links a code commit to a memory commit. Anchors are recorded in
both directions:

- **Code to memory:** a `prepare-commit-msg` hook installed by `mdb` adds the
  trailer `Mdb-Memory: <project>/<memory-ref>@<memory-sha>` to each code
  commit. Commits without the trailer (web merges, squashes, CI) resolve to
  the nearest ancestor that has one.
- **Memory to code:** every write sent by the CLI or MCP records the trailer
  `Code-Ref: <repo>@<code-sha>[+dirty]` in the memory commit. The CLI reads the
  local HEAD; MCP callers pass it as a command parameter. The server keeps an
  anchor index as a projection.

Semantics: the anchored memory of a code commit is the memory as it was when
that code commit was created.

Operations:

- `mdb log --at code:<sha>`: read-only view of memory at that code version.
- `mdb rollback --to-code <sha>`: creates a new memory commit restoring the
  **entire** memory to the anchored state. Shared work recorded after the
  anchor is also regressed; the command shows what will be regressed and asks
  for confirmation. The rollback itself can be rolled back.
- `mdb rollback --to-memory <sha>`: restores memory to that commit and checks
  out the matching code commit in the local repository after confirmation.
  It refuses to check out over uncommitted code changes.

## Command surface

```yaml
section: memory-server-commands
status: active
owner: gresendesa
```

Commands return deterministic JSON. Mutations return affected files, previous
and new commit, qualified identities, author, code anchor, and validation
result. Equivalent operations exist in the CLI and as MCP tools:

```text
mdb remote add|show            mdb artifact create|get|update|transition
mdb project create|list        mdb artifact record-execution
mdb context|get|query|search   mdb log [--at code:<sha>]
mdb tree|backlinks|impact      mdb rollback --to-code|--to-memory
mdb import|export              mdb serve
mdb hooks install              mdb index rebuild|status
```

Read commands that exist today (`context`, `get`, `query`, `search`, `tree`,
`backlinks`, `impact`, `diff`) keep their output contracts but run on the
server.

## Security (self-hosted)

```yaml
section: memory-server-security
status: active
owner: gresendesa
```

- Local mode binds to localhost and needs no authentication.
- Team mode requires a per-user token. The token owner becomes the author of
  each memory commit.
- SaaS concerns (multi-tenancy, OAuth, billing) are out of scope.

## Migration

```yaml
section: memory-server-migration
status: active
owner: gresendesa
```

`mdb import` moves an existing in-repo memory (for example `scrum/`) to the
server, preserving its Git history for those paths. `mdb export` writes the
memory back as files, keeping the migration reversible. MdBind 2.0 is a major
version because the CLI stops writing memory files.

## Implementation backlog

```yaml
section: memory-server-backlog
status: active
owner: gresendesa
```

- `B-063`: server-side Git storage service;
- `B-064`: semantic command service, concurrency, and ID allocation;
- `B-065`: server process, HTTP/JSON API, and tokens;
- `B-066`: MCP adapter;
- `B-067`: `mdb` 2.0 client mode;
- `B-068`: code and memory version synchronization;
- `B-069`: import and export of existing memories;
- `B-070`: progress dashboard and Kanban;
- `B-071`: generated consolidators;
- `B-072`: end-to-end multi-writer acceptance scenario.

Deferred: permanent memory branch identities (`BR-XXX`) and cross-memory
synthesis (`SYN-XXX`) from the replaced plan.
