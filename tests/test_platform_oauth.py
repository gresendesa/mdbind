"""B-083: OAuth at /mcp, against a false provider on loopback. All the data is fictitious."""

import base64
import hashlib
import hmac
import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from typer.testing import CliRunner

pytest.importorskip("mcp")
pytest.importorskip("starlette")
jwt = pytest.importorskip("jwt")

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec, rsa  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from mdbind.cli import app as cli_app  # noqa: E402
from mdbind.platform.git import Signature  # noqa: E402
from mdbind.platform.members import MemberStore  # noqa: E402
from mdbind.platform.schema import COMMANDS  # noqa: E402
from mdbind.platform.server import MemoryServer, ServerConfig, ServerConfigError, check_config  # noqa: E402
from mdbind.platform.store import MAIN_REF  # noqa: E402
from mdbind.platform.tokens import TokenStore  # noqa: E402

LAYOUT = {"layout_version": 1, "artifact_types": {"B": {"directory": "backlog", "id_format": "B-{n:03d}"}}}
PUBLIC = "https://memory.example.com"
AUDIENCE = f"{PUBLIC}/mcp"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
KEY2 = rsa.generate_private_key(public_exponent=65537, key_size=2048)
EC_KEY = ec.generate_private_key(ec.SECP256R1())


def jwk(key, kid, **extra):
    kind = jwt.algorithms.ECAlgorithm if key is EC_KEY else jwt.algorithms.RSAAlgorithm
    return {**json.loads(kind.to_jwk(key.public_key())), "kid": kid, "use": "sig", **extra}


class FakeProvider:
    def __init__(self):
        self.keys = [jwk(KEY, "k1", alg="RS256"), jwk(EC_KEY, "e1", alg="ES256")]
        self.userinfo = {}
        self.calls = []
        self.down = False
        self.delay = 0.0
        self.metadata = {}
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                provider.calls.append(self.path)
                time.sleep(provider.delay)
                status, body = provider.answer(self.path)
                raw = json.dumps(body).encode()
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", f"{provider.base}/stolen")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.http.server_port}"
        self.issuer = f"{self.base}/realms/x"
        threading.Thread(target=self.http.serve_forever, args=(0.01,), daemon=True).start()

    def answer(self, path):
        if self.down:
            return 502, {}
        if path.endswith("/.well-known/openid-configuration"):
            return 200, {"issuer": self.issuer, "jwks_uri": f"{self.base}/keys",
                         "userinfo_endpoint": f"{self.base}/userinfo", **self.metadata}
        if path == "/keys":
            return 200, {"keys": self.keys}
        if path == "/userinfo":
            return (302, {}) if self.userinfo == "redirect" else (200, self.userinfo)
        return 404, {}

    def claims(self, user="ana", **changes):
        now = int(time.time())
        claims = {"iss": self.issuer, "aud": AUDIENCE, "sub": f"sub-{user}", "iat": now, "exp": now + 300,
                  "email": f"{user}@example.com", "email_verified": True, "typ": "Bearer",
                  "roles": ["mdbind:write:demo"], **changes}
        return {k: v for k, v in claims.items() if v is not ...}  # ... removes a claim

    def token(self, user="ana", *, key=KEY, kid="k1", alg="RS256", headers=None, **changes):
        return jwt.encode(self.claims(user, **changes), key, algorithm=alg, headers={"kid": kid, **(headers or {})})


@pytest.fixture()
def provider():
    fake = FakeProvider()
    yield fake
    fake.http.shutdown()
    fake.http.server_close()


class Site:
    def __init__(self, tmp_path, provider):
        self.provider = provider
        self.config = ServerConfig(data_dir=tmp_path / "data", team=True, public_url=PUBLIC,
                                   oauth_issuer=provider.issuer)
        self.server = MemoryServer(self.config)
        self.members = self.server.members
        self.ana = self.members.add("Ana Author", "ana@example.com")
        for project in ("demo", "other"):
            self.server.store.create_project(project, Signature("S", "s@example.com"), layout=LAYOUT)
        self.client = TestClient(self.server.app)

    def rpc(self, token, method="tools/list", params=None):
        headers = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        return self.client.post("/mcp", headers=headers, json={
            "jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})

    def call(self, token, tool, **arguments):
        response = self.rpc(token, "tools/call", {"name": tool, "arguments": arguments})
        assert response.status_code == 200, response.text
        return response.json()["result"]["structuredContent"]

    def create(self, token, project="demo"):
        return self.call(token, "artifact_create", project=project, type="B", title="From OAuth")

    def head(self, project="demo"):
        return self.server.store.open_project(project).history(MAIN_REF, limit=1)[0]


@pytest.fixture()
def site(tmp_path, provider):
    site = Site(tmp_path, provider)
    with site.client:
        yield site


# -- discovery ---------------------------------------------------------------------------------


def test_discovery_and_challenge(site):
    for path in ("/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-protected-resource"):
        found = site.client.get(path)
        assert found.status_code == 200
        body = found.json()
        assert body["resource"] == AUDIENCE
        assert body["authorization_servers"] == [site.provider.issuer]
        assert body["scopes_supported"] == ["openid", "profile", "email"]
    first = site.rpc(None)
    assert first.status_code == 401
    assert first.headers["www-authenticate"] == (
        f'Bearer resource_metadata="{PUBLIC}/.well-known/oauth-protected-resource/mcp", scope="openid profile email"')
    expired = site.rpc(site.provider.token(exp=int(time.time()) - 60))
    assert expired.status_code == 401 and 'error="invalid_token"' in expired.headers["www-authenticate"]
    assert expired.json()["error"]["detail"] == "expired token"


# -- members, author, and roles ------------------------------------------------------------------


def test_member_signs_in_reads_and_writes_as_author(site):
    token = site.provider.token(name="Name At Provider")
    assert site.call(token, "project_list")["data"] == {"projects": ["demo", "other"]}
    result = site.create(token)
    assert result["ok"] and result["author"] == {"name": "Ana Author", "email": "ana@example.com"}
    assert site.head().author == Signature("Ana Author", "ana@example.com")
    record = site.members.list()[0]
    assert (record.issuer, record.sub) == (site.provider.issuer, "sub-ana")
    assert "/userinfo" not in site.provider.calls


def test_two_members_have_their_own_names(site):
    site.members.add("Bruno Author", "bruno@example.com")
    for user, name in (("ana", "Ana Author"), ("bruno", "Bruno Author")):
        assert site.create(site.provider.token(user))["ok"]
        assert site.head().author.name == name


def test_write_needs_the_role_of_the_project(site):
    token = site.provider.token()
    assert site.create(token)["ok"]
    before = site.head("other")
    refused = site.create(token, "other")
    assert not refused["ok"] and refused["error"]["type"] == "forbidden"
    assert "mdbind:write:other" in refused["error"]["detail"]
    assert site.head("other") == before
    assert site.call(token, "artifact_list", project="other")["ok"]


SAMPLE = {"string": "x", "integer": 1, "object": {}, "array": [], "boolean": False, "number": 1}


@pytest.mark.parametrize("command", [c for c, spec in COMMANDS.items() if spec["mutating"]])
def test_every_mutating_command_checks_the_role(site, command):
    """Also protects the commands that will be added later."""

    schema = COMMANDS[command]["parameters"]
    arguments = {name: SAMPLE.get(schema["properties"][name].get("type"), "x") for name in schema["required"]}
    head = site.head("other")
    result = site.call(site.provider.token(), command.replace(".", "_"), **{**arguments, "project": "other"})
    assert result["error"]["type"] == "forbidden"
    assert site.head("other") == head


@pytest.mark.parametrize("roles", [
    ..., None, "mdbind:write:demo", {"mdbind:write:demo": True}, [], ["mdbind:write:Demo"], ["MDBIND:write:demo"],
    ["mdbind:write:dem"], ["mdbind:write:demo2"], ["mdbind:write:demo "], [" mdbind:write:demo"], ["mdbind:write:*"],
    ["mdbind:write:"], ["*"], [["mdbind:write:demo"]], [1, None],
])
def test_other_roles_only_read(site, roles):
    token = site.provider.token(roles=roles)
    assert site.call(token, "artifact_list", project="demo")["ok"]
    assert site.create(token)["error"]["type"] == "forbidden"


def test_roles_come_from_each_token(site):
    assert site.create(site.provider.token())["ok"]
    assert site.create(site.provider.token(roles=[]))["error"]["type"] == "forbidden"
    assert "roles" not in site.members.path.read_text()


def test_accounts_that_may_not_enter(site):
    stranger = site.rpc(site.provider.token("eva"))
    assert stranger.status_code == 403 and "not a member" in stranger.json()["error"]["detail"]
    assert "www-authenticate" not in stranger.headers
    unverified = site.rpc(site.provider.token(email_verified=False))
    assert unverified.status_code == 403 and "not verified" in unverified.json()["error"]["detail"]
    assert site.rpc(site.provider.token(email_verified="true")).status_code == 403
    assert site.rpc(site.provider.token(email="ana@example.com".replace("e", "\u0435"))).status_code == 403
    assert site.rpc(site.provider.token(email="ana@example.com\n")).status_code == 403
    assert site.members.list()[0].sub is None

    assert site.rpc(site.provider.token()).status_code == 200
    second = site.rpc(site.provider.token(sub="another-account"))
    assert second.status_code == 403 and "another account" in second.json()["error"]["detail"]
    # After the first sign-in the email does not matter.
    assert site.rpc(site.provider.token(email="new@example.com", email_verified=False)).status_code == 200


def test_removed_member_is_refused_in_the_next_request(site):
    token = site.provider.token()
    assert site.rpc(token).status_code == 200
    MemberStore(site.config.data_dir).remove(site.ana.id)  # as the CLI does, in another process
    assert site.rpc(token).status_code == 403


# -- email from userinfo ---------------------------------------------------------------------------


def test_email_from_userinfo_only_at_the_first_sign_in(site):
    site.provider.userinfo = {"sub": "sub-ana", "email": "ana@example.com", "email_verified": True}
    token = site.provider.token(email=..., email_verified=...)
    for _ in range(3):
        assert site.rpc(token).status_code == 200
    assert site.provider.calls.count("/userinfo") == 1


@pytest.mark.parametrize("answer,status", [
    ({"sub": "sub-ana", "email": "ana@example.com"}, 403),
    ({"sub": "sub-ana", "email": "ana@example.com", "email_verified": False}, 403),
    ({"sub": "sub-ana"}, 403),
    ({"sub": "sub-other", "email": "ana@example.com", "email_verified": True}, 503),
    ("redirect", 503),
])
def test_bad_userinfo_is_refused_and_remembered(site, answer, status):
    site.provider.userinfo = answer
    token = site.provider.token(email=..., email_verified=...)
    for _ in range(3):
        assert site.rpc(token).status_code == status
    assert site.provider.calls.count("/userinfo") == 1
    assert "/stolen" not in site.provider.calls
    assert site.members.list()[0].sub is None


# -- hostile tokens --------------------------------------------------------------------------------


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def hs256_with_public_key(provider):
    pem = KEY.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    signed = (_b64(json.dumps({"alg": "HS256", "kid": "k1", "typ": "JWT"}).encode()) + "."
              + _b64(json.dumps(provider.claims()).encode()))
    return signed + "." + _b64(hmac.new(pem, signed.encode(), hashlib.sha256).digest())


def changed_payload(provider):
    head, _, signature = provider.token(roles=[]).split(".")
    return f"{head}.{_b64(json.dumps(provider.claims()).encode())}.{signature}"


HOSTILE = {
    "wrong signature": lambda p: p.token(key=KEY2),
    "changed payload": changed_payload,
    "unknown key": lambda p: p.token(kid="nope", key=KEY2),
    "no kid": lambda p: jwt.encode(p.claims(), KEY, algorithm="RS256"),
    "wrong issuer": lambda p: p.token(iss="https://evil.example.com"),
    "issuer with slash": lambda p: p.token(iss=p.issuer + "/"),
    "wrong audience": lambda p: p.token(aud="https://other.example.com/mcp"),
    "audience prefix": lambda p: p.token(aud=PUBLIC),
    "no audience": lambda p: p.token(aud=...),
    "no issuer": lambda p: p.token(iss=...),
    "expired": lambda p: p.token(exp=int(time.time()) - 60),
    "no expiry": lambda p: p.token(exp=...),
    "expiry is text": lambda p: p.token(exp="never"),
    "expiry is infinite": lambda p: p.token(exp=float("inf")),
    "not yet valid": lambda p: p.token(nbf=int(time.time()) + 600),
    "no sub": lambda p: p.token(sub=...),
    "empty sub": lambda p: p.token(sub=""),
    "alg none": lambda p: jwt.encode(p.claims(), None, algorithm="none", headers={"kid": "k1"}),
    "HS256 with the public key": hs256_with_public_key,
    "other algorithm for the key": lambda p: p.token(alg="RS512"),
    "other key type": lambda p: p.token(key=EC_KEY, kid="k1", alg="ES256"),
    "ID token": lambda p: p.token(aud="client-id", typ="ID"),
    "ID token with our audience": lambda p: p.token(typ="ID"),
    "refresh token": lambda p: p.token(typ="Refresh"),
    "logout token": lambda p: p.token(headers={"typ": "logout+jwt"}),
    "tied to another key": lambda p: p.token(cnf={"jkt": "x"}),
    "key in the header": lambda p: p.token(key=KEY2, kid="own", headers={"jwk": jwk(KEY2, "own")}),
    "not a JWT": lambda p: "abc",
    "three empty parts": lambda p: "..",
    "header is a list": lambda p: _b64(b"[]") + ".e30.x",
}


@pytest.mark.parametrize("name", HOSTILE)
def test_hostile_tokens_are_refused(site, name, caplog):
    caplog.set_level(logging.DEBUG)
    token = HOSTILE[name](site.provider)
    response = site.rpc(token)
    assert response.status_code == 401, response.text
    assert response.json()["error"]["type"] == "unauthorized"
    assert site.members.list()[0].sub is None
    if len(token) > 10:
        assert token not in response.text + caplog.text


def test_other_valid_tokens(site):
    for token in (
        site.provider.token(key=EC_KEY, kid="e1", alg="ES256"),
        site.provider.token(aud=["account", AUDIENCE]),
        site.provider.token(typ=..., headers={"typ": "at+jwt"}),
    ):
        assert site.rpc(token).status_code == 200


# -- two kinds of credential -------------------------------------------------------------------------


def test_bearer_token_works_beside_oauth(site):
    record, raw = TokenStore(site.config.data_dir).create("Tina", "tina@example.com")
    for project in ("demo", "other"):
        assert site.create(raw, project)["author"]["name"] == "Tina"
    assert site.client.get("/v1/projects", headers={"Authorization": f"Bearer {raw}"}).status_code == 200
    calls = len(site.provider.calls)
    assert site.rpc("mdb_wrong").status_code == 401  # never sent to the other check
    assert len(site.provider.calls) == calls
    TokenStore(site.config.data_dir).revoke(record.id)
    assert site.rpc(raw).status_code == 403


def test_v1_refuses_oauth_tokens(site):
    headers = {"Authorization": f"Bearer {site.provider.token()}"}
    assert site.rpc(site.provider.token()).status_code == 200
    for response in (
        site.client.get("/v1/projects", headers=headers),
        site.client.get("/v1/schema", headers=headers),
        site.client.post("/v1/projects", headers=headers, json={"project": "new"}),
        site.client.post("/v1/projects/demo/commands/artifact.list", headers=headers, json={}),
    ):
        assert response.status_code == 401
        assert response.json()["error"]["detail"] == "invalid token"


def test_snapshot_ticket_ends_with_the_member(site):
    data = site.call(site.provider.token(roles=[]), "memory_snapshot", project="demo")["data"]
    path, headers = data["url"].removeprefix(PUBLIC), {"X-Mdb-Ticket": data["ticket"]}
    assert site.client.get(path, headers=headers).status_code == 200
    site.members.remove(site.ana.id)
    assert site.client.get(path, headers=headers).status_code == 403


# -- provider: flood, rotation, and failures -----------------------------------------------------------


def test_false_tokens_do_not_flood_the_provider(site):
    good = site.provider.token()
    assert site.rpc(good).status_code == 200
    site.server.oauth.provider._next_fetch = 0  # the next unknown key may cause a fetch
    site.provider.calls.clear()
    site.provider.delay = 0.3
    false = [site.provider.token(key=KEY2, kid=f"false-{i}") for i in range(1000)]
    slowest, refused, done = [], [], threading.Event()

    def attack(part):
        refused.extend(site.rpc(t).status_code for t in part)

    def other_client():
        while not done.is_set():
            start = time.monotonic()
            assert site.rpc(good).status_code == 200
            slowest.append(time.monotonic() - start)

    threads = [threading.Thread(target=attack, args=(false[i::10],)) for i in range(10)]
    witness = threading.Thread(target=other_client)
    witness.start()
    [t.start() for t in threads]
    [t.join() for t in threads]
    done.set()
    witness.join()
    assert refused == [401] * 1000
    assert len(site.provider.calls) <= 2
    assert slowest and max(slowest) < 2


def test_new_key_of_the_provider(site):
    assert site.rpc(site.provider.token()).status_code == 200
    site.provider.keys = [jwk(KEY2, "k2")]
    new = site.provider.token(key=KEY2, kid="k2")
    assert site.rpc(new).status_code == 401  # inside the minimum interval
    site.server.oauth.provider._next_fetch = 0
    assert site.rpc(new).status_code == 200
    assert site.rpc(site.provider.token()).status_code == 401  # the withdrawn key


def test_provider_offline(site):
    site.members.add("Bruno", "bruno@example.com")
    assert site.rpc(site.provider.token()).status_code == 200
    site.provider.down = True
    keys = site.server.oauth.provider
    keys._next_fetch = keys._stale_at = 0
    assert site.rpc(site.provider.token()).status_code == 200  # known key, known account
    late = site.rpc(site.provider.token("bruno", email=..., email_verified=...))
    assert late.status_code == 503 and "try again" in late.json()["error"]["detail"]
    assert late.headers["retry-after"]


def test_provider_offline_since_the_start(tmp_path, provider):
    provider.down = True
    site = Site(tmp_path, provider)
    with site.client:
        assert site.rpc(provider.token()).status_code == 503
        provider.down = False
        site.server.oauth.provider._next_fetch = 0
        assert site.rpc(provider.token()).status_code == 200


@pytest.mark.parametrize("metadata", [
    {"issuer": "https://other.example.com"}, {"jwks_uri": "http://keys.example.com/x"}, {"jwks_uri": None},
])
def test_strange_metadata_is_refused(tmp_path, provider, metadata):
    provider.metadata = metadata
    site = Site(tmp_path, provider)
    with site.client:
        assert site.rpc(provider.token()).status_code == 503


# -- options ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("change,message", [
    ({"team": False}, "--team"),
    ({"public_url": None}, "--public-url"),
    ({"public_url": "http://memory.example.com"}, "https"),
    ({"public_url": "https://memory.example.com/path"}, "path"),
    ({"oauth_issuer": "http://id.example.com"}, "https"),
    ({"oauth_issuer": "https://id.example.com/?a=b"}, "query"),
    ({"oauth_issuer": ""}, "https"),
    ({"mcp": False}, "/mcp"),
])
def test_invalid_options_do_not_start(tmp_path, change, message):
    MemberStore(tmp_path).add("Ana", "ana@example.com")
    options = {"team": True, "public_url": PUBLIC, "oauth_issuer": "https://id.example.com", **change}
    config = ServerConfig(data_dir=tmp_path, **options)
    with pytest.raises(ServerConfigError, match=message):
        check_config(config, TokenStore(tmp_path))
    with pytest.raises(ServerConfigError, match=message):
        MemoryServer(config)


def test_oauth_needs_somebody_who_can_enter(tmp_path):
    config = ServerConfig(data_dir=tmp_path, team=True, public_url=PUBLIC, oauth_issuer="https://id.example.com")
    tokens, members = TokenStore(tmp_path), MemberStore(tmp_path)
    with pytest.raises(ServerConfigError, match="member"):
        check_config(config, tokens)
    ana = members.add("Ana", "ana@example.com")
    check_config(config, tokens)
    members.remove(ana.id)
    with pytest.raises(ServerConfigError):
        check_config(config, tokens)
    tokens.create("Tina", "tina@example.com")
    check_config(config, tokens)


def test_cli_refuses_incomplete_options(tmp_path):
    result = CliRunner().invoke(cli_app, ["serve", "--data", str(tmp_path), "--oauth-issuer", "https://id.example.com"])
    assert result.exit_code == 1 and "--team" in result.output


def test_without_oauth_nothing_changes(tmp_path):
    TokenStore(tmp_path).create("Tina", "tina@example.com")
    server = MemoryServer(ServerConfig(data_dir=tmp_path, team=True, public_url=PUBLIC))
    with TestClient(server.app) as client:
        response = client.post("/mcp", json={}, headers={"Authorization": "Bearer a.b.c"})
        assert response.status_code == 401 and response.headers["www-authenticate"] == "Bearer"
        assert client.get("/.well-known/oauth-protected-resource").status_code == 404
        assert client.get("/.well-known/oauth-protected-resource/mcp").status_code == 404


# -- creation of projects (B-084) --------------------------------------------------------------------

CREATE = "mdbind:create-project"
NEW = {
    "project": "garden", "template": "kanban", "language": "en", "name": "Garden",
    "constitution": {
        "constituent": "Ana",
        "choices": {"origin": "dogmatic", "purpose": "guarantee", "extension": "synthetic", "stability": "flexible"},
        "articles": {n: [{"text": f"Rule of {n}."}] for n in ("project", "people", "agents", "done", "changes")},
    },
}


def new_project(site, token, project="garden"):
    body = {**NEW, "project": project}
    shown = site.call(token, "project_preview", **body)
    return site.call(token, "project_create", **body, code=shown["data"]["code"]) if shown["ok"] else shown


def write(site, token, project):
    return site.call(token, "artifact_create", project=project, type="C", title="Card")


@pytest.mark.parametrize("roles", [
    [], ..., CREATE, ["mdbind:write:garden", "mdbind:write:demo"], ["mdbind:create-project:garden"], ["mdbind:create"],
    ["MDBIND:create-project"], ["mdbind:create-project "], ["*"], [[CREATE]],
])
def test_creation_needs_its_role(site, roles):
    token = site.provider.token(roles=roles)
    listed = site.call(token, "template_list")
    assert listed["ok"] and listed["data"]["may_create"] is False
    code = site.call(site.provider.token(roles=[CREATE]), "project_preview", **NEW)["data"]["code"]
    for refused in (site.call(token, "project_preview", **NEW), site.call(token, "project_create", **NEW, code=code)):
        assert refused["error"]["type"] == "forbidden" and CREATE in refused["error"]["detail"]
    assert site.server.store.list_projects() == ["demo", "other"]


def test_the_creator_writes_to_the_new_project_and_to_no_other(site):
    site.members.add("Bruno Author", "bruno@example.com")
    token, bruno = site.provider.token(roles=[CREATE]), site.provider.token("bruno", roles=[CREATE])
    assert site.call(token, "template_list")["data"]["may_create"] is True
    made = new_project(site, token)
    assert made["ok"] and made["author"]["email"] == "ana@example.com", made
    plain = site.provider.token(roles=[])  # the permission does not depend on the role to create
    assert write(site, plain, "garden")["ok"]
    for project in ("demo", "other", "nothing", "../garden", "garden.git/../garden", "", "a\x00b"):
        assert write(site, plain, project)["error"]["type"] == "forbidden", project
    assert write(site, bruno, "garden")["error"]["type"] == "forbidden"
    assert write(site, site.provider.token("bruno", roles=["mdbind:write:garden"]), "garden")["ok"]
    assert site.call(bruno, "artifact_list", project="garden")["ok"]
    assert new_project(site, bruno)["error"]["type"] == "project_exists"


def test_the_creator_is_not_in_the_memory(site):
    new_project(site, site.provider.token(roles=[CREATE]))
    found = site.server.store.creator("garden")
    assert found["id"] == site.ana.id and found["name"] == "Ana Author" and found["created"]
    repo = site.server.store.open_project("garden")
    assert not any(site.ana.id.encode() in data for data in repo.read_files(repo.resolve_commit(MAIN_REF)).values())
    assert site.server.store.creator("demo") is None


def test_a_removed_member_writes_to_none(site):
    token = site.provider.token(roles=[CREATE])
    new_project(site, token)
    site.members.remove(site.ana.id)
    assert site.rpc(token).status_code == 403
    site.members.add("Ana Author", "ana@example.com")  # a new member, with the same account
    assert write(site, token, "garden")["error"]["type"] == "forbidden"


def test_a_new_project_with_an_old_name_inherits_nothing(site):
    import shutil

    token = site.provider.token(roles=[CREATE])
    new_project(site, token)
    shutil.rmtree(site.config.data_dir / "projects" / "garden.git")
    site.server.store.create_project("garden", Signature("S", "s@example.com"), layout=LAYOUT)
    assert write(site, token, "garden")["error"]["type"] == "forbidden"


def test_the_administrator_sees_and_removes_the_creator(site):
    token, data = site.provider.token(roles=[CREATE]), str(site.config.data_dir)
    new_project(site, token)
    run = CliRunner().invoke
    listed = run(cli_app, ["serve", "creator", "list", "--data", data])
    assert f"garden  {site.ana.id}  Ana Author" in listed.output and "demo  -" in listed.output
    assert json.loads(run(cli_app, ["serve", "creator", "list", "--data", data, "--json"]).output)["projects"][0] == {
        "project": "demo", "creator": None}
    head = site.head("garden")
    assert run(cli_app, ["serve", "creator", "remove", "garden", "--data", data]).exit_code == 0
    assert write(site, token, "garden")["error"]["type"] == "forbidden" and site.head("garden") == head
    assert "no creator" in run(cli_app, ["serve", "creator", "remove", "garden", "--data", data]).output
    for wrong in ("nothing", "../x"):
        assert run(cli_app, ["serve", "creator", "remove", wrong, "--data", data]).exit_code == 1


def test_there_is_no_limit_of_projects_by_default(site):
    token = site.provider.token(roles=[CREATE])
    for n in range(25):
        site.server.store.create_project(f"old-{n}", Signature("Ana", "ana@example.com"), creator={"id": site.ana.id, "name": "Ana", "created": "2026-01-01"})
    assert site.call(token, "template_list")["data"]["may_create"] is True and new_project(site, token, "p1")["ok"]


def test_the_administrator_may_limit_the_projects_of_each_member(site):
    site.server.creator.member_projects = 2
    site.members.add("Bruno Author", "bruno@example.com")
    token = site.provider.token(roles=[CREATE])
    assert new_project(site, token, "p1")["ok"]
    codes = {p: site.call(token, "project_preview", **{**NEW, "project": p})["data"]["code"] for p in ("p2", "p3")}
    second = {**NEW, "project": "p2", "code": codes["p2"]}
    assert site.call(token, "project_create", **second)["ok"]
    assert site.call(token, "project_create", **second)["data"]["replayed"]  # the last one, repeated, still answers
    refused = site.call(token, "project_create", **{**NEW, "project": "p3", "code": codes["p3"]})
    assert refused["error"]["type"] == "forbidden" and "2 projects" in refused["error"]["detail"]
    assert "limit" in new_project(site, token, "p4")["error"]["detail"]
    assert site.call(token, "template_list")["data"]["may_create"] is False
    assert new_project(site, site.provider.token("bruno", roles=[CREATE]), "p3")["ok"]
    bearer = TokenStore(site.config.data_dir).create("Ana Author", "ana@example.com")[1]
    assert all(new_project(site, bearer, f"t{n}")["ok"] for n in range(3))  # bearer tokens create as before


def test_v1_refuses_the_tokens_of_the_provider_for_creation(site):
    headers = {"Authorization": f"Bearer {site.provider.token(roles=[CREATE])}"}
    for answer in (site.client.post("/v1/project-previews", headers=headers, json=NEW),
                   site.client.post("/v1/projects", headers=headers, json={**NEW, "code": "x"}),
                   site.client.get("/v1/templates", headers=headers)):
        assert answer.status_code == 401
