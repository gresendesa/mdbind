# Memory Server

```yaml
section: memory-server
record_type: product-specification
title: Memory Server
status: active
owner: gresendesa
created: "2026-11-17"
last_updated: "2026-12-29"
```

This document defines the target architecture of MdBind 2.0: a self-hosted
Memory Server that owns project memory, with the `mdb` CLI and MCP as clients.
It replaces the local-first Living Memory MVP.

[@ref: DEC-007, DEC-008, and DEC-012](decisions.md#project-decisions)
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
2. Git is infrastructure: it stores, versions, transports, and restores the
   content. No project knowledge exists only in Git features (trailers,
   submodules, hooks). Each project memory is a dedicated Git repository,
   held by the server and publishable to any Git provider.
3. The server is the only writer. (Changed by DEC-027: with B-086, clients also create, edit, and delete files.) Clients send semantic commands, never files,
   and the server writes only when a client requests it.
4. Databases and indexes are disposable projections, rebuildable from Git.
5. History is never rewritten. Rollbacks create new commits.
6. Every write records its author. The code version it was made against,
   when given, is recorded in the content.
7. Memory lives in a repository separate from the code repository and is
   linked to it through references written in the memory content.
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

Git storage -- push --> dedicated memory repository on any Git provider (B-076)
```

- **Command service:** the single semantic core. Every transport calls it.
- **Transports:** HTTP/JSON for the CLI and dashboard; MCP for agents. Both are
  generated from one command schema so semantics cannot diverge.
- **Git storage:** one bare repository per project, accessed through a
  library-backed Git API.
- **Remote:** each project may configure one remote Git repository. The server
  commits locally first and pushes afterwards, so an unavailable provider does
  not block work. If the remote diverged, the server stops pushing and reports
  it; it never force-pushes (DEC-013).
- **Read-only copies:** agents download the memory at one commit as plain
  files, only when they ask. A copy is never a source of writes (B-078).
- **Projection:** index for search, graph, Kanban, and metrics.

The only local file the CLI writes in a code repository is `.mdb/remote.yaml`
(server URL and project identity).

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
- Writes to one project run one at a time in arrival order; reads never wait.
  A write may carry a `request_id`, so a repeated request is not written twice.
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

Links between code and memory are memory content (DEC-012), not Git features:

- **Repository registry:** a Markdown record lists the code repositories of the
  project (name, URL, main branch).
- **Code references:** artifacts and execution records name the repository and
  commit they relate to. The CLI sends the local HEAD; MCP callers pass it as
  a command parameter.
- **Code to memory:** the server finds a code commit by searching the content,
  through a disposable index. A commit that is not registered resolves to its
  nearest registered ancestor when the code history is available.

Nothing is installed or written in the code repositories. The current
implementation still records `Code-Ref` only as a commit trailer; B-068 moves
it to the content.

Operations:

- `mdb log --at code:<sha>`: read-only view of memory at that code version.
- `mdb rollback --to-code <sha>`: creates a new memory commit restoring the
  **entire** memory to the version linked to that code commit. Shared work
  recorded after it is also regressed; the command shows what will be regressed and asks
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
mdb index rebuild|status
```

Read commands that exist today (`context`, `get`, `query`, `search`, `tree`,
`backlinks`, `impact`, `neighbors`, `explain`, `compose`, `context-compose`, `diff`) keep their output contracts but run on the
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
- A download ticket gives access to one commit of one project for 5 minutes,
  without the user token. It never appears in a URL and is refused after a
  restart or after the token is revoked.
- With OAuth on, members also enter `/mcp` by signing in at an external provider
  (`B-083`, DEC-019). They read every project and write with the role
  `mdbind:write:<project>`.
- SaaS concerns (multi-tenancy, billing) are out of scope.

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
- `B-067`: `mdb` client mode: connection and reads (after `B-073`);
- `B-068`: code and memory version synchronization;
- `B-069`: import and export of existing memories;
- `B-070`: progress dashboard and Kanban;
- `B-071`: generated consolidators;
- `B-072`: end-to-end multi-writer acceptance scenario;
- `B-076`: remote Git repository for the memory (before `B-067`);
- `B-077`: per-project write queue and safe retries;
- `B-078`: read-only memory copy on demand (before `B-067`);
- `B-079`: metadata formatting preserved on writes;
- `B-073`: incremental validation for server writes;
- `B-081`: create artifacts in memories with a constitution (before `B-080`);
- `B-080`: `mdb` 2.0: writes through the server;
- `B-083`: OAuth sign-in for the Memory Server;
- `B-084`: create projects from a template through MCP.

Deferred: permanent memory branch identities (`BR-XXX`) and cross-memory
synthesis (`SYN-XXX`) from the replaced plan.
