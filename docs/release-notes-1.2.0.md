# MdBind 1.2.0

Nothing breaks: without a Memory Server, every command keeps its behavior.

## New

- **`mdb` can read from a Memory Server** (preview). `mdb remote add URL --project ID`
  connects a Git repository to it, and `mdb remote show` checks the connection.
  Then `get`, `metadata get`, `context`, `backlinks`, `impact`, `tree`, `neighbors`,
  `explain`, `query`, `search`, `compose`, `context-compose`, and `diff` read from
  the server with the same output. `--root` always reads local files.
- **Memory Server** (preview, `pip install 'mdbind[server]'`): shared memory with
  an HTTP/JSON API and MCP tools for agents. `mdb serve`, `mdb serve token`,
  `mdb serve remote`, `mdb import`, `mdb export`, and `mdb index`.
- `get` and `metadata get` accept `--root`.
- A map of all the commands in `docs/cli-map/`.

## Changed

- `neighbors` and `explain` have a fixed order. Until now the same command could
  give different outputs in different runs.
- `explain` answers at once when there is no path; it could take minutes.

- The license metadata says Apache-2.0 everywhere, and the package includes its text.

## Good to know

- `mdb` does not write to the server yet: agents use MCP, and programs use HTTP.
- `mdb diff` on a server compares versions of the memory, not of the code.
- `mdb` 1.2.0 needs a server with command schema 1.6 or later (this version).
