# The dashboard

A page in the browser to follow a project, for people who do not need to know Markdown,
Git, or MdBind. It only shows: nothing in it changes a memory. It is part of the Memory
Server, and it is a preview: its adapter may still change.

## Open it

| How the server runs | Address | Sign-in |
| --- | --- | --- |
| `mdb serve --data DIR` | `http://127.0.0.1:8765/` | none; only this computer opens it |
| `mdb serve --data DIR --team ...` | the address of the server | a token of `mdb serve token create`, or an account |

- To enter with an account, follow the [OAuth guide](oauth-setup.md), step 5.
- `--no-dashboard` turns it off. `/v1` and `/mcp` do not change in either case.
- Put a proxy with HTTPS in front of a team server. Give `--public-url` with its address.

Whoever enters sees every project of the server. A session lasts 8 hours at most, and ends
when the server restarts. A removed member or a revoked token loses access in the next request.

## What it shows

Every project has its **constitution**, whole, and its **documents**. The other pages belong to the
template of the project:

| Template | Pages |
| --- | --- |
| Scrum (`default`) | sprint, backlog, all sprints, decisions, lessons |
| Kanban (`kanban`) | board, flow, people, decisions, lessons |

The pages are in English or Portuguese, by the language of the browser or by the link at the top.
They update by themselves, work on a phone, and work without JavaScript.

## Give a project its pages

- **New project:** `mdb init --template` with Scrum or Kanban already brings them. They reach the
  server with `mdb import`.
- **Memory in a Git repository:** import it with the template that it follows:

  ```bash
  mdb import --source ~/my-repo --path scrum --data DIR --project my-project \
    --template default --constitution CONSTITUTION.md
  ```

  `--constitution` is for a constitution kept outside `--path`.
- **Project that is already on a server:** there is no command yet to add the pages to it. It shows its
  constitution and its documents.

The pages are described in `.mdb/dashboard/adapter.yaml`, inside the memory. It is a
description, never code. The project keeps its copy when the template changes.

## Why a number may look wrong

- **"No known status":** the metadata of the record has no `status`, or has one that the
  template does not know, such as a typing mistake. It counts neither as done nor as waiting. Write
  the status in the YAML block of the record.
- **Finished, but in no week:** the dates come from the history of the memory. Work that was already
  finished when it entered, or when its status was first written, has no known date.
- **"Shown without formatting":** the text has more than 100,000 characters.

The first visit to a project after a restart reads its history, and can take some seconds when there
are thousands of commits.
