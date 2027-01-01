<div align="center">

# MdBind

**Shared project memory for people and AI agents, in plain Markdown and Git.**

Transform your Markdown files into a navigable knowledge graph —  
without databases, embeddings, or proprietary formats.

[![Python](https://img.shields.io/badge/python-3.11%2B-blue?logo=python&logoColor=white)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/tests-696%20passing-brightgreen?logo=pytest&logoColor=white)](#development)
[![Version](https://img.shields.io/badge/version-1.8.0-informational)](#installation)
[![License](https://img.shields.io/badge/License-Apache_2.0-lightgreen.svg)](https://opensource.org/licenses/Apache-2.0)
[![PyPI](https://img.shields.io/pypi/v/mdbind?logo=pypi&logoColor=white&color=orange)](https://pypi.org/project/mdbind/)

</div>

---

```bash
# Install
pipx install mdbind

# Validate your docs folder
mdb validate --root docs/

# Get a section by URI
mdb get docs/intro.md#intro --json
```

---

## What is MdBind?

MdBind turns Markdown files into a **directed knowledge graph** where every section is an addressable node with stable identity, metadata, and explicit relationships.

Your files stay **plain text, Git-friendly, and human-readable** — but gain:

- Graph traversal and dependency resolution
- Stable URIs that survive reorganization
- Structured metadata queries
- AI-oriented context retrieval with bounded token consumption

---

## Why not embeddings?

| Approach | Inspectable | Versionable | Deterministic | Human-readable |
|---|:---:|:---:|:---:|:---:|
| Vector databases | ✗ | ✗ | ✗ | ✗ |
| Proprietary stores | ✗ | partial | partial | ✗ |
| **MdBind** | ✓ | ✓ | ✓ | ✓ |

Every node, every edge, every relationship is visible in the source file. What an agent reads, a human can audit.

---

## Installation

To run `mdbind` globally as a standalone CLI tool without polluting your system Python packages, use [pipx](https://github.com/pypa/pipx):

```bash
# Install the stable version from PyPI
pipx install mdbind

# Or install the latest development version directly from GitHub
pipx install git+https://github.com/gresendesa/mdbind.git
```

---

## Quick start

To start using `mdbind` in your project:

```bash
# 1. Point it at your docs folder
mdb validate --root docs/

# 2. Query the graph
mdb get docs/auth.md#auth --json
```

---

## See it in action

```bash
# Navigate the dependency tree
$ mdb tree docs/auth.md#auth --root docs/

auth  [docs/auth.md]
├── jwt          [include]  docs/security.md#jwt
└── permissions  [ref]      docs/users.md#permissions

# Compose a unified document by expanding all @include directives
$ mdb compose docs/auth.md#auth --root docs/ --depth 2

# Find everything that depends on a node (reverse BFS)
$ mdb impact docs/auth.md#auth --root docs/ --json

# Boolean metadata query
$ mdb query "tag:api AND NOT status=obsolete" --root docs/ --json

# Bounded context for LLM consumption
$ mdb context-compose docs/auth.md#auth --root docs/ --depth 2 --token-limit 2000 --json
```

---

## Syntax

### Declaring a section

A section is a Markdown heading followed immediately by a YAML block with a `section:` field:

````markdown
## Authentication

```yaml
section: auth
title: Authentication
type: domain
owner: security-team
tags: [auth, core]
```

Authentication is responsible for user identity.

[@include: JWT handling](security.md#jwt)

See also: [@ref: permissions model](users.md#permissions)
````

- The YAML block must be the **first element** after the heading
- `section:` is mandatory and must be **unique per repository**
- Any additional fields are preserved as queryable metadata

### Optional schema validation

A section can opt into deterministic metadata validation by adding a `schema`
field to its YAML block. The schema reference is local-first and resolved
relative to the Markdown file that contains the section. A colocated
`schema/` directory is the recommended default; centralized schema directories
can still be referenced with normal relative paths.

````markdown
## Authentication

```yaml
section: auth
schema: schema/domain.schema.json
status: active
owner:
  team: security
```
````

Schemas are JSON Schema documents. They may be stored as `.json`, or as YAML
when the YAML file encodes the same JSON Schema object. Validation is
per-section only: there is no global repository schema, and sections without
`schema` keep the existing free-form metadata behavior.

### Directives (graph edges)

```markdown
[@include: label](path/to/file.md#section-id)   <!-- expands inline during compose -->
[@ref: label](path/to/file.md#section-id)        <!-- records dependency, no expansion -->
```

Directives are standard Markdown links — they render correctly in any Markdown viewer.

A directive may appear under an ordinary nested heading such as
`## Dependencies`. When that heading has no `section` metadata of its own, the
directive belongs to the nearest enclosing MdBind section. A nested heading
that declares its own section owns its directives independently.

```
auth
├── jwt          [include]
└── permissions  [ref]
```

---

## Commands

### Quick reference

[Mind map of all commands](docs/cli-map/cli-map.svg), drawn from
[`cli-map.yaml`](docs/cli-map/cli-map.yaml), which agents can read. After changing
a command, edit the YAML and run `python docs/cli-map/render.py`.

| Command | Description |
|---|---|
| `mdb get <URI>` | Extract a section with full documentary fidelity |
| `mdb tree <URI>` | Visual dependency hierarchy |
| `mdb compose <URI>` | Materialize a unified document (expands `@include`) |
| `mdb validate` | Check integrity: broken refs, cycles, duplicate IDs, local section schemas, and template minimum conformity |
| `mdb context <URI>` | Metadata + immediate 1-hop neighborhood |
| `mdb metadata get/update/unset <URI>` | Read or edit structured YAML metadata |
| `mdb backlinks <URI>` | All sections that reference this URI |
| `mdb search <predicate>` | Search sections by metadata |
| `mdb impact <URI>` | All nodes that depend on this URI (reverse BFS) |
| `mdb neighbors <URI>` | All nodes reachable within N hops |
| `mdb explain <URI_A> <URI_B>` | All directed paths between two nodes |
| `mdb diff` | Structural graph diff against a git reference |
| `mdb query <expression>` | Boolean metadata/structure query (`AND`, `OR`, `NOT`) |
| `mdb context-compose <URI>` | Bounded materialization for LLM consumption |
| `mdb pack <dir>` | Pack template scaffolding into deterministic signed zip package |
| `mdb init` | Initialize project workspace/memory from signed zip package |
| `mdb laws` | Show the [laws](docs/constitution.md#a-project-that-exists) that a memory without laws can receive, and write them after an approval |
| `mdb check-session-hook` | Verify agent session rules hook configuration and display secret canary phrase |
| `mdb session-hook` | Command group to inject or remove agent session instruction rules hooks |
| `mdb remote add/show` | Read from a Memory Server instead of local files (preview) |
| `mdb file list/get/put/edit/move/delete/mkdir/apply` | Read and change the files of the memory on a Memory Server |
| `mdb serve` | Run the Memory Server: HTTP/JSON API and MCP endpoint (preview, needs `mdbind[server]`) |
| `mdb serve token create/list/revoke` | Manage team-mode API tokens |
| `mdb serve member add/list/remove` | Manage who may sign in with OAuth |
| `mdb serve creator list/remove` | See who created each project, and end the permission that it gave |
| `mdb index rebuild/status` | Rebuild or inspect a server project's disposable SQLite projection |
| `mdb import` / `mdb export` | Move an in-repo memory (with its Git history) into the server, and back to files |

All commands accept `--json` for machine-readable output.  
All outputs are deterministic and JSON-serializable. All URIs are stable across sessions.

### Selected examples

```bash
# Validate an entire repository
mdb validate --root docs/ --json

# Validate template minimum conformity (checks for CONSTITUTION.md and reachability of all .md files)
mdb validate --root my_template_workspace/

# Validate one Markdown file in isolation
mdb validate --file docs/auth.md --json

# Single-file mode skips ordinary broken-ref errors for refs/includes that
# point to other files; use --root when validating the full project graph.

# Validate section metadata against local per-section schemas
mdb validate --root . --json

# 1-hop neighborhood of a node
mdb context docs/auth.md#auth --root docs/ --json

# Read and edit structured YAML metadata without touching the Markdown body
mdb metadata get docs/auth.md#auth owner.name --json
mdb metadata update docs/auth.md#auth status '"review"' --json
mdb metadata update docs/auth.md#auth owner '{"name":"Alice","team":"security"}' --json
mdb metadata unset docs/auth.md#auth draft_notes --json

# Find all sections tagged api that are not obsolete
mdb query "tag:api AND NOT status=obsolete" --root docs/ --json

# Find backlog-like section IDs with a regex predicate
mdb query "section~=/^backlog\\.item\\.B-\\d{3}$/ AND NOT status=done" --root docs/ --json

# Bounded context for LLM — depth 2, max 2000 tokens
mdb context-compose docs/auth.md#auth --root docs/ --depth 2 --token-limit 2000 --json

# What changed structurally since the last commit?
mdb diff --root docs/ --since HEAD~1 --json

# Pack a template directory (e.g. the default scrum template, or kanban/product/engineering/minimal)
mdb pack templates/default -o scrum_template.zip
mdb pack templates/kanban -o kanban_template.zip

# Initialize a workspace memory using a local template zip
mdb init -t scrum_template.zip -r my_new_project/ --var project_name="My New App" --var owner="Bob"

# Pre-bundled template packages in the repository:
# - templates/default: Full Scrum/Sprint agile memory foundation
# - templates/kanban: Continuous delivery flow-based board, decisions, and lessons learned
# - templates/product: Product-driven pitches and cycle specifications (Shape Up style)
# - templates/engineering: Architecture Decision Records (ADR) and roadmap log
# - templates/minimal: Low-friction, lightweight to-do checklist and changelog

# Initialize a workspace memory using a remote web-based template package (requires --checksum)
mdb init -t https://example.com/templates/scrum.zip -r my_new_project/ --checksum d8f2a...f7c22 --var project_name="My New App" --var owner="Bob"

# Give the constitution of the project, when the template asks for it (docs/constitution.md)
mdb init -t my_template.zip -r my_new_project/ --constitution values.yaml

# Validate using web-based schemas and bypassing local cache
mdb validate --root docs/ --no-cache

# Verify agent instruction hooks and retrieve the secret verification phrase
mdb check-session-hook --root my_new_project/

# Inject a hook into a custom agent instructions file
mdb session-hook inject --root my_new_project/ --file .cursorrules --placement top --secret "apple banana orange grape pear"

# Remove all injected hooks from target files in the workspace
mdb session-hook remove --root my_new_project/
```

> [!NOTE]
> **Workspace Configuration & Rationale:**
> `mdb init` writes project configuration into `.mdb/config.yaml` at the root of the target directory. Keeping configuration at the repository root serves as a marker for `mdbind` tool operations, stores global variables, enables commands to locate the repository root automatically, and utilizes a dedicated `.mdb/` directory to prevent cluttering the root folder while accommodating future local caches (e.g. cached remote schemas and templates in `.mdb/cache/`).

## Memory Server (preview)

MdBind 2.0 moves project memory into a self-hosted server that is the only
writer: each project is a bare Git repository, clients send semantic commands,
and every write becomes a commit authored by the caller. The 1.x CLI above is
unchanged. The server needs an optional extra:

```bash
pip install 'mdbind[server]'
mdb serve --data ~/.mdb-server            # local mode: 127.0.0.1:8765, no auth
```

All routes live under `/v1` and return JSON:

| Route | Purpose |
|---|---|
| `GET /v1/health` | Liveness, version, mode, MCP availability (always public) |
| `GET /v1/schema` | Command schema (version 1.7) |
| `GET /v1/projects`, `POST /v1/projects` | List / create projects (`{"project": "demo"}`) |
| `GET /v1/templates`, `GET /v1/templates/{template}` | What a project can start from, what its constitution must define, and its laws |
| `POST /v1/project-previews` | Constitution and changed laws of a new project, with a code; writes nothing ([docs/constitution.md](docs/constitution.md#a-new-project-on-the-server)) |
| `POST /v1/projects/{project}/commands/{command}` | Run a command; the body holds its parameters |
| `GET /v1/projects/{project}/snapshots/{commit}` | Download prepared by `memory.snapshot` (needs its ticket) |

Commands: `artifact.create`, `artifact.get`, `artifact.update`,
`artifact.transition`, `artifact.record_execution`, `artifact.list`,
`memory.search`, and the graph reads `memory.context`, `memory.query`,
`memory.tree`, `memory.backlinks`, `memory.impact`, `memory.neighbors`,
`memory.explain`, `memory.diff`, and `memory.compose` (same payloads as the 1.x
`--json` commands, with repository-relative URIs such as
`backlog/B-065.md#B-065` or a bare artifact ID, and an optional `at` commit).
`memory.get` returns the exact lines of one section. `memory.compose` also
returns its `warnings`; with `max_chars` it cuts the text and says so in
`truncated`. `memory.diff` needs `since`: a commit of the memory (full or
short), or `main~N`. Reads that grow too much fail with `result_too_large`,
never with a partial answer: a tree or a document over 2,000,000 characters or
100 levels, a document with more than 2,000 includes or 100,000 lines, and an
`explain` with more than 200,000 steps. Ask for fewer levels with `depth`.
The response body is always the command envelope (`ok`,
`new_commit`, `author`, `conflicts`, `error`, `data`); the HTTP status follows
`error.type` (400 invalid, 401/403 auth, 404 not found, 409 conflict, 422
validation, reused `request_id`, or result too large, 503 retry).

Writes to one project run one at a time, in arrival order; reads do not wait.
When 32 writes are already in progress, the server answers `queue_full` and
writes nothing. For safe retries, send a unique `request_id` (8 to 100
characters, such as a UUID) with each write: after a timeout, repeat the same
call and the server returns the original result (`data.replayed: true`)
instead of writing twice. The identifier is stored in the commit, so this also
works after a restart.

```bash
curl -s localhost:8765/v1/projects/demo/commands/artifact.create \
  -H 'Content-Type: application/json' -H 'X-Mdb-Author: Ana <ana@example.com>' \
  -d '{"type": "B", "title": "Login page", "metadata": {"po_priority": 1}}'
curl -s localhost:8765/v1/projects/demo/commands/memory.search \
  -H 'Content-Type: application/json' -d '{"query": "login"}'
```

**Team mode.** Local mode refuses non-loopback addresses. To share a server,
create one token per person and start with `--team`; every request then needs
`Authorization: Bearer <token>`, and the token owner becomes the commit
author (`X-Mdb-Author` is ignored). Tokens are stored hashed and shown once.

```bash
mdb serve token create --data ~/.mdb-server --name Ana --email ana@example.com
mdb serve --data ~/.mdb-server --team --host 0.0.0.0
mdb serve token revoke tok-1a2b3c4d --data ~/.mdb-server   # applies immediately
```

Put a TLS-terminating reverse proxy in front of a team server.

**OAuth sign-in.** People can also connect Claude on the web, Claude Code, and other
MCP clients by signing in with their own account, through a provider such as
Keycloak. Only the people in the member list enter; they read every project, and
write to those for which the provider gives them the role `mdbind:write:<project>`.
With the role `mdbind:create-project` they create projects, and write to those that they created.

```bash
mdb serve member add --data ~/.mdb-server --name Ana --email ana@example.com
mdb serve --data ~/.mdb-server --team --public-url https://memory.example.com \
  --oauth-issuer https://id.example.com/realms/team
```

See the [setup guide](https://github.com/gresendesa/mdbind/blob/main/docs/oauth-setup.md).

**Dashboard (preview).** Open `http://127.0.0.1:8765/` in a browser to follow the
projects: what is in progress, what comes next, what changed, and the constitution. It only
reads; `--no-dashboard` turns it off. With `--team`, people sign in with a token of
`mdb serve token`, or with their account when OAuth is on and `--dashboard-client-id` is given.
Projects made from the Scrum and Kanban templates have their own pages; for an older memory,
use `mdb import ... --template default` (or `kanban`). The others show their documents.
See the [guide to the dashboard](https://github.com/gresendesa/mdbind/blob/main/docs/dashboard.md).

**Backup.** `mdb serve backup create --data ~/.mdb-server --out COPY` copies all the projects, people, and
options while the server works, and `mdb serve backup restore` starts again from it on another machine.
A container does it each hour, encrypted, to S3, and the dashboard warns when the last copy is old.
See the [guide to the backup](https://github.com/gresendesa/mdbind/blob/main/docs/backup.md).

**`mdb` as a client.** Connect a code repository to a project of the server,
and the read commands use it:

```bash
mdb remote add https://memory.example.com --project demo   # asks for the token
mdb remote show                                            # which server, and does it answer?
mdb get B-065                                              # or backlog/B-065.md#B-065
mdb query "status=doing"
```

- `get`, `metadata get`, `context`, `backlinks`, `impact`, `tree`, `neighbors`,
  `explain`, `query`, `search`, `compose`, `context-compose`, and `diff` read from
  the server, with the output of the local commands. Addresses are relative to
  the memory.
- `--root` always means local files. `validate`, `next-id`, `init`, `pack`, and
  `metadata update|unset` stay local.
- `mdb diff` on the server compares versions of the memory, not of your code:
  `HEAD~1` is the commit before the last one of the memory.
- A document over the limit of the server is an error; `context-compose
  --token-limit` still works on it.
- `mdb remote add` writes `.mdb/remote.yaml` (address and project, no secret):
  commit it. It is found from any folder of the Git repository; outside Git, only
  in the current directory. Each person runs `mdb remote add` once to give a
  token.
- The token is typed at a prompt or read from standard input, and stored in
  `~/.config/mdbind/credentials.yaml` (or under `XDG_CONFIG_HOME`), readable only
  by you. It is sent only to its own server (scheme, host, and port), never after
  a redirect, and never over plain HTTP to another machine. To change it, use
  `--new-token`.
- The server sees the links of the whole memory. A local command without
  `--root` sees only the folder of the file, so it can show fewer links.
- `query` on the server refuses expressions that the local command understands
  only in part, such as two conditions without `AND`.

**MCP for coding agents.** The same server exposes `/mcp` (MCP streamable
HTTP). Tools are generated from the command schema (`artifact_create`,
`artifact_get`, `memory_context`, ..., plus `project_list`) and return the
same envelopes as HTTP; a failed command, such as a `conflict`, is a tool
error carrying the typed envelope and the diff. Agents read first, pass the
returned `commit` as `base_commit` when writing, and may pass `code_ref`
(`<repo>@<sha>`). Authentication is the HTTP one, or OAuth. With Claude Code:

```bash
claude mcp add --transport http mdbind http://127.0.0.1:8765/mcp
# team mode:
claude mcp add --transport http mdbind https://memory.example.com/mcp \
  --header "Authorization: Bearer $MDB_TOKEN"
```

**Files.** What an agent can do in the folder of a local memory, it can do on the
server, with `file.list`, `file.get`, and `file.change` (MCP: `file_change`), or with
`mdb file`: create folders, and write, edit, move, and delete files. The changes of
one call enter in one commit, or none does, so a file moves together with the links to it:

```json
{"base_commit": "<commit of the read>", "message": "rename the plan", "changes": [
  {"action": "move", "path": "docs/plan.md", "to": "docs/roadmap.md"},
  {"action": "edit", "path": "backlog.md", "old_text": "docs/plan.md", "new_text": "docs/roadmap.md"}
]}
```

- Replacing or deleting what exists needs the `base_commit` in which it was read. If somebody
  changed the file since then, nothing is written, and the answer is a `conflict` with the difference.
- The history keeps what was deleted. The number of a deleted record is not used again.
- Refused: a change that breaks links or schemas, paths out of the memory, and the files of the server
  in `.mdb/`, except the layout and the description of the dashboard.
- A file that nothing links to is accepted, with a warning.
- Articles of the constitution, and the laws, which change only with an approval: see [docs/constitution.md](docs/constitution.md#changing-it-on-the-server).

On a Memory Server, the `schema` of a section must be a file of the same memory: the server opens no
address of the web, and no other file of its machine.

**Read-only copy.** `memory.snapshot` (MCP: `memory_snapshot`) prepares a
download of the whole memory at one commit: the head, or the commit given in
`at`. The result has a ready-to-run `download_command` (needs `curl` and
`tar`), so the files never pass through the agent's context:

```text
~/.cache/mdbind/demo-1a2b3c4d5e6f/
  SNAPSHOT.json   project, full commit, date of the commit
  memory/         exact files of that commit, read-only
```

The copy never changes by itself, and nothing edited in it returns to the
server. To see what changed between two versions, download both and run
`diff -r` on their `memory/` directories. For a single write, pass
`return_diff: true` and read `data.diff` (up to 20,000 characters;
`data.diff_truncated` tells whether it was cut). The 1.x read commands, such
as `mdb query --root <copy>/memory`, work on the copy.

- The link needs the ticket in the `X-Mdb-Ticket` header. The ticket works for
  5 minutes and for one commit, and stops working if the server restarts or
  the token that asked for it is revoked. Treat it as a temporary password.
- Links use the address of the request. If a proxy changes it, start the server
  with `--public-url https://memory.example.com`.
- File names that differ only in case collide on macOS and Windows.
- An agent may need permission to write in `~/.cache/mdbind`; any directory
  outside the code repository works.

**Remote Git repository.** Publish each project memory to its own repository
on any Git provider, over SSH or HTTPS. Run on the server machine:

```bash
mdb serve remote set --data ~/.mdb-server --project demo \
  --url git@github.com:org/demo-memory.git --ssh-key ~/.ssh/demo_memory
mdb serve remote set --data ~/.mdb-server --project demo \
  --url https://git.example.com/org/demo-memory.git --token-file ~/.demo-token
mdb serve remote status --data ~/.mdb-server --project demo
mdb serve remote clone --data ~/other-server --project demo --url ... # new project from it
mdb serve remote remove --data ~/.mdb-server --project demo
```

Writes commit locally and return; the server pushes in the background and tries
again while the provider is unavailable, also after a restart. Clients read the
state with `memory.sync_status`: `up_to_date`, `pending`, `diverged`, `failed`
or `not_configured`. The server only adds commits: if someone else pushed to
the branch, it stops and reports `diverged`.

- Use an empty, **private** repository, with a credential used only by the
  server and limited to that repository (such as a deploy key with write
  access). On the provider, block pushes by anyone else and force pushes.
- Only the location of the credential is stored, never its content. The token
  file must have mode 600. The SSH host must already be in `known_hosts`.
- To resolve a divergence, move the branch back to the last commit of the
  server on the provider; the server notices and continues.

**Import and export.** Move an existing memory such as `scrum/` into the
server with its history, and back to files at any time:

```bash
mdb import --data ~/.mdb-server --project mdbind --source . --path scrum \
  [--layout layout.yaml] [--template garden.zip] [--constitution CONSTITUTION.md] \
  [--ref main] [--repo-name mdbind]
mdb export --data ~/.mdb-server --project mdbind --out /tmp/scrum-copy [--at SHA] [--include-meta]
```

`mdb import` replays the first-parent history of `--path` (the commits
`git log --first-parent -- PATH` lists), preserving authors, dates, and
messages, and adds `Code-Ref: <repo>@<sha>` and `Mdb-Import: <sha>` trailers
as initial anchors; a final commit adds the `.mdb/` layout (default
`B -> backlog`) and ID counters. The project appears only when the import is
complete, and an existing project is refused. `mdb export` writes the files
of head (or `--at`) to an empty directory, leaving `.mdb/` out unless
`--include-meta`. Uncommitted files are not imported (a warning lists them);
shallow clones and directories with submodules are refused.

`--constitution` adds a constitution that the project keeps outside `--path`: only
its current text, not its history. `--template` adds the dashboard adapter of a
template, and its layout when `--layout` is not given. A memory that already has
its own `.mdb/` files brings them, without these options.

**Artifact IDs.** The `id_format` of a type in `.mdb/memory.yaml` is a prefix and a
number, such as `B-{n:03d}`. It may also have the year, or the year and the month: with
`B-{year}-{month}-{n:03d}` (`B-2027-01-001`) the numbers restart each month. IDs that already
exist never change.

**Projection.** `artifact.list` and `memory.search` read a disposable SQLite
index (`<data>/projections/<project>.sqlite`) that the server keeps in step
with Git. Deleting it is always safe: `mdb index rebuild --data DIR --project
ID` (or the next read) recreates it. Writes validate the whole memory and can
take a few seconds under contention; use a client timeout of at least 30 s.

**Artifacts and the constitution.** Artifacts of the types in
`.mdb/memory.yaml` need no link from `CONSTITUTION.md`; every other file does.
`mdb validate` follows the same rule on a copy that has this file (`mdb export
--include-meta`); without it, artifacts also need a link.

## Context Anchoring

To prevent AI agents (like GitHub Copilot, Cursor, or custom IDE agents) from operating purely on generic pre-trained parametric memory, MdBind implements **Context Anchoring**. 

Context Anchoring works by injecting instruction rules hooks directly into development environment entrypoints (such as `AGENTS.md` or `.github/copilot-instructions.md`). These hooks force the AI agent to load the repository's local non-parametric memory (namely the `CONSTITUTION.md` and Scrum files) before executing any tasks.

### The Alignment Flow

```mermaid
sequenceDiagram
    autonumber
    actor Developer
    participant Agent as AI Agent (IDE/CLI)
    participant Hook as Session Hook (e.g. AGENTS.md)
    participant Memory as Project Memory (CONSTITUTION.md)

    Developer->>Hook: Injects hook (mdb session-hook inject)
    Note over Hook: Registers canary & constitution include
    Agent->>Hook: Starts workspace session & reads instructions
    Hook-->>Agent: Forces context alignment with @include CONSTITUTION.md & canary phrase
    Agent->>Memory: Reads stable URIs, rules, and backlog
    Agent->>Developer: Confirms/challenges using secret canary phrase
```

### Canary Phrase Verification
During initialization or injection, a randomized 5-word secret phrase is stored in the workspace configuration `.mdb/config.yaml` (under the `context_anchoring` key).
1. The injection command writes this canary phrase directly inside the hook boundaries of the instruction files.
2. When the AI agent initializes its session, it reads the instruction file and must locate the canary phrase.
3. The developer can run `mdb check-session-hook` at any time to verify hook health and display the expected canary phrase. If the agent fails to report or acknowledge this phrase, it indicates the agent is not reading the active workspace memory files.

---

## Philosophy

Five principles behind every design decision:

1. **Markdown is the source of truth** — no proprietary formats, no hidden state
2. **Knowledge should be inspectable** — every node, every edge, every relationship is visible in the source
3. **Relationships should be explicit** — `@include` and `@ref` are first-class graph primitives
4. **Stable identifiers are better than headings** — `file.md#id` survives reorganization
5. **AI memory should remain human-readable** — what an agent reads, a human can audit

---

## Examples

See the [examples/](examples/) directory for a complete working knowledge base demonstrating sections, directives, composition, and graph traversal.

---

## Development

```bash
# Install in editable mode
pip install -e .

# Run the full test suite
python -m pytest

# Run a specific module
python -m pytest tests/test_cli_validate.py -v
```

> 358 tests, 0 failures. Server tests need `pip install -e '.[server,test]'`.

---

## License

[Apache License, Version 2.0](https://opensource.org/license/Apache-2.0)
