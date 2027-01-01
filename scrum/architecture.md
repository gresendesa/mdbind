# Architecture - Components, Contracts, and Flows

```yaml
section: project-architecture
schema: schema/architecture-log.schema.json
record_type: architecture-log
status: active
owner: gresendesa
created: "2026-06-09"
last_updated: "2027-01-01"
```

Document status: active
Owner: gresendesa
Creation date: 2026-06-09
Last updated: 2027-01-01

## Purpose

Record relevant changes to components, contracts, and flows.

## Records

### 2027-01-01 - Copy of a whole server

- Status: active
- Owner: gresendesa
- Context: SPR-2027-01-001 (T01) / B-097.
- Change: `platform/backup.py` copies the projects, creators, people, tokens (hashes), remotes, templates of the administrator, and
  options of a server to a folder with `manifest.json` and `data/`, which has the form of a data folder. `check_history`, in
  `git_dulwich.py`, reads every object of a history.
- Contract impact: additive. New command `mdb serve backup create`, format `mdbind-backup` version 1, and new file
  `<data>/server.json`, written by `mdb serve`. The command schema does not change.
- Update (T02): `mdb serve backup check` and `restore`. The restoration checks the data that it wrote, and never replaces data.
- Update (T03): `deploy/backup/` has a container that calls `mdb serve backup` each hour and sends the copy with restic. The server does
  not depend on it. The name of the machine and the path of the copy are fixed, because restic groups the copies by them.
- Update (T04): `<data>/backup/last-success` and `last-failure`, written by who sends the copies and read by the dashboard and by
  `mdb serve backup status`. New option `mdb serve --backup-warning`. The folder does not enter the copy.
- Flow impact: no lock and no pause of the server. The branch is read before the objects. What is not known stays out, with a warning.

### 2026-12-31 - Laws for a project that exists

- Status: active
- Owner: gresendesa
- Context: SPR-2026-45 (T07) / B-099, DEC-028.
- Change: `platform/laws.py` builds the laws of a template for the files of a memory. `laws.preview` shows them, and `laws.adopt`
  writes them; `mdb laws` does the same on the server and in a local folder. `constitution.with_laws` adds the list to the end of a
  constitution, without changing the numbers of its articles.
- Contract impact: additive, in the command schema 1.9, which is not released yet: two commands, and two MCP tools.
- Flow impact: nothing is kept between the two steps. The code is a digest of the files to write, so a change of the constitution,
  of the answers, or of the day asks for a new preview. The adoption is a write as the others: queue, validation, one commit.
- Update (T08): the rules of change read a constitution or a law before the validation, so they take only simple values of the
  metadata, in every form of fence and line break that the parser accepts. New characters that nobody can see are refused there.

### 2026-12-31 - Laws in the dashboard

- Status: active
- Owner: gresendesa
- Context: SPR-2026-45 (T06) / B-099, DEC-028.
- Change: a file `laws/<name>.md` with the section `law.<name>` is shown by the template of the constitution, under its tab, with a
  menu of the laws in the order in which the constitution links them. They leave the page of the documents.
- Contract impact: none. The address of a law is still that of its document, so older links work.
- Flow impact: a memory without a constitution, or without laws, is shown as before.

### 2026-12-31 - Laws on the server

- Status: active
- Owner: gresendesa
- Context: SPR-2026-45 (T05) / B-099, DEC-028.
- Change: `src/mdbind/law_agreement.py` compares the laws with what programs read. `layout_for_laws` gives the layout of a new
  memory the formats of the IDs that its laws say (server and `mdb init`); `disagreements` finds a format or a language that differs.
- Contract impact: command schema 1.9. `template.describe` and `project.preview` have `laws`; the preview has `id_formats`;
  `constitution.laws` in a new project has the laws that change.
- Flow impact: `file.change` asks for `approved_by` in every change of a law and of the list of the laws, and refuses a change that
  makes a law and the layout, or the language and its rule, disagree. What already disagreed does not stop other changes.

### 2026-12-31 - Official language of a memory

- Status: active
- Owner: gresendesa
- Context: SPR-2026-45 (T04) / B-099, DEC-028.
- Change: the field `language` in the metadata of the law marked with `language: true`, or of the constitution when there is none.
- Contract impact: `project.preview` and `project.create` no longer assume English: without `language` the answer is
  `invalid_request`, with `language` in `data.missing`. `template.describe` has `languages`, and counts the language in
  `definitions`; its own `language` is only that of the answer.
- Flow impact: `mdb init` asks for the language before the other questions, and accepts no empty answer in a terminal.

### 2026-12-31 - Laws in the contract of a template

- Status: active
- Owner: gresendesa
- Context: SPR-2026-45 (T02) / B-099, DEC-028.
- Change: `laws.yaml` of a template, read by `constitution.load_laws`, completes the `Contract`. `render` writes the title that
  lists the laws, and `render_laws` one file for each law, beside the constitution. The sections are `law.<name>.art-N`.
- Contract impact: new optional field `laws` in the manifest and in the values of a constitution. `receives` in a law says which
  old placeholders it took. Templates without laws do not change.
  Since T03 the five templates of MdBind have laws.
- Flow impact: `mdb init` and `project.create` write the laws in the same step as the constitution.

### 2026-12-31 - Common page with the map of the files

- Status: active
- Owner: gresendesa
- Context: SPR-2026-44 (T05) / B-095.
- Change: `platform/dashboard_map.py` groups the index of pointers by file and chooses what fits: 600 files and 6,000 links.
  `static/map.js` places and draws the points, without libraries. The data goes inside the page, and enters it only as text.
  Without JavaScript the page has the same links in lists.
- Contract impact: `map` becomes a common page name. A page of an adapter with this name keeps its place. The page accepts
  `?at=ID_OR_PATH` and `?q=SEARCH`.
- Flow impact: No migration of projects.

### 2026-12-31 - Common page with the project as a whole

- Status: active
- Owner: gresendesa
- Context: SPR-2026-44 (T04) / B-096.
- Change: `platform/dashboard_overview.py` makes the numbers of the page. The work is the most common type of record that does
  not hold others. The fields come from the lists of the adapter: `waits_for`, `group_by`, and fields with fixed `values`.
- Contract impact: `overview` becomes a common page name. A page of an adapter with this name keeps its place.
- Flow impact: No migration of projects.

### 2026-12-30 - Common page of what ended

- Status: active
- Owner: gresendesa
- Context: SPR-2026-44 (T03) / B-096.
- Change: `platform/dashboard_finished.py` lists the finished and dropped records of every project whose adapter has a status
  that means "done". The day comes from the history of Git, or else from the record that holds it, such as its sprint.
- Contract impact: `finished` becomes a common page name. A page of an adapter with this name keeps its place.
- Flow impact: No migration of projects.

### 2026-12-30 - Index of what points to each record, in the dashboard

- Status: active
- Owner: gresendesa
- Context: SPR-2026-44 (T01, T02) / B-094.
- Change: `platform/dashboard_pointers.py` reads each text of a commit once and keeps, for every record and document, its
  sources: a metadata field, a link, or an ID in the text. The snapshot of the commit keeps the index. Records that live
  together in one file, such as decisions, are sources and targets of their own. A document that cites most of the records
  of a type is a general list, and is not counted.
- Contract impact: None in the CLI, MCP, or adapters. Pages accept `?from=TYPE` to filter the list.
- Flow impact: The first page of an item after a change makes the index; the others reuse it.

### 2026-12-30 - Helper process for what people and agents write

- Status: active
- Owner: gresendesa
- Context: SPR-2026-43 (T09).
- Change: `platform/sandbox.py` keeps up to two helper processes, started when needed. They read Markdown files and check
  schemas, for validation and for graph reads. At 20 seconds or 1 GB the process ends, and the write is refused.
- Reason: Python cannot stop a regular expression or a parser inside a thread, and the whole server waited.
- Contract impact: new validation errors `schema_not_allowed`, `schema_too_complex`, and `include_too_deep`. Metadata with more
  than 20,000 values or 40 levels, and dates that do not exist, are a `parse_error`. The local `mdb` does not change.

### 2026-12-30 - Files of a memory, changed on the server

- Status: active
- Owner: gresendesa
- Context: SPR-2026-43 (T08) / B-086, DEC-027.
- Change: `platform/file_changes.py` applies a list of actions (write, edit, move, delete, create folder) over the files at
  head, and the service writes them in one commit, with the same queue, retries, and validation as the other writes.
  The rules of the constitution are in `constitution.protected_changes`.
- Contract impact: new commands `file.list`, `file.get`, and `file.change`, and error type `approval_required` (409), in schema
  1.8. New group `mdb file`. A file without links is a warning, only in `file.change`.
- Security: on the server, the `schema` of a section must be a file of the memory, and a `$ref` in a schema is never
  downloaded, also in the local `mdb`. Before, a writer could make the server open an address or a file.
- Flow impact: a deleted record leaves its number in `.mdb/ids.yaml`, so that it is not used again.

### 2026-12-30 - The conversation that creates a project

- Status: active
- Owner: gresendesa
- Context: SPR-2026-43 (T07) / B-084, DEC-025.
- Change: The instructions for the conversation go in the answer of `template.describe` (`conversation`), and
  not only in those of the MCP server, which some clients may not show to the agent. The preview returns `text`, made from
  the files themselves (`constitution.reading_text`): the metadata becomes words or disappears.
- Contract impact: `project.preview` returns `text`; `project.create` returns `dashboard`. The internal
  variables of a template (language, folder, profile) are no longer settings that a caller can give.
- Contract impact: `artifact.create` and `artifact.update` accept `section_order`, the headings of `sections` in the order to
  write the new ones, because some clients sort the keys of an object. New Scrum memories use `created` and
  `last_updated`, as the records of the server do. Memories that exist do not change.
- Contract impact: new Scrum and Kanban memories have the types `DEC` and `EXP` or `LES`, one file each. In the adapter of the
  dashboard, a source of artifacts accepts `also`, with older records of the same kind in one file.
- Flow impact: None for the other commands.

### 2026-12-30 - Who creates projects, and what the creator may do

- Status: active
- Owner: gresendesa
- Context: SPR-2026-43 (T06) / B-084, DEC-026.
- Change: `Caller.may_create` reads the role `mdbind:create-project`. `MemoryStore` keeps the creator in
  `<project>.git/mdbind-creator.json`, written before the project appears. `MemoryServer._may_write`
  accepts the role of the project or its creator, by the ID of the member. `ProjectCreator` checks the role
  and the limit in the preview and again in the creation.
- Contract impact: The four server commands are also MCP tools (the conversation is T07). `may_create` in
  `template.list`. New option `--member-projects` and commands `mdb serve creator list` and `remove`.
- Flow impact: a write reads one small file more, only when the role of the project is missing.

### 2026-12-30 - Projects created on the server from a template

- Status: active
- Owner: gresendesa
- Context: SPR-2026-43 (T05) / B-084.
- Change: `platform/projects.py` (new) lists and describes templates, builds the preview, and creates.
  Nothing is stored between the two steps: the code is an HMAC of the files, the project, and the
  email of the author, with a key of the process. `MemoryStore.create_project` now builds the
  repository in `<data>/tmp` and renames it when complete, so two creations cannot mix and
  nobody sees half a project. Templates run in the sandbox of Jinja, also in `mdb init`.
- Contract impact: Command schema 1.8 (not released yet), additive: `server_commands` in `/v1/schema`
  (`template.list`, `template.describe`, `project.preview`, `project.create`) and the error
  `preview_required` (409). New routes `/v1/templates` and `/v1/project-previews`; `POST /v1/projects`
  accepts `template`, and without it works as before. Trailers `Mdb-Template` and `Mdb-Content` in
  the first commit. New optional folder `<data>/templates`.
- Flow impact: previews and creations run one at a time. The whole memory is validated before the
  first commit.

### 2026-12-30 - Contract of the constitution

- `src/mdbind/constitution.py` reads the `constitution.yaml` of a template (what must be defined),
  checks the values of the person, and writes the text in articles. Contract version 1.
- The text is built by code, and not by Jinja: a value is never read as a template.
- Each article is a section (`constitution.art-N`) with `change`: free, process, or never. B-086 will
  enforce it.
- The five templates have a contract and a `manual.md`; `CONSTITUTION.md.j2` no longer exists.
- Used by `mdb pack` and `mdb init`; the Memory Server will use the same functions (S43-T05).

### 2026-12-29 - Limits of the dashboard

- Status: active
- Owner: gresendesa
- Context: SPR-2026-42 (S42-T06) / B-070.
- Change: limits for texts, metadata, and records; one reading of a project at a time; 4 threads
  of its own. `git_dulwich.py` compares folders by itself and keeps the last 16 in memory,
  with the same result as dulwich (tested over random trees).
- Contract impact: In an adapter, `where` accepts `meaning`; `meaning: null` selects the
  records with no known status.
- Flow impact: None for `/v1` and `/mcp`: the same answers as 1.3.0.

### 2026-12-29 - Sign-in and sessions of the dashboard

- Status: active
- Owner: gresendesa
- Context: SPR-2026-42 (S42-T05) / B-070.
- Change: `platform/dashboard_session.py` (new): sessions in memory, by the hash of a random
  value, and the visit to the provider, kept in a signed cookie of 10 minutes.
  `OAuthVerifier.sign_in` exchanges the code and checks the ID token with the keys of B-083 and
  the client of the dashboard as audience. New option `--dashboard-client-id`.
- Contract impact: In team mode, the pages exist and need a session. New routes `/signin`,
  `/signin/token`, `/signin/account`, `/signin/callback`, and `/signout`. A session does not
  open `/v1` or `/mcp`, and their credentials do not open the dashboard without the form.
- Flow impact: Each request asks whether the member or the token is active. POST requests must
  come from the same site (`Origin`). The start of the sign-in with an account is a link (GET),
  because browsers apply `form-action` also to the redirects of the provider; it only sets
  the cookie of the visit.

### 2026-12-29 - Pages of the dashboard, and templates with an adapter

- Status: active
- Owner: gresendesa
- Context: SPR-2026-42 (S42-T04) / B-070.
- Change: `platform/dashboard_text.py` (words in English and Portuguese, safe Markdown),
  `dashboard_pages.py` (pages, over `ReadOnlyMemory`, which has no way to write),
  `dashboard_web.py` (GET routes and security headers), and `platform/dashboard/` (Jinja2
  templates, one style file, one script, and the fonts, under the SIL Open Font License).
  The Scrum and Kanban templates (0.2.0) bring an adapter and a layout. In Kanban, each card is
  a file in `cards/`, and `BOARD.md` only explains the format. The unused boundary
  `platform/web.py` (`WebApplication`) was removed.
- Contract impact: New routes `/`, `/p/...`, and `/_dashboard/...`, only in local mode until the
  sign-in exists (S42-T05); `/v1` and `/mcp` do not change. The adapter, still a preview,
  gained: `show` in a page and in a timeline, `rows` in a list, `label` in a source of rows, and
  the order by `meaning`. `mdb validate` accepts, without a link from the constitution, the
  artifacts that `.mdb/memory.yaml` declares, as the server already did.
- Flow impact: Local mode has no sign-in, so the dashboard answers only to loopback names and
  to that of `--public-url`; this stops another site that points its name to this machine.

### 2026-12-29 - Data of the dashboard

- Status: active
- Owner: gresendesa
- Context: SPR-2026-42 (S42-T03) / B-070.
- Change: `platform/dashboard_data.py` (new), which only reads. `Snapshot` holds the records of
  one commit, so the numbers of a page agree. `HistoryCache` walks the first parents and keeps,
  in memory, what each commit did to each artifact. `BlockReader` joins them with an adapter
  and gives the data of each block. It does not use the SQLite projection.
- Contract impact: None outside the adapter, still a preview: a source of artifacts may say
  which fields name a record (`title`).
- Flow impact: commit -> snapshot and history -> blocks -> pages (S42-T04). A history longer than
  5,000 commits starts from the state before the oldest one read.

### 2026-12-29 - Contract of the dashboard adapter, and IDs with several numbers

- Status: active (the contract is a preview)
- Owner: gresendesa
- Context: SPR-2026-42 (S42-T02) / B-070, DEC-021 and DEC-023.
- Change: `platform/dashboard_adapter.py` (new) checks and reads the adapter, a YAML
  description without code: statuses with a meaning, sources of data, and pages made of
  blocks. A page with a problem does not stop the others. `template_packages.py` takes the
  folder `dashboard` of a template to the project. `platform/identity.py` is now the only
  place with the pattern of the artifact IDs.
- Contract impact: Command schema 1.7, additive: IDs such as `SPR-2026-41`, and `{year}` in
  `id_format`. An `id_format` whose IDs no command would accept is now refused with
  `invalid_request`. New optional field `dashboard` in the manifest, and options `--template`
  and `--constitution` in `mdb import`, whose JSON has the new list `notes`. Optional
  `planned_end` in the schema of a sprint.
- Flow impact: template -> `mdb init` -> `<memory>/.mdb/` -> `mdb import` -> server. The
  projection has version 2 and is rebuilt in the first read.

### 2026-12-29 - OAuth sign-in at `/mcp`

- Status: active
- Owner: gresendesa
- Context: SPR-2026-41 / B-083, DEC-019.
- Change: `platform/members.py` (new) keeps the member list, `members.yaml`.
  `platform/oauth.py` (new) checks the tokens of the provider, with its public keys in a
  cache and its own few threads for the calls to it. `MemoryServer.authenticate_mcp`
  chooses the check from the form of the credential: `mdb_` or not.
  `MemoryServer.run_command` refuses a write without the role before the write queue.
- Contract impact: Additive. New options and commands of `mdb serve`, and two public
  routes under `/.well-known/`, only with OAuth on. The command schema stays at 1.6.
  The `server` extra names PyJWT.
- Flow impact: request at `/mcp` -> signature and claims -> member by issuer and `sub`
  (first sign-in: by verified email) -> role of the project, for writes -> queue.

### 2026-12-27 - Every read of `mdb` runs on the Memory Server

- Status: active
- Owner: gresendesa
- Context: SPR-2026-40 / B-067, DEC-017. Six read commands still needed local files.
- Change: The logic of `search`, `neighbors`, `explain`, and `diff` moved from
  `cli.py` to `graph_queries.py`, shared with the server. The composer receives
  functions to read lines and to write URIs, so the server reads the text from Git
  and never writes its own paths. `resolve_revision` accepts `REF~N` and short
  commits, only for `memory.diff`.
- Contract impact: Command schema 1.6, additive: `memory.compose`,
  `memory.neighbors`, `memory.explain`, `memory.diff`, and `single_predicate` in
  `memory.query`. `mdb` needs a server with 1.6 or later. `--root` of `search` and
  `diff` is optional when a server is configured. `neighbors` and `explain` have a
  fixed order.
- Flow impact: `explain` and `compose` have limits on work, not only on the size of
  the answer; over them the answer is `result_too_large`.

### 2026-12-27 - `mdb` reads from a Memory Server

- Status: active
- Owner: gresendesa
- Context: SPR-2026-39 / B-067, DEC-015. `mdb` could only read local files.
- Change: `remote_client.py` (new, standard library only, loaded on demand):
  configuration, tokens, and HTTP client. The read commands of `cli.py` choose
  the source of the data and share the output code. `memory.get` reads one file
  from Git, without the section graph.
- Contract impact: Command schema 1.5, additive: `memory.get`, `titles` in
  `memory.tree`, `dates` in `memory.query`, `depth` up to 1000, and the error
  `result_too_large` (HTTP 422). New files `.mdb/remote.yaml` and
  `~/.config/mdbind/credentials.yaml`. `get` and `metadata get` gain `--root`.
  Without a configured server, the 1.x output does not change.
- Flow impact: `--root` is always local; commands without a server version stop
  with an error. `memory.tree` stops at 2,000,000 characters or 100 levels.
  Links to folders outside the memory no longer show the data directory.

### 2026-12-27 - Artifacts need no link from the constitution on the server

- Status: active
- Owner: gresendesa
- Context: SPR-2026-38 / B-081. In a memory with a `CONSTITUTION.md`, every new
  artifact was refused as an unreachable file.
- Change: Server validation reads the artifact types of `.mdb/memory.yaml` and
  passes the artifact files to the conformity check as extra starting points
  (`extra_roots` of `_validation_report`).
- Contract impact: None in schemas. The server accepts writes that it refused
  before. `mdb validate` does not change, so it still reports artifacts without
  a link on an exported or downloaded copy, until B-071.
- Flow impact: What an artifact links is also reachable. Every other file still
  needs a path from the constitution.

### 2026-12-27 - Parsed files reused by validation and graph reads

- Status: active
- Owner: gresendesa
- Context: SPR-2026-37 / B-073. Every write parsed the whole memory again.
- Change: `platform/parsed_files.py` (new): cache in memory of the sections of a
  file, limited to 64 MB, one per `MemoryCommandService`. The key is the file
  content, its path in the memory, and the directory of the checkouts. Schema
  documents are checked once per content. The conformity check groups sections
  by file (`_reachable_files` in `cli.py`).
- Contract impact: None. `index_repository` gains the optional argument
  `parsed_files`; the 1.x commands do not use it.
- Flow impact: Every rule still runs on the whole candidate memory; only parsing
  is skipped. Nothing new is stored on the server disk.

### 2026-12-26 - Read-only memory copy on demand

- Status: active
- Owner: gresendesa
- Context: SPR-2026-36 / B-078. Agents needed the memory as plain files and a
  way to verify what a write changed.
- Change: `platform/snapshots.py` (new): deterministic archive of a commit,
  cache in memory, signed tickets. `authenticate` returns a `Caller` (author
  and token ID), and `MemoryServer.run_command` receives it with the request.
  The Git port gains `read_files` and `check_portable_tree`.
- Contract impact: Command schema 1.4 (additive): read `memory.snapshot`, and
  optional `return_diff` on mutating commands (`data.diff`,
  `data.diff_truncated`). New route
  `GET /v1/projects/{project}/snapshots/{commit}` with the header
  `X-Mdb-Ticket`; new option `mdb serve --public-url`.
- Flow impact: `memory.snapshot` -> archive built in one of two reserved
  threads -> ticket -> download outside MCP -> signature, expiry, project,
  commit, and token revocation checked. Nothing is written to the server disk.

### 2026-12-26 - Remote Git repository of the memory

- Status: active
- Owner: gresendesa
- Context: SPR-2026-35 / B-076 (DEC-012, DEC-013).
- Change: `platform/remote.py` and `platform/remote_sync.py` (new);
  `clone_memory` in `platform/migration.py`; the server starts and stops the
  synchronization with the application.
- Contract impact: Command schema 1.3 also adds the read `memory.sync_status`.
  New commands `mdb serve remote set|status|remove|clone`.
- Flow impact: Local commit -> response to the client -> background push, only
  when the remote commit is an ancestor. Divergence stops the push.

### 2026-12-26 - Metadata edited by line

- Status: active
- Owner: gresendesa
- Context: SPR-2026-35 / B-079. Each write reformatted the metadata block.
- Change: `rewrite_metadata_text` replaces only the lines of changed keys and
  falls back to rewriting the block.
- Contract impact: None in schemas. `mdb metadata` output files keep their
  formatting; values that would break the block are refused.
- Flow impact: The new metadata is read back and compared before it is used.

### 2026-12-26 - Write queue per project and safe retries

- Status: active
- Owner: gresendesa
- Context: SPR-2026-35 / B-077. Simultaneous writes repeated the full
  validation, and a client retry could write twice.
- Change: `platform/write_queue.py` and `platform/request_ids.py` (new);
  `MemoryServer.run_command` is the single entry for HTTP and MCP commands;
  the Git port gains `commits_since` and `changed_paths`.
- Contract impact: Command schema 1.3 (additive): optional `request_id` on
  mutating commands, error types `queue_full` (503) and `request_id_reused`
  (422), `data.replayed`. New commit trailers `Mdb-Request` and
  `Mdb-Request-Digest`. A `code_ref` ending in a newline is now
  `invalid_request`.
- Flow impact: Write -> parameter check -> project queue -> `request_id`
  lookup -> mutation loop. The compare-and-swap still protects against other
  processes.

### 2026-12-26 - Target design: Git as infrastructure, remote memory repository

- Status: active (design approved in DEC-012; B-076 implemented, B-068 planned)
- Owner: gresendesa
- Context: The PO confirmed that the memory is its Markdown content and Git is
  only the infrastructure that stores, versions, and transports it.
- Change: Planned: one dedicated remote Git repository per project memory on
  any provider, pushed only by the back-end (B-076); links to code recorded
  as memory content instead of trailers, hooks, or submodules (B-068).
- Contract impact: None yet. `Code-Ref` stays a commit trailer until B-068
  moves it to the content; it is then no longer a provenance source.
- Flow impact: Planned: the mutation flow gains an asynchronous push after the
  local commit. Divergence stops the push and is reported.

### 2026-11-19 - Memory Server for agents: MCP, graph reads, import/export

- Status: active
- Owner: gresendesa
- Context: SPR-2026-34 / B-066, B-069, B-075 (DEC-011).
- Change:
  - `src/mdbind/graph_queries.py` (new): JSON builders of `context`,
    `query`, `tree`, `backlinks`, `impact` extracted from `cli.py`; the CLI
    and the server share them. `compile_query` takes a `path_of` hook so the
    server matches `path` on repository-relative paths.
  - `platform/graph_reads.py` (new): `GraphCache` (section graph of a commit
    from a checkout in `<data>/tmp`, LRU per `(repository, commit)`) and
    `run_graph_read` (URI resolution, relative payloads).
  - `platform/auth.py` (new): `authenticate(headers, ...)` and
    `parse_identity`, used by `/v1` and `/mcp`.
  - `platform/mcp_adapter.py` (new): `McpAdapter` (low-level MCP server,
    stateless streamable HTTP session manager, `/mcp` ASGI endpoint with
    HTTP-level authentication, tools from `COMMANDS` + `project_list`).
  - `platform/migration.py` (new): `import_memory` (first-parent replay)
    and `export_memory`; CLI `mdb import`, `mdb export`.
  - `platform/server.py`: mounts `/mcp` (when the SDK is installed and
    `ServerConfig.mcp` is true) and runs the MCP session manager in the app
    lifespan; `GET /v1/health` adds `mcp`.
  - `src/mdbind/__init__.py`: version read from the distribution metadata.
- Contract impact: Command schema 1.2 (additive graph reads). New transport
  contract `/mcp` (MCP streamable HTTP; tool = command with `.` -> `_`;
  result = envelope as text + `structuredContent`; `isError` when
  `ok` is false). New CLI commands `mdb import`, `mdb export`. The `server`
  extra adds `mcp>=2.3,<3`. No 1.x CLI output change (characterization
  golden file).
- Flow impact: MCP request -> HTTP-level authentication (team: bearer token,
  401/403) -> SDK JSON-RPC -> tool handler re-binds the author -> command
  service in a worker thread -> envelope. Graph read -> resolve commit ->
  cached graph or checkout+index -> 1.x builder -> strip checkout prefix.
  Import -> walk first-parent chain -> copy changed subtrees as commits ->
  layout commit -> set `main` -> rename into `projects/`.

### 2026-11-17 - Memory Server process: HTTP/JSON API, tokens, projection

- Status: active
- Owner: gresendesa
- Context: SPR-2026-33 / B-065 turned the command core into a running
  self-hosted server (DEC-010).
- Change: New components under `src/mdbind/platform/`:
  - `server.py`: `MemoryServer` (Starlette app), `ServerConfig`,
    `check_config` (startup refusals), `STATUS_BY_ERROR`.
  - `tokens.py`: `TokenStore` with hashed tokens, create/list/revoke/check.
  - `projection_sqlite.py`: `SqliteProjection` (implements the `Projection`
    port: `rebuild`, `status`, `locate`, plus `sync`, `refresh`,
    `list_artifacts`, `search`) and `ProjectionRegistry`.
  `service.py` dispatches projection commands and refreshes the projection
  after each accepted commit; `validation.py` accepts a `work_dir` so the
  server keeps validation checkouts inside `<data>/tmp`. CLI groups
  `mdb serve`, `mdb serve token`, `mdb index` (lazy imports).
- Contract impact: Command schema 1.1 (additive: `artifact.list`,
  `memory.search`, error types `unauthorized`, `forbidden`,
  `project_exists`, `payload_too_large`, `internal_error`). New HTTP contract
  under `/v1`: `GET health`, `GET schema`, `GET|POST projects`,
  `POST projects/{project}/commands/{command}`. Status mapping: ok 200,
  invalid_request 400, unauthorized 401, forbidden 403, not_found and
  unknown_command 404, conflict and project_exists 409, payload_too_large
  413, validation_failed 422, internal_error 500, ref_locked and
  retry_exhausted 503 (`Retry-After: 1`). New optional extra
  `mdbind[server]`. No `mdb` 1.x contract change.
- Flow impact: Request -> authenticate (team: bearer token; local:
  `X-Mdb-Author` or server identity) -> bounded JSON body -> command service
  in a worker thread -> envelope + mapped status. After a successful CAS the
  service refreshes the project projection (best effort); projection reads
  first sync the projection to head (tree diff or full rebuild).
- Data layout: `<data>/projects/<id>.git` (authority),
  `<data>/projections/<id>.sqlite` (disposable), `<data>/tokens.yaml`,
  `<data>/tmp/` (transient validation checkouts).

### 2026-11-17 - Memory Server core: Git storage and command service

- Status: active
- Owner: gresendesa
- Context: DEC-007 moved project memory to a server-owned Markdown + Git
  repository. SPR-2026-32 delivered the core every transport will call.
- Change: New components under `src/mdbind/platform/`:
  - `git.py`: storage port with signatures, trailers, history, typed errors.
  - `git_dulwich.py`: dulwich adapter for bare repositories; CAS ref updates
    with lock retry; concurrency-safe object writes.
  - `store.py`: `MemoryStore`, one bare repository per project at
    `<data>/projects/<id>.git`, layout in `.mdb/memory.yaml`.
  - `schema.py`: command schema 1.0 (single source for HTTP and MCP).
  - `commands.py`: request and result envelope (author, code ref, attempts,
    conflicts, typed error, data).
  - `markdown_doc.py`: level-2 section model used for edits and conflicts.
  - `validation.py`: candidate-tree validation with the no-new-errors policy.
  - `service.py`: `MemoryCommandService` with `artifact.create|get|update|
    transition|record_execution`.
  `metadata.py` gained `read_metadata_text` and `rewrite_metadata_text`;
  `schema_validation.py` parses each schema document once per content.
- Contract impact: New internal contracts only; no `mdb` 1.x CLI change. The
  command schema is versioned (`COMMAND_SCHEMA_VERSION = "1.0"`). Commit
  trailers `Mdb-Command`, `Mdb-Artifact`, `Code-Ref` are part of the memory
  provenance contract.
- Flow impact: Mutation flow = resolve head -> conflict check against
  `base_commit` -> build files -> validate -> commit -> CAS -> reapply on
  head movement.

### 2026-07-30 - Directive ownership across unbound nested headings

- Status: active
- Owner: gresendesa
- Context: Directive binding stopped at the first nested heading, so
  dependencies documented under ordinary subsections such as
  `## Dependencies` rendered as links but never became graph edges.
- Change: Markdown parsing now binds section metadata first and directives in a
  second pass. Directives under unbound nested headings belong to the nearest
  enclosing bound section, while the complete ranges of independently bound
  descendants are excluded from their ancestors. The persistent index cache
  version is now 2 so cached directive ownership is rebuilt.
- Contract impact: This fixes the documented graph semantics without changing
  directive syntax or graph output shapes. Existing directives in direct
  section content retain their behavior; previously decorative directives
  under unbound headings now create edges and participate in validation.
- Flow impact: Parser output feeds the corrected directive set to indexing,
  validation, backlinks, context, tree, impact, diff, cache, and composition.

### 2026-06-09 - CLI JSON serialization normalization

- Status: active
- Owner: gresendesa
- Context: `mdb context --json` failed when YAML metadata contained values parsed
  by PyYAML as `date` objects.
- Change: `src/mdbind/cli.py` now routes CLI JSON output through `_json_dumps`,
  which keeps `ensure_ascii=False` as the default and serializes non-JSON-native
  values with `default=str`.
- Contract impact: No output shape change. YAML date metadata is emitted as a
  JSON string, for example `"created_at": "2026-06-08"`.
- Flow impact: CLI JSON rendering is more tolerant of YAML metadata values while
  preserving existing command schemas.

### 2026-06-11 - Query structural pseudo-fields and regex predicates

- Status: active
- Owner: gresendesa
- Context: `mdb query` needed to filter sections by structural attributes such
  as section ID, file path, and heading without relying on helper metadata tags.
- Change: `src/mdbind/cli.py` now evaluates query predicates against the full
  `ParsedSection` so `section`, `id`, `path`, `file`, and `heading` can be used
  as pseudo-fields.
- Contract impact: Additive query-language change. JSON output shape remains
  `{"expression": "...", "results": [{"uri": "...", "metadata": {}}]}`.
- Flow impact: Query matching can combine metadata predicates, structural
  pseudo-fields, boolean operators, and regex predicates with `key~=/regex/`.

### 2026-06-11 - Diff historical parser path normalization

- Status: active
- Owner: gresendesa
- Context: `mdb diff --json` failed when historical Markdown content from Git
  was parsed with a `Path` object as `file_path`.
- Change: The historical graph builder now passes `str(abs_path)` to
  `parse_text`.
- Contract impact: No output shape change. The fix preserves the existing
  structural diff JSON schema.
- Flow impact: Historical Markdown parsing in `mdb diff` now matches the normal
  parser contract used by `parse_file`.

### 2026-06-12 - Structured metadata command family

- Status: active
- Owner: gresendesa
- Context: Agents and users need to read and edit structured YAML section
  metadata without touching Markdown body content or directives.
- Change: Added `src/mdbind/metadata.py` with helpers to locate the direct YAML
  fence containing a matching `section`, read dotted metadata paths, update
  JSON values, unset metadata keys, and rewrite only the YAML fence content.
  Added the `mdb metadata` Typer subcommand family in `src/mdbind/cli.py`.
- Contract impact: Additive CLI contract. New commands are
  `mdb metadata get <URI> [path]`, `mdb metadata update <URI> <path>
  <json-value>`, and `mdb metadata unset <URI> <path>`. JSON output for `get`
  is `{"uri": "...", "path": "...", "value": ...}`. JSON output for write
  commands is `{"uri": "...", "path": "...", "metadata": {...}}`.
- Flow impact: Metadata write operations parse the selected Markdown file,
  locate the structured YAML block by section id, mutate only that block, and
  persist the result as YAML. The `section` key is read-only through write
  commands.

### 2026-06-12 - Local per-section metadata schema validation

- Status: replaced by 2026-06-13 schema reference resolution invariant
- Owner: gresendesa
- Context: Section metadata is intentionally flexible, but some sections need a
  deterministic contract layer to reduce ambiguity for agents and CI workflows.
- Change: Added `src/mdbind/schema_validation.py` and integrated it into
  `mdb validate`. Sections opt in by declaring `schema` in their structured
  YAML metadata. The schema reference is resolved relative to the repository
  root, with `scrum/schema/` as the documented convention. JSON Schema is the
  normative schema language, and YAML schema files are accepted when they encode
  a JSON Schema object.
- Contract impact: Additive validation contract. Existing sections without
  `schema` keep current validation behavior. `mdb validate --json` preserves
  `type`, `uri`, and `detail` while adding schema-specific fields `schema`,
  `schema_path`, and `path` for schema errors. Web URI schemas return
  `schema_unsupported_uri` in this sprint.
- Flow impact: `mdb validate` builds the graph, performs existing structural
  checks, then validates only sections that declare `schema`.

### 2026-06-13 - Schema reference resolution invariant

- Status: active
- Owner: gresendesa
- Context: Schema validation had two documented bases: repository root in
  `--root` mode and selected file parent in `--file` mode. The PO selected a
  single invariant to avoid command-dependent meaning for the same section
  metadata.
- Change: `src/mdbind/schema_validation.py` now resolves each local `schema`
  reference from `Path(section.file_path).parent`, regardless of whether
  validation was started with `--root` or `--file`.
- Contract impact: `schema` is always relative to the Markdown file containing
  the section that declares it. `mdb validate` does not take a global schema
  directory for ordinary relative paths. Centralized schema folders must be
  referenced explicitly with normal relative paths.
- Flow impact: Repository validation can validate sections in different
  directories against different local schema folders without changing the CLI
  invocation.

### 2026-06-12 - File-scoped validation mode

- Status: active
- Owner: gresendesa
- Context: Manual editing workflows need to validate one Markdown file without
  recursively validating unrelated repository files or test fixtures.
- Change: `mdb validate` now accepts `--file <path.md>` as an isolated
  validation mode. `--root` remains the recursive integrated repository mode,
  and using both options together is rejected.
- Contract impact: Additive CLI contract. JSON output keeps the same
  `errors`, `warnings`, and `summary` shape. Schema references follow the
  active file-relative schema resolution invariant.
- Flow impact: File mode parses the selected file, builds an in-memory graph
  only from its sections, and runs the same structural and schema checks used
  by root mode. Cross-file refs/includes may be reported as broken because no
  external graph context is loaded.

### 2026-06-13 - Schema-backed project memory normalization

- Status: active
- Owner: gresendesa
- Context: Project memory should dogfood MDBind's own section metadata, schema
  validation, and graph directive capabilities.
- Change: Added local memory schemas under `scrum/schema/` and normalized the
  active/recent backlog and sprint records plus root governance logs as
  section-backed records with file-relative `schema` references. Added
  intentional `@include` and `@ref` links between sprint scope, backlog items,
  decisions, architecture, and experience memory.
- Contract impact: No public CLI contract change. Project memory now has a
  stronger internal contract and can be validated with `mdb validate --root
  scrum`.
- Flow impact: Agents can traverse relevant project-memory connections through
  MDBind graph commands instead of relying only on file names and prose.
