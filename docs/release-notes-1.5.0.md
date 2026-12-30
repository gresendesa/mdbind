# MdBind 1.5.0

A project can start with a conversation: an agent asks what matters, writes the constitution, and creates
the project on the server after your yes. Agents can also change any file of a memory on the server.

**If you run a Memory Server, update it.** See [Security](#security).

## Security

In 1.4.0 and earlier, a person or agent who could write to one project could:

- make the server open any address, or show part of a file of its machine in an error, through the `schema`
  of a section. Now the schema must be a file of the same memory, and an address in a `$ref` is never downloaded,
  also in the local `mdb`;
- stop the server for everybody, with a slow regular expression in a schema, or with a text made to be slow.
  Now this work runs in a helper process, with limits: 20 seconds and 1 GB. What passes them is refused.

Until you update, give permission to write only to people that you trust.

## New

- **Create a project from a template**, through MCP or HTTP: `template_list`, `template_describe`,
  `project_preview`, and `project_create`. Nothing is written before the person sees the complete constitution.
  With OAuth, it needs the role `mdbind:create-project` ([setup](oauth-setup.md#members-who-create-projects)).
- **A constitution for each project**, in articles that can be cited, and each one says how it changes. `mdb init` asks
  the same questions in a terminal. See the [guide](constitution.md).
- **Change any file on the server**: `file.list`, `file.get`, `file.change`, and the commands `mdb file`. Several changes
  enter together, or none does. See the [README](../README.md).
- Decisions and lessons are records, one file for each, in new Scrum and Kanban projects.
- New projects number their records by year and month, such as `B-2027-01-001`.
- `mdb serve creator` lists who created each project, and ends the permission that it gave.

## Changed

- The five templates have new versions, with a shorter constitution, and the rules of the tool in `manual.md`.
  Projects that already exist do not change.
- Command schema 1.8, only with additions.
- On the server, metadata that is too large or has more than 40 levels is refused, and so is a date that does not exist,
  which was an internal error before.

## Good to know

- The server cannot know whether a person really read or approved a text. It records the name that the agent gives.
- Only the administrator can delete a project.
- A memory that uses a `schema` from the web keeps working on the server, but a new record with such a schema is refused.
