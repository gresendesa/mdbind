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

Every project has these pages:

| Page | What it answers |
| --- | --- |
| Overview | How much is finished, what is missing, what can start now, and what unlocks more work |
| Constitution | The rules of the project, whole, with a menu of its [laws](constitution.md#the-laws) |
| Finished | What ended and what left the plan, with search, type, and month |
| Map | How the files are linked |
| Documents | The other texts of the memory |

"Overview" and "Finished" need the statuses that the template describes. A project without a template does not
have them. "Overview" also shows priority, risk, and dependencies when the template uses them; Kanban does not.

The other pages belong to the template of the project:

| Template | Pages |
| --- | --- |
| Scrum (`default`) | sprint, backlog, all sprints, decisions, lessons |
| Kanban (`kanban`) | board, flow, people, decisions, lessons |

A law opens under "Constitution", in the same typeface, and not in "Documents". The menu follows the order of the
constitution; a law that it does not list comes last. A law is a file such as `laws/done.md`, with the section `law.done`.

The pages are in English or Portuguese, by the language of the browser or by the link at the top.
They update by themselves, work on a phone, and work without JavaScript.

### What points here

The page of each record and document, and each decision and lesson, lists what points to it: first the ones that name it
in a field, such as "Depends on", then the ones with a link, and then the ones that cite its ID in the text. It
shows 10, and the others on demand. Lists that cite almost everything, such as `backlog.md`, come apart, at the end.

### Map of the files

Each point is a file. The shape is its type, the color is its status, and the size is how many files point to it.

- **Move and zoom:** drag, and use the wheel, two fingers, or the buttons. With the keyboard, choose the map with Tab;
  then use the arrows, `+`, `-`, and `0` to see everything. `Esc` clears the choice.
- **Find a file:** search by title or ID. A decision or lesson leads to the file where it is.
- **Choose a point:** the map shows its neighbors, and the list beside it has the same links. "See in the map", in the
  other pages, opens the map at that file.
- **Filters:** by type and status. Citations in the text (dashed lines) and general lists start hidden.
- **Large memories:** the map holds 600 files. It starts with the most cited ones; a search brings the files closest to
  what you look for.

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
  constitution, its documents, and the map.

The pages are described in `.mdb/dashboard/adapter.yaml`, inside the memory. It is a
description, never code. The project keeps its copy when the template changes. A page of the adapter with the
name `overview`, `finished`, `map`, or `documents` takes the place of the common one.

## Why a number may look wrong

- **"No known status":** the metadata of the record has no `status`, or has one that the
  template does not know, such as a typing mistake. It counts neither as done nor as waiting. Write
  the status in the YAML block of the record.
- **Finished, but in no week:** the dates come from the history of the memory. Work that was already
  finished when it entered, or when its status was first written, has no known date.
- **"About" a date, in Finished:** the history does not tell the day, so the date of the sprint is used.
- **More or fewer citations in the map than in "What points here":** the map counts files, and the list also counts each
  decision or lesson inside a file.
- **"Shown without formatting":** the text has more than 100,000 characters.

The first visit to a project after a restart reads its history, and can take some seconds when there
are thousands of files or commits.
