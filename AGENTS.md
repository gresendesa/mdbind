# Instructions for agents - MdBind

MdBind is project memory shared by people and AI agents, in Markdown and Git:
the `mdb` CLI, the Memory Server, its MCP connector, the web dashboard, and the
memory templates. This repository holds the code. It is public.

## Project memory

The memory of this project (constitution, laws, backlog, sprints, decisions,
and lessons) is the project `mdbind` of the Memory Server. It is private, and it
is not in this repository.

- Read and write it with the MdBind MCP tools, or with `mdb` connected to the
  server. Only the server writes: a downloaded copy is read-only.
- Until it is removed, `scrum/` in this repository is an old, frozen copy. Do
  not read it as the memory, and do not change it.
- If you cannot reach the server or the project, tell the person. Work that
  needs the memory waits. Never write the records anywhere else.

## Before you start

Read, in the project `mdbind`:

1. `CONSTITUTION.md` and the laws that it lists, in `laws/`.
2. `instructions/LLM.md`: how an agent works with this memory.
3. The active sprint, in `sprints/`, and the item you will work on, in
   `backlog/`.
4. The titles of the decisions in force and of the lessons, and the full text of
   those related to the item.

The constitution and the laws define planning, IDs, records, tests, acceptance,
and commits. They are not repeated here. If this file contradicts them, they
prevail: tell the PO.

## Rules for the code

- Migrations must be reversible. A structural change includes the migration of
  the existing data.
- Do not break an API contract without versioning it.
- Write documentation, code comments, and commit messages in English. The
  memory is written in Brazilian Portuguese.
- Never put the address of the server, credentials, or private data in this
  repository. Search the staged changes for them before each commit.
- Commit a task only after the PO explicitly accepts it.

## Working with the PO

- The owner of the project is the PO, and decides priorities and scope.
- When scope is disputed, ask for the priority. Offer a few short options, with
  clear trade-offs.

## Backlog.md

`Backlog.md/`, when it is beside this repository, is a reference implementation
and a selective source donor.

- Keep it unmodified, unless the PO explicitly puts a change to it in scope.
- Do not run it as a writer of MdBind files, and do not import it as a runtime
  dependency.
- Preserve its MIT attribution in every copied or derived source file.
- Durable changes to the memory stay in MdBind-native Markdown and Git. SQLite
  is never authoritative.
