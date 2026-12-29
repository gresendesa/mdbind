# MdBind 1.4.0

The Memory Server gets a dashboard for people. Commands, `/v1`, and `/mcp` keep their
behavior.

## New

- **Dashboard** (preview). Open the address of `mdb serve` in a browser to follow the projects:
  what is in progress, what comes next, what changed, and the constitution. It only reads. Scrum
  and Kanban projects have pages of their own. See the [guide](dashboard.md).
- In team mode, people sign in with a token, or with their account when OAuth is on:
  `--dashboard-client-id` ([setup](oauth-setup.md), step 5).
- Templates can say how the dashboard shows their projects: the field `dashboard` of the manifest.
  It is a description, never code.
- `mdb import --template` adds the pages of a template to an older memory, and `--constitution` brings a
  constitution kept outside the imported folder.
- IDs with a year on the server, such as `SPR-2026-41`. Command schema 1.7, only with additions.

## Changed

- The Scrum and Kanban templates are at 0.2.0. A new Kanban project keeps one file for each card, in
  `cards/`; `BOARD.md` explains the board. Projects that already exist do not change.
- `mdb validate` accepts records of the types in `.mdb/memory.yaml` without a link from the constitution.

## Good to know

- **The dashboard is on by default**, at `/`. Without `--team`, only the same computer opens it. With
  `--team`, nothing appears without a sign-in. `--no-dashboard` turns it off.
- Whoever signs in reads every project of the server, as at `/mcp`.
- A project that is already on a server shows its documents and constitution. There is no command yet to
  add the pages of a template to it.
- `WebApplication` left `mdbind.platform`. It was an empty boundary, without use.
