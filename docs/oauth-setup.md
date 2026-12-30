# Sign in to the Memory Server with OAuth

With OAuth, people connect Claude on the web, Claude Code, and other MCP clients
to `/mcp` by signing in with their own account, without a token to copy.

- An external provider does the sign-in. The Memory Server only checks the tokens.
- Only the people in the member list enter.
- **A member reads every project of the server.** To write to a project, the member
  needs its role, or must have created it. Keep projects that some members must not read on another server.
- The bearer tokens of `mdb serve token` keep working, also at `/mcp`, and write to
  every project. `mdb` and `/v1` accept only them.

This guide uses Keycloak, tested with 26.8. Another provider works if it has
OpenID Connect discovery, signs its access tokens as JWT with an asymmetric key, and
can put the audience and the roles in them.

## 1. Addresses

You need two public HTTPS addresses, as Claude on the web calls both:

- the provider, for example `https://id.example.com/realms/team`;
- the Memory Server, for example `https://memory.example.com`, without a path. A
  reverse proxy provides HTTPS and forwards everything, including `/.well-known/`,
  with the `Authorization` header.

## 2. Provider (Keycloak)

In a realm for your team, with self-registration off, brute force detection on, and
verified emails:

1. **Client.** Create an OpenID Connect client, for example `mdbind-claude`:
   - client authentication off (public client), only the standard flow;
   - PKCE method `S256`, required;
   - full scope allowed: off;
   - valid redirect URIs, exactly `https://claude.ai/api/mcp/auth_callback` and
     `http://localhost:3118/callback`;
   - keep `offline_access` in the optional client scopes: Claude Code asks for it.
2. **Audience.** In the dedicated scope of the client, add a mapper of type
   *Audience*: included custom audience `https://memory.example.com/mcp`, added to
   the access token and not to the ID token.
3. **Roles.** In the client, create one role for each project:
   `mdbind:write:<project>`, with the exact project ID. There are no wildcards.
   Give them to users or groups. The role `mdbind:create-project`, optional, lets a member
   create projects.
4. **Roles in the token.** In the same dedicated scope, add a mapper of type *User
   Client Role*: this client, token claim name `roles`, multivalued, type String,
   added to the access token only.

## 3. Members and server

```bash
mdb serve member add --data ~/.mdb-server --name "Ana" --email ana@example.com
mdb serve member list --data ~/.mdb-server
mdb serve --data ~/.mdb-server --team \
  --public-url https://memory.example.com \
  --oauth-issuer https://id.example.com/realms/team
```

- The email must be the one of the account at the provider, and verified there. The
  name and the email of the list are the author of the commits.
- `--oauth-issuer` is the `issuer` that the provider announces, character by
  character. If it is wrong, the log says so at the start.
- The first sign-in ties the member to that account. Another account with the same
  email is refused. If the person changes accounts, remove and add the member again.

### Members who create projects

- With the role `mdbind:create-project`, a member creates projects from a template. A role to write
  does not include it.
- Whoever creates a project may write to it at once, without a role, and also after losing the role
  to create. Other members need `mdbind:write:<project>`.
- There is no limit of projects; `--member-projects 20` sets one for each member. Only projects that exist and still
  have their creator count. Bearer tokens have no limit, as they already write to every project.
- `mdb serve creator list --data DIR` shows who created each project. The record stays on the server, and not
  in the memory, so an exported or cloned project has no creator.

## 4. Connect Claude

People need the address of the server and the client ID. The client has no secret.

- **Claude on the web:** add a custom connector with the address
  `https://memory.example.com/mcp`, choose to use your own OAuth client, enter the
  client ID, and leave the secret empty.
- **Claude Code:**

  ```bash
  claude mcp add --transport http --client-id mdbind-claude --callback-port 3118 \
    mdbind https://memory.example.com/mcp
  claude mcp login mdbind     # or /mcp inside Claude Code
  ```

## 5. Dashboard for people

The dashboard at the address of the server asks for a sign-in. A bearer token always
works. To let members enter with their account, create a second client in the same realm,
for example `mdbind-dashboard`:

- client authentication off (public client), only the standard flow;
- PKCE method `S256`, required;
- full scope allowed: off; no role and no audience mapper;
- valid redirect URI, exactly `https://memory.example.com/signin/callback`.

Then add `--dashboard-client-id mdbind-dashboard` to `mdb serve`. The member list is the same.
A member sees every project. A session lasts 8 hours at most, and ends when the server restarts.
Signing out ends it in the dashboard, not at the provider.

## Remove access

| To | Do | Takes effect |
| --- | --- | --- |
| Remove a person | `mdb serve member remove mem-... --data DIR` | in the next request, with open downloads |
| End open sessions of the dashboard | remove the member, or revoke the token | in the next request |
| Stop writes to a project | remove the role at the provider | when the token is renewed (Keycloak: up to 5 minutes) |
| Stop writes of who created the project | `mdb serve creator remove PROJECT --data DIR`, and the role if there is one | in the next request |
| Stop the creation of projects | remove the role `mdbind:create-project` at the provider | when the token is renewed |

Disabling the account only at the provider lets its last token work until it expires, and an
open session of the dashboard for up to 8 hours. Remove the member too.

## If something fails

| Answer | Meaning |
| --- | --- |
| 401 | No token, or it is expired or invalid. If it repeats after a sign-in, check the audience mapper and the issuer. |
| 403, "not a member" | The email of the account is not in the member list. |
| 403, "not verified" | Verify the email at the provider. |
| 403, "another account" | The member signed in before with another account. |
| `forbidden` in the result of a tool | The role in the message is missing. After giving it, wait for the next token. |
| 503 | The provider does not answer. Members who already signed in keep working. |
