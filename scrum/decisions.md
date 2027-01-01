# Decisions - Memory and Governance

```yaml
section: project-decisions
schema: schema/decision-log.schema.json
record_type: decision-log
status: active
owner: gresendesa
created: "2026-04-08"
last_updated: "2027-01-01"
```

[@ref: architecture log](architecture.md#project-architecture)

Document status: active
Owner: gresendesa
Creation date: 2026-04-08
Last updated: 2027-01-01

## Purpose

Record the history of decisions about memory architecture and process governance of this workspace.

## Record format

- ID: DEC-XXX
- Date:
- Status: proposed | approved | replaced | obsolete
- Context:
- Decision:
- Impact:
- Files affected:
- Future review:

## History

---

- ID: DEC-030
- Date: 2027-01-01
- Status: approved
- Context: The constitution said that the memory is the folder `scrum/` of the code repository, and was outside that folder (B-098).
- Decision:
  1. The constitution is part of the memory, moves with it, and links its documents. Version 1.3 takes effect with the import.
  2. The project `mdbind` of the Memory Server is the memory. The server is the only writer, and a copy is only for reading.
  3. If the server is not available, the work that needs the memory waits.
  4. The rules about commits of the sprint are about the code. In the memory, each write is a commit of the server.
- Impact: `CONSTITUTION.md` is now `scrum/CONSTITUTION.md`. Its history before the move stays only in the code repository.
- Files affected: `scrum/CONSTITUTION.md`, `scrum/.mdb/memory.yaml`, `scrum/backlog.md`, `scrum/sprint.md`, `AGENTS.md`.
- Future review: with the analysis of the constitution from the practice (B-090).

---

- ID: DEC-029
- Date: 2027-01-01
- Status: approved
- Context: The memories of a server existed only on the disk of its machine (B-097).
- Decision:
  1. `mdb` makes, checks, and restores the copy of a whole server. A container only calls it and sends the result, encrypted, to S3 with
     restic. Whoever uses another storage needs only `mdb`.
  2. A copy is complete or does not exist, and has no credential. What is not known stays out, with a warning.
  3. One copy each hour; 24 hourly, 7 daily, 4 weekly, and 12 monthly stay. The dashboard warns after 6 hours without a good copy.
  4. Each server has its own bucket, user, and password. The administrator profile of AWS only creates them.
  5. A restoration writes only to an empty folder.
- Impact: new commands `mdb serve backup`, `deploy/backup/`, and two additions to the data folder (`server.json` and `backup/`).
- Files affected: `scrum/backlog/B-097.md`, `scrum/architecture.md`, `docs/backup.md`.
- Future review: with the first restoration of real projects (B-098).

---

- ID: DEC-028
- Date: 2026-12-31
- Status: approved
- Context: DEC-022 took the rules of each project out of the templates, and the rules of the method left with them. In a new
  Scrum project the naming of records is only described in the manual; planning and closing a sprint are optional questions,
  while the instructions tell the agent to close it "as the constitution says"; and almost nothing says what an agent must
  update in the memory, and when. The PO noticed it. Also, nothing says in which language new records are written, and a
  project created on the server is in English when nobody chooses.
- Decision:
  1. The constitution keeps what belongs to the project: purpose, powers of people and agents, and limits. The rules of the
     method are complementary laws: files with articles that other records can cite.
  2. The constitution has a title that lists the laws and makes them mandatory. If they disagree, the constitution prevails.
  3. Each template brings its laws written, as a default. When a project is created, the person is asked whether to change
     them; without changes, they enter as they are.
  4. For Scrum: naming of records, definition of done, planning of the sprint, closing of the sprint, and management of the
     memory by agents. Each other template has those that fit its method. Every template has the law of the work sessions,
     which the PO added on the same day: when to change sessions, why, and with which prompt.
  5. Changing a law needs the approval of the person, also after the creation. An immutable constitution does not make the
     laws immutable.
  6. The default laws have only rules of the method. What only some projects need, such as rebuilding containers, stays out.
  7. The official language is asked at the creation, and the agent suggests that of the conversation. On the server, a
     creation without it is refused. It is the language of the files of the template and of all future records, a rule in
     the law about the memory, and a value that programs can read.
  8. IDs, names of fields, and codes of status are not translated. A later change of language is valid from then on; what
     exists is translated only if the person asks.
  9. Projects that exist change only when their person approves: the agent proposes the laws and removes no rule.
  10. Each law is understood alone and does not cite another, so that changing or removing one does not break the others. Only
     the constitution points to the laws. Records, such as items and decisions, may cite any article. This guides the laws of the
     templates and the agent that helps to write new ones; no command refuses a citation.
- Impact: Completes DEC-022: a template brings no rules of the project, but brings those of its method. The contract of the
  constitution, the templates, the creation of projects, and the dashboard change.
- Files affected: `scrum/backlog/B-099.md`.
- Future review: Languages other than English and Brazilian Portuguese.

---

- ID: DEC-027
- Date: 2026-12-30
- Status: approved
- Context: On a local memory, an agent changes anything in the folder: it creates folders, and creates, edits,
  and deletes files. On the server it only creates records and changes their metadata and sections. The trial of
  S43-T07 showed the effect: a decision, a document, or a change of the constitution could not be written.
- Decision: What an agent can do in the folder of a local memory, it can also do on the server, through MCP and
  through `mdb`: create folders, and create, edit, and delete files.
- Impact: Replaces the rule of the specification that clients send semantic commands and never files. The server is
  still the only writer: each change is one commit with its author, and is not lost when two agents write at the same
  time. The PO confirmed one exception: an article of the constitution that never changes (DEC-025) is refused on the
  server. Those with a process ask who approved. B-086 implements it.
- Files affected: `scrum/backlog/B-086.md`, `scrum/memory-server.md`.
- Future review: None.

---

- ID: DEC-026
- Date: 2026-12-30
- Status: approved
- Context: B-084. DEC-019 (item 5) says that a member writes only to the projects for which the provider
  gives the role. The PO approved an exception in the planning of SPR-2026-43.
- Decision:
  1. Creating a project needs the role `mdbind:create-project` at the provider. A role to write does not
     include it. Bearer tokens and local mode create as before.
  2. Whoever creates a project may write to it, without a role. The permission follows the member, and
     ends when the member or the record of the creator is removed.
  3. The record stays in the folder of the project on the server, and not in the memory: it disappears
     with the project, and does not go to copies.
  4. There is no limit of projects, unless the administrator sets one for each member. The PO had
     confirmed a limit of 20 and removed it on the same day, to bring every project to one server.
- Impact: Changes item 5 of DEC-019 only for the creator.
- Files affected: `scrum/backlog/B-084.md`, `scrum/architecture.md`, `docs/oauth-setup.md`.
- Future review: Permission to manage projects without the provider, if it is needed.

---

- ID: DEC-025
- Date: 2026-12-30
- Status: approved
- Context: The PO reviewed the example of S43-T01 and defined what a constitution is in MdBind.
- Decision:
  1. The constitution is written in articles, which other records can cite.
  2. It is always written, and always granted by the user, who is its constituent.
  3. The user chooses, with guidance in plain words: the origin (made from zero, or based on the
     constitution of another project); the stability (flexible, semi-rigid, rigid, super-rigid, or
     immutable); the extension (concise or detailed); and the purpose (limits, goals, or a
     portrait of the present).
  4. It regulates the power of the agents and that of the people.
  5. The AI classifies the constitution by itself (does practice follow the text; ideology;
     content). With the permission of the user, the project keeps this analysis, which people do
     not change. The criteria: normative, nominal, or semantic; orthodox or eclectic; material or
     formal. In a new project the first one is a forecast (see B-090).
  6. The agent asks a few questions at a time and always shows how much is left.
  7. An immutable constitution cannot be corrected, not even a typing error: the agent warns, and
     asks for a second confirmation.
- Impact: The placeholders of the templates include these choices. The rules that make a stability
  effective on the server belong to B-086, because today no command changes a constitution.
- Files affected: `scrum/backlog/B-084.md`, `scrum/backlog/B-086.md`, `scrum/backlog/B-090.md`.
- Future review: None.

---

- ID: DEC-024
- Date: 2026-12-29
- Status: approved
- Context: The numbers of the sprints restart each year, and those of the backlog never restart.
- Decision:
  1. New sprints and new backlog items are identified by year, month, and number. The
     numbers restart each month.
  2. IDs that already exist do not change, and none is used again.
- Impact: The formats of the IDs, the templates, and the naming rules of the constitution change.
  The planning of the item that does it defines the exact form and the first month.
- Files affected: `scrum/decisions.md`; `CONSTITUTION.md` (section 4.1) when it is implemented.
- Future review: None.

---

- ID: DEC-023
- Date: 2026-12-29
- Status: approved
- Context: The prototype of the dashboard (S42-T01) had no way to open the constitution,
  the only document that every template has.
- Decision:
  1. Every project shows its constitution in the dashboard, with any template and also
     without an adapter.
  2. The text appears as it is, in the typeface of a legal text.
  3. The form of a legal text, with titles, articles, paragraphs, and items, is for the
     future (B-088).
- Impact: The constitution is a common page of the dashboard, as Projects and Item, and
  not a page of the adapter.
- Files affected: `scrum/sprint/SPR-2026-42.md`, `scrum/backlog/B-070.md`,
  `scrum/backlog/B-088.md`.
- Future review: With B-088.

---

- ID: DEC-022
- Date: 2026-12-29
- Status: approved
- Context: The constitution that a template creates is generic. The one of the default
  template has 478 lines and imposes rules that many projects do not have, such as the
  validation of rebuilt containers and one commit per sprint.
- Decision:
  1. A project starts with a conversation: through MCP, the agent asks the person the key
     questions and writes a constitution for that project.
  2. The questions come from the reasoning of the agent. They are not part of the template
     or of the project.
  3. The placeholders of the constitution are part of the template: they say what the
     constitution must define.
- Impact: The templates lose the rules that belong to each project. The creation of a
  project (B-084) includes this conversation.
- Files affected: `scrum/backlog/B-084.md`, `scrum/backlog/B-086.md`.
- Future review: None.

---

- ID: DEC-021
- Date: 2026-12-29
- Status: approved
- Context: The first plan of the dashboard served only Scrum. The agent proposed one
  general view for every template; the PO refused it.
- Decision:
  1. Each template carries its own adapter to the interface. A Scrum project is shown as
     Scrum, a Kanban project as Kanban, and a new template brings its own way.
  2. The adapter is a description, checked before use, and never code.
- Impact: Higher cost now, for a better fit with each method in the long term. The
  contract of the adapter becomes public, with versions.
- Files affected: `scrum/sprint/SPR-2026-42.md`, `scrum/backlog/B-070.md`,
  `scrum/backlog/B-087.md`.
- Future review: Adapters with isolated code, if the building blocks are not enough.

---

- ID: DEC-020
- Date: 2026-12-29
- Status: approved
- Context: Planning of the dashboard (B-070), whose scope had cards that move.
- Decision:
  1. The dashboard is only for people to follow the work. It never changes a memory.
  2. AI models must be able to edit everything in a project of the server, through the
     CLI and MCP (B-080 and B-086).
  3. Order: dashboard (B-070) before the writes of `mdb` (B-080) and before projects from
     a template (B-084).
  4. The dashboard accepts the sign-in with an account and with a bearer token.
- Impact: Principle 10 of the Memory Server stays; "first-class client" means for
  reading.
- Files affected: `scrum/backlog/B-070.md`, `scrum/backlog/B-086.md`,
  `scrum/sprint/SPR-2026-42.md`.
- Future review: None.

---

- ID: DEC-019
- Date: 2026-12-27
- Status: approved
- Context: The PO wants three ways into the Memory Server: no authentication,
  bearer token, and OAuth. DEC-011 (item 3) had left OAuth out of scope.
- Decision:
  1. Add OAuth. This replaces only the sentence of DEC-011 about OAuth.
  2. An external provider compatible with MCP does the sign-in and issues the
     tokens. The Memory Server only checks them.
  3. It must serve Claude on the web and other people.
  4. The tests use the Keycloak of the PO, in a realm made for them. The code
     depends on the standards, not on Keycloak.
  5. A member reads every project, and writes only to those for which the provider
     gives the role. Bearer tokens do not change.
  6. The version is 1.3.0.
- Impact: The server can be public on the internet. Local mode and bearer tokens
  do not change.
- Files affected: `scrum/backlog/B-083.md`, `scrum/sprint/SPR-2026-41.md`,
  `scrum/memory-server.md`.
- Future review: Permission to read for each project, if people who must not see
  each other's projects share a server.

---

- ID: DEC-018
- Date: 2026-12-27
- Status: approved
- Context: The PO asked whether a project memory has something like branches. DEC-009
  had deferred them.
- Decision: A project memory keeps a single line, `main`, without branches. Each
  project stays in its own Git repository.
- Impact: No change in the code. Older versions are read by commit.
- Files affected: `scrum/decisions.md`.
- Future review: None.

---

- ID: DEC-017
- Date: 2026-12-27
- Status: approved
- Context: Planning of the second half of B-067 (SPR-2026-40).
- Decision:
  1. A server read over its limit is an error, never a partial answer. The
     exception is `context-compose --token-limit`, whose purpose is to cut.
  2. `neighbors` and `explain` get a fixed order, also on local files. Until now
     the same command could give different outputs in different runs.
  3. The version that delivers B-067 is 1.2.0. Merging to `main`, creating the
     tag, and publishing on PyPI come after the acceptance, each with the
     authorization of the PO.
- Impact: The new local output of the two commands is always one that 1.x could
  already give. No contract is broken.
- Files affected: `scrum/sprint/SPR-2026-40.md`, `scrum/backlog/B-067.md`.
- Future review: None.

---

- ID: DEC-016
- Date: 2026-12-27
- Status: approved
- Context: The PO learned from a mind map of the CLI that `mdb` has no command to
  create artifacts. The text documentation had not made it visible.
- Decision: Every new `mdb` command goes to `docs/cli-map/cli-map.yaml`, the
  source for agents, and the image for people is generated from it. The
  creation of artifacts through `mdb` stays in B-080.
- Impact: Constitution 1.2, section 2, rule 6. `tests/test_cli_map.py` fails when
  the map or the image differs from the real CLI.
- Files affected: `CONSTITUTION.md`, `docs/cli-map/`, `tests/test_cli_map.py`,
  `README.md`, `llms.txt`.
- Future review: None.

---

- ID: DEC-015
- Date: 2026-12-27
- Status: approved
- Context: Planning of B-067 (SPR-2026-39).
- Decision:
  1. B-067 takes two sprints: connection and main reads, then the other reads
     and the release of the 1.x version.
  2. The client stores the user token in `~/.config/mdbind/credentials.yaml` (or
     under `XDG_CONFIG_HOME`), readable only by the user. Each token belongs to
     one server address and is sent only there. No system keychain.
  3. `memory.tree` gains a limit in the first of these sprints: a memory of 2.4 KB
     made it take 5.6 s and return 17 MB.
- Impact: No new dependency. A repository cannot redirect a token by changing
  `.mdb/remote.yaml`.
- Files affected: `scrum/sprint/SPR-2026-39.md`, `scrum/backlog/B-067.md`.
- Future review: limits of `explain` and `compose`, in the second sprint.

---

- ID: DEC-014
- Date: 2026-12-27
- Status: approved
- Context: DEC-007 makes `mdb` a client of the server, but did not say what
  happens to people who use it on local files. The read-only copies of B-078
  are also read with `mdb`.
- Decision:
  1. In version 2.0, `mdb` still reads local files when `--root` is given,
     including downloaded copies.
  2. Writing memory requires a server. No `mdb` command changes local memory
     files.
  3. The client mode is delivered in two items: connection and reads as an
     additive 1.x version (B-067), then writes and version 2.0.0 (B-080).
- Impact: `mdb metadata update` and `unset` stop writing files in version 2.0.
  Users without a server keep the 1.x versions, or run a local server.
- Files affected: `scrum/backlog/B-067.md`, `scrum/backlog/B-080.md`.
- Future review: `mdb init`, `mdb pack`, and `mdb next-id`, when B-080 is planned.

---

- ID: DEC-013
- Date: 2026-12-26
- Status: approved
- Context: DEC-012 requires pushing each memory to any Git provider without
  overwriting commits. An experiment (S35-T05) showed that dulwich pushes over
  SSH and HTTPS, but replaces commits of others without a warning.
- Decision:
  1. Push with dulwich; SSH uses the `ssh` program of the system, in batch mode
     and with strict host key checking.
  2. Before each push the server requires the remote commit to be an ancestor of
     the local one. A change after that check is refused by the Git server.
  3. Remotes are configured only on the server machine, never through HTTP or
     MCP. Only the location of the credential is stored; passwords in URLs are
     refused.
  4. The push runs after the local commit, in the background. Pending work is
     derived from the commits.
- Impact: New `<data>/remotes/`; no new dependency; SSH remotes need the `ssh`
  program.
- Files affected: `src/mdbind/platform/remote.py`,
  `src/mdbind/platform/remote_sync.py`, `src/mdbind/platform/migration.py`.
- Future review: configuration through the authenticated API when the dashboard
  (B-070) needs it, limited to administrators.

---

- ID: DEC-012
- Date: 2026-12-26
- Status: approved
- Context: The PO reviewed the target architecture. The memory had to be
  committable to any Git repository from the start, which the server does not
  support (repositories exist only under `<data>/projects/`). The links
  between code and memory were designed as Git features (commit trailers, a
  hook; submodules were considered in the discussion).
- Decision:
  1. The memory is its Markdown content. Git is only infrastructure: it
     stores, versions, transports, and restores that content. Test: copying
     the files without the Git history loses no project knowledge.
  2. Each project memory lives in a dedicated Git repository, separate from
     the code repositories, and can be hosted on any Git provider.
  3. The back-end is the only writer of that repository. It acts only when
     requested, by agents and users through MCP, or by the CLI and the
     dashboard through the authenticated API of the same back-end. Write
     rules are identical on both paths.
  4. If the Git provider is unavailable, the back-end keeps committing
     locally and pushes later.
  5. If the remote received commits from outside the back-end, it stops
     pushing and reports the divergence. It never overwrites (no force push).
  6. Code repositories and code versions are recorded as memory content (a
     repository registry, and commit references in the artifacts). Submodules
     and commit trailers are not a source of memory; a trailer may only
     duplicate what the content says.
- Impact: Replaces item 1 of DEC-008 (trailers in both directions and the
  `prepare-commit-msg` hook); its rollback rules (items 2 to 4) remain, with
  versions resolved from content. New item B-076 (remote Git), sequenced
  before B-067. B-068 is rescoped. `Code-Ref`, today written only as a
  trailer, moves to the content in B-068. Only code commits registered in the
  memory are linked directly; others resolve to the nearest registered
  ancestor when the code history is available.
- Files affected: `scrum/decisions.md`, `scrum/memory-server.md`,
  `scrum/architecture.md`, `scrum/backlog.md`, `scrum/backlog/B-067.md`,
  `scrum/backlog/B-068.md`, `scrum/backlog/B-076.md`.
- Future review: whether the source commits recorded by `mdb import` as
  trailers (DEC-011 item 5) also need a content record; separate processes
  for MCP and back-end, if ever needed.

---

- ID: DEC-011
- Date: 2026-11-19
- Status: approved (PO accepted SPR-2026-34 on 2026-12-26)
- Context: B-066 needed an MCP transport that cannot diverge from HTTP, and
  the graph reads it lists (`context`, `query`, `tree`, `backlinks`,
  `impact`) did not exist on the server. B-069 needed a reversible way to move
  `scrum/` with its history into a project memory.
- Decision:
  1. MCP stack: official MCP Python SDK (`mcp>=2.3,<3`) in the
     `mdbind[server]` extra. Low-level `Server` (not the decorator API), so
     tools are generated from `COMMANDS` with the command parameter schema as
     `inputSchema`; streamable HTTP mounted at `/mcp` on the same Starlette
     app, stateless, JSON responses, session manager run in the app lifespan.
     The SDK's low-level server does not validate `inputSchema`; the command
     service remains the only validator.
  2. Tool names replace dots with underscores (`artifact_create`); the
     adapter adds only `project_list` and agent guidance text. A tool result
     is the HTTP envelope as JSON text and as `structuredContent`; a failed
     command is `isError: true` with the same envelope (conflicts carry the
     diff).
  3. One authentication helper (`platform/auth.py`) for `/v1` and `/mcp`.
     Team mode rejects `/mcp` at the HTTP level (401 with
     `WWW-Authenticate: Bearer`, 403 when revoked) and binds the token owner
     as author on every call. Local mode enables the SDK's DNS-rebinding
     protection on `/mcp` (loopback hosts only). OAuth stays out of scope.
  4. Command schema 1.2 (additive): `memory.context|query|tree|backlinks|impact`
     with the 1.x `--json` payloads from `mdbind/graph_queries.py` (shared
     with the CLI), repository-relative URIs, `uri` as `path.md#id` or a bare
     artifact ID, optional `at`. The section graph of a commit is built from
     a checkout in `<data>/tmp` and cached per `(repository, commit)` in an
     in-process LRU (8 entries).
  5. Import replays the first-parent history of one directory: a source
     commit is replayed when its subtree differs from its first parent's
     (the `git log --first-parent -- PATH` set); the memory tree is that
     subtree copied object by object; author, committer, dates, time zones,
     and message are kept, plus `Code-Ref: <repo>@<sha>` and
     `Mdb-Import: <sha>`. A final importer commit adds `.mdb/memory.yaml` and
     `.mdb/ids.yaml` when absent. Build in `<data>/tmp`, then rename into
     `projects/`. `mdb import` / `mdb export` are admin commands on the data
     directory in this sprint; the remote client form arrives with B-067.
- Impact: Agents can use the Memory Server through MCP with the same
  semantics as HTTP. The 2.0 client (B-067) can reuse the graph read commands
  and the import path. The 1.x CLI contract is unchanged; `GET /v1/health`
  gains an additive `mcp` field and envelopes report `schema_version` 1.2.
- Files affected: `pyproject.toml`, `src/mdbind/__init__.py`,
  `src/mdbind/cli.py`, `src/mdbind/graph_queries.py`,
  `src/mdbind/platform/{auth,graph_reads,mcp_adapter,migration,schema,server,service}.py`,
  tests `test_cli_version.py`, `test_graph_queries_characterization.py`,
  `test_platform_graph_reads.py`, `test_platform_mcp.py`,
  `test_platform_migration.py`, `test_platform_boundaries.py`.
- Future review: MCP resources/prompts if agents need them; incremental graph
  updates instead of per-commit rebuilds (B-073); importing several paths or
  following renames across directories.

---

- ID: DEC-010
- Date: 2026-11-17
- Status: approved (PO accepted SPR-2026-33 on 2026-11-18)
- Context: B-065 needed an HTTP stack, an authentication model for team mode,
  and a projection store, without weighing down the 1.x CLI install and
  without making any database authoritative.
- Decision:
  1. HTTP stack: Starlette + uvicorn in the optional extra `mdbind[server]`,
     imported only by `mdb serve`. Synchronous command handlers run through
     `run_in_threadpool`. The official MCP Python SDK mounts on Starlette, so
     B-066 becomes a route on the same app.
  2. One generic dispatcher `POST /v1/projects/{project}/commands/{command}`
     over `COMMANDS`; no per-command handlers. The response body is always the
     command envelope; the HTTP status is derived from `error.type`.
  3. Local mode is loopback-only without authentication; team mode requires a
     bearer token on every route except `/v1/health` and refuses to start
     without an active token. Missing/invalid token = 401, revoked = 403. The
     token owner is the commit author; `X-Mdb-Author` is honored only in
     local mode.
  4. Tokens are stored as SHA-256 hashes in `<data>/tokens.yaml` (mode 0600),
     compared in constant time, and re-read on change so revocation applies
     to a running server.
  5. Projection: one SQLite file (WAL, FTS5) per project under
     `<data>/projections/`, recording the commit it was built from. It is
     created lazily by the first projection read, refreshed after each CAS,
     caught up on stale reads, and rebuilt when missing, corrupt, or of
     another projection schema version. A failed refresh never fails a write.
  6. Command schema 1.1 is additive: `artifact.list`, `memory.search`, and
     transport error types.
- Impact: B-066 (MCP), B-067 (2.0 client), and B-070 (dashboard) build on this
  transport and the projection reads. The 1.x CLI contract is unchanged.
- Files affected: `pyproject.toml`, `src/mdbind/cli.py`,
  `src/mdbind/platform/{server,tokens,projection_sqlite,schema,service,validation}.py`,
  `tests/test_platform_server.py`, `tests/test_platform_projection.py`.
- Future review: Roles or per-project permissions (403 beyond revocation),
  TLS termination guidance for team hosts, and incremental validation (B-073)
  when write latency under contention matters.

---

- ID: DEC-009
- Date: 2026-11-17
- Status: approved
- Context: SPR-2026-32 needed a library-backed Git implementation for bare
  repositories and a validation policy for server-side writes. The existing
  memory of this project already contains legacy validation errors.
- Decision:
  1. dulwich (pure Python, `>=1.2.21,<2`) is the Git storage library (PO
     confirmed). Lock contention (`FileLocked`) on refs and on identical
     objects is retried with backoff until a deadline.
  2. The single branch `refs/heads/main` holds a project memory. Memory
     branches (`BR-XXX`) remain deferred.
  3. Server writes are validated with the same rules as `mdb validate`, and
     a write is rejected only if it introduces errors absent from its parent
     commit. Legacy errors never block unrelated writes.
  4. Concurrency granularity: per metadata key and per level-2 section.
     Appends to `Execution log` never conflict. `last_updated` is managed by
     the server and never conflicts.
  5. Sequential IDs use the maximum of a counter file (`.mdb/ids.yaml`) and
     the existing files, so IDs are never reused.
  6. The command author is supplied by the transport, never by parameters.
- Impact: Defines the storage and command contracts that B-065 (HTTP) and
  B-066 (MCP) must generate from `platform/schema.py` (version 1.0).
- Files affected: `src/mdbind/platform/*`, `pyproject.toml`,
  `scrum/sprint/SPR-2026-32.md`.
- Future review: Replace full-tree validation with incremental validation
  when write latency matters (about 1.2 s per write with 118 files). Done in
  SPR-2026-37 by reusing parsed files; every rule still runs on the full tree.

---

- ID: DEC-008
- Date: 2026-11-17
- Status: approved (item 1 replaced by DEC-012 on 2026-12-26)
- Context: DEC-007 separated memory from the code repository but required that
  rollbacks on either side regress the other precisely. Memory is shared by
  several people, while code repositories are per developer.
- Decision:
  1. Versions are linked by anchors recorded both ways: a `Mdb-Memory`
     trailer in code commits (added by a `prepare-commit-msg` hook) and a
     `Code-Ref` trailer in memory commits. Commits without a trailer resolve
     to the nearest anchored ancestor.
  2. Memory rollback never rewrites history; it creates a new commit restoring
     a previous tree.
  3. `rollback --to-code` restores the entire memory (PO choice), including
     shared work recorded after the anchor, with preview and confirmation.
  4. `rollback --to-memory` may check out the matching code commit after
     confirmation, never over uncommitted changes.
  5. Backlog priorities for B-063..B-072 were proposed by the agent under PO
     delegation.
  6. The web progress dashboard is essential, not optional (PO confirmation),
     but not top priority: B-070 keeps priority 2, is sequenced after the core
     server, and is required for the acceptance of the direction (B-072).
- Impact: Defines B-068 and the trailer contracts; the CLI gains a Git hook in
  code repositories.
- Files affected: `scrum/memory-server.md`, `scrum/backlog/B-063.md`..`B-072.md`,
  `scrum/backlog.md`, `scrum/decisions.md`.
- Future review: Revisit partial (per-artifact) rollback if whole-memory
  rollback proves disruptive for teams.

---

- ID: DEC-007
- Date: 2026-11-17
- Status: approved
- Context: MdBind succeeded as an experiment but only supports one writer at a
  time, because memory lives as files inside the code repository and every
  agent or person edits them directly. The project state (done vs pending,
  sprint progress) also cannot be viewed or shown to others. The local-first
  Living Memory MVP (B-054..B-061) did not address multiple concurrent people.
- Decision:
  1. Memory moves to a Memory Server that owns it. The server is the only
     writer. `mdb` remains the human and agent command-line interface but no
     longer creates or edits project files; it becomes a client. Agents may
     also connect directly to the server through MCP.
  2. Authority stays Markdown + Git: each project memory is a Git repository
     held by the server. Databases remain disposable projections.
  3. Memory is fully separated from the code repository. A synchronization
     mechanism must link code versions and memory versions both ways, so a
     code rollback can regress memory to the matching version and a memory
     rollback can identify the matching code version precisely.
  4. First target is self-hosted (local or team server). SaaS is future work.
  5. The local-first Living Memory MVP plan (B-054..B-061) is replaced, not
     adapted. Its items are marked obsolete and kept as history.
- Impact: The CLI contract changes from file-writing to client-of-server, a
  breaking change that requires a new major version and an import/migration
  path for existing `scrum/` memories. New backlog items replace B-054..B-061.
- Files affected: `scrum/decisions.md`, `scrum/backlog.md`,
  `scrum/backlog/B-054.md`..`B-061.md`, `scrum/living-memory-platform.md`.
- Future review: Detail the code/memory synchronization contract and the
  concurrency model before the first sprint of the new direction.

---

- ID: DEC-003
- Date: 2026-06-13
- Status: approved
- Context: The PO wanted the project's own memory to become coherent with the
  section notation, schema validation contract, and graph-linking style created
  so far.
- Decision: Project memory normalization should use minimal local JSON Schemas,
  file-relative `schema` references, and intentional `@ref` or `@include`
  links. `@include` is reserved for composition-worthy source content, while
  `@ref` records navigational or dependency relationships without duplication.
- Impact: Current and recent Scrum memory records become first-class MDBind
  graph nodes. Future agents can validate and traverse project governance
  records through the same CLI used for product content.
- Files affected: `scrum/schema/*.schema.json`, `scrum/backlog/B-033.md`,
  `scrum/backlog/B-036.md`, `scrum/backlog/B-037.md`,
  `scrum/sprint/SPR-2026-16.md`, `scrum/sprint/SPR-2026-17.md`,
  `scrum/decisions.md`, `scrum/architecture.md`, `scrum/experience.md`.
- Future review: Expand schemas and section-backed records gradually instead
  of forcing every legacy memory entry into strict structure at once.

---

- ID: DEC-001
- Date: 2026-06-12
- Status: replaced
- Context: The PO wanted schema validation for section YAML metadata to add a
  deterministic contract layer without reducing Markdown repository autonomy.
- Decision: Schema validation is opt-in per section through a `schema`
  metadata attribute. There is no global repository schema. B-033 supports only
  local schema references resolved from the repository root, with
  `scrum/schema/` as the convention. JSON Schema is normative; YAML schema
  files are accepted only as YAML serialization of JSON Schema. Web URI schemas
  are deferred to B-034.
- Impact: `mdb validate` becomes the integration point for schema validation.
  Existing sections without `schema` keep free-form metadata behavior. Schema
  validation errors extend the JSON error object additively.
- Files affected: `src/mdbind/schema_validation.py`, `src/mdbind/cli.py`,
  `README.md`, `specification.md`, `llms.txt`, `scrum/backlog/B-033.md`,
  `scrum/backlog/B-034.md`, `scrum/sprint/SPR-2026-14.md`.
- Future review: Revisit network fetching, cache behavior, and trust policy
  when B-034 is planned.

---

- ID: DEC-002
- Date: 2026-06-13
- Status: approved
- Context: The PO identified an ambiguity between repository-root schema
  resolution and file-scoped schema resolution after B-033 and B-035. A single
  invariant is needed so the same `schema` value has the same meaning wherever
  validation is invoked.
- Decision: Local section metadata schema references are always resolved
  relative to the Markdown file that contains the section declaring `schema`.
  `mdb validate` must not accept a global schema directory as an implicit base
  for ordinary relative schema references. Centralized schema folders remain
  possible through explicit relative paths from each section file.
- Impact: `mdb validate --root` and `mdb validate --file` use the same schema
  resolution rule. The schema reference itself remains the source of truth.
  Existing repositories that relied on repository-root-relative schema paths
  from nested Markdown files must update those references to file-relative
  paths.
- Files affected: `src/mdbind/schema_validation.py`, `src/mdbind/cli.py`,
  `README.md`, `specification.md`, `llms.txt`, `scrum/architecture.md`,
  `scrum/backlog/B-036.md`.
- Future review: If a schema alias or centralized schema registry is needed,
  introduce it as an explicit, versioned contract instead of overloading normal
  relative paths.

- ID: DEC-004
- Date: 2026-06-13
- Status: approved
- Context: The PO wanted to transition from a flat `.mdbconfig` file to a more robust, extensible directory-based `.mdb/config.yaml` layout, and wanted to implement a sequential ID scanner and workflow validation system.
- Decision: Migrate configuration to `.mdb/config.yaml` at the root of the workspace. This dedicated directory allows keeping the root directory clean while accommodating future features (e.g. caches). Add a `next-id` command to scan sections and return the next sequential ID, and add status transition gates to `validate` comparing current states against a historical Git reference if `--since` is provided.
- Impact: Workspace configuration is cleaner and supports future extensibility. CLI commands support auto-generating sequential IDs and enforcing workflow compliance over commit histories.
- Files affected: `src/mdbind/template_packages.py`, `src/mdbind/cli.py`, `src/mdbind/schema_validation.py`, `README.md`, `specification.md`, `CONSTITUTION.md`, `templates/scrum/scrum/CONSTITUTION.md.j2`, `tests/test_cli_next_id_workflows.py`, `tests/test_cli_init_pack.py`.
- Future review: Refine workflows and transitions as more methodologies are mapped.

- ID: DEC-005
- Date: 2026-06-13
- Status: approved
- Context: Implement remote schema retrieval (B-034) and web-based template downloading (B-041). The PO prioritized security and reproducibility, requesting checksum verification for remote template downloads.
- Decision:
  1. Allow `mdb validate` to fetch JSON/YAML schemas from remote web URIs using HTTP.
  2. Implement an `.mdb/cache/` directory to store remote schemas (`.mdb/cache/schemas/`) and template zip files (`.mdb/cache/templates/`).
  3. Support `--no-cache` flags to bypass cached items and force fresh downloads.
  4. Make `--checksum` mandatory for remote templates in `mdb init` to enforce SHA-256 validation before unpacking/verifying signatures, and support optional checksum verification for local templates.
- Impact: Users can leverage remote schemas and templates securely without compromising reproducibility, performance, or offline availability.
- Files affected: `src/mdbind/schema_validation.py`, `src/mdbind/template_packages.py`, `src/mdbind/cli.py`, `README.md`, `specification.md`, `llms.txt`, `tests/test_cli_web_schemas_templates.py`.
- Future review: Add automated schema verification and certificate pinning support if required by enterprise environments.

- ID: DEC-006
- Date: 2026-06-14
- Status: approved
- Context: Protect developer workspaces from AI session hijacking and ensure LLMs parse the local project memory instead of relying on pre-trained parametric memory.
- Decision: Add interactive session hook injection during `mdb init` (top/bottom/none placements) targeting files like `AGENTS.md` and `.github/copilot-instructions.md`. Generate a dynamic 5-word secret verification phrase to act as a canary. Implement the `mdb check-session-hook` CLI command to verify that entrypoint files are hooked with standard MdBind directives and report the secret phrase.
- Impact: Standardized mechanism to enforce project-specific rules on incoming agent/LLM sessions.
- Files affected: `src/mdbind/template_packages.py`, `src/mdbind/cli.py`, `tests/test_cli_session_hooks.py`, `README.md`, `specification.md`, `llms.txt`.
- Future review: Review hooks integration when IDE-native memory injection APIs become standard.

---
