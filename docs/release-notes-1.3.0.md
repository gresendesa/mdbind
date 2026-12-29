# MdBind 1.3.0

Nothing breaks: without the new options, the Memory Server and every command keep
their behavior.

## New

- **OAuth sign-in for the Memory Server** (preview). People connect Claude on the
  web, Claude Code, and other MCP clients with their own account, through an external
  provider such as Keycloak: `mdb serve --team --public-url URL --oauth-issuer URL`.
  The [setup guide](oauth-setup.md) explains each step.
- `mdb serve member add|list|remove`: who may sign in. The member is the author of the
  commits, and a removal takes effect in the next request.
- Members read every project and write only to those for which the provider gives the
  role `mdbind:write:<project>`.

## Changed

- The instructions for agents, in MCP and in `llms.txt`, explain how to show the memory
  to a person as files and how to find an older commit.

## Good to know

- Bearer tokens keep working on the same server, also at `/mcp`, and still write to
  every project.
- OAuth is only for `/mcp`. `mdb` and `/v1` use bearer tokens.
- The `server` extra now names PyJWT, which the MCP package already installed.
