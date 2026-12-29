"""B-070 (S42-T05): sign-in and sessions of the dashboard, against the false provider."""

import base64
import hashlib
import json
import logging
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

pytest.importorskip("mcp")
pytest.importorskip("starlette")
pytest.importorskip("jwt")
from starlette.testclient import TestClient  # noqa: E402

from mdbind.platform.dashboard_session import (  # noqa: E402
    MAX_SESSIONS_EACH, HideCodes, SESSION_SECONDS, SIGN_IN_SECONDS, Sessions, safe_next)
from mdbind.platform.git import Signature  # noqa: E402
from mdbind.platform.server import MemoryServer, ServerConfig, ServerConfigError  # noqa: E402

from .test_platform_oauth import KEY2, PUBLIC, FakeProvider  # noqa: E402

CLIENT = "mdbind-dashboard"
ORIGIN = {"origin": PUBLIC}
SESSION, VISIT = "__Host-mdb_session", "__Host-mdb_signin"


class SignInProvider(FakeProvider):
    """The false provider, with a token endpoint that checks PKCE as a real one."""

    def __init__(self):
        super().__init__()
        self.codes, self.changes, self.answer_changes, self.forms = {}, {}, {}, []
        provider = self

        class Tokens(BaseHTTPRequestHandler):
            def do_POST(self):
                form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()).items()}
                provider.forms.append(form)
                status, body = provider.exchange(form)
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args):
                pass

        self.tokens = ThreadingHTTPServer(("127.0.0.1", 0), Tokens)
        self.metadata = {"token_endpoint": f"http://127.0.0.1:{self.tokens.server_port}/token",
                         "authorization_endpoint": f"{self.base}/authorize"}
        threading.Thread(target=self.tokens.serve_forever, args=(0.01,), daemon=True).start()

    def approve(self, address, user="ana"):
        """The person signs in; returns the query of the way back."""

        query = {k: v[0] for k, v in parse_qs(urlsplit(address).query).items()}
        assert query["code_challenge_method"] == "S256" and query["client_id"] == CLIENT and query["response_type"] == "code"
        assert query["redirect_uri"] == f"{PUBLIC}/signin/callback"
        code = f"code-{len(self.codes)}"
        self.codes[code] = (user, query)
        return {"code": code, "state": query["state"], "iss": self.issuer}

    def exchange(self, form):
        user, query = self.codes.pop(form.get("code"), (None, None))
        challenge = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).decode().rstrip("=")
        if user is None or challenge != query["code_challenge"] or form["redirect_uri"] != query["redirect_uri"]:
            return 400, {"error": "invalid_grant"}
        changes = dict(self.changes)
        signing = {k: changes.pop(k) for k in ("key", "kid", "alg") if k in changes}
        claims = {"aud": CLIENT, "azp": CLIENT, "typ": "ID", "nonce": query["nonce"], "roles": ..., **changes}
        return 200, {"id_token": self.token(user, **signing, **claims), "access_token": self.token(user), **self.answer_changes}


@pytest.fixture()
def provider():
    fake = SignInProvider()
    yield fake
    for server in (fake.http, fake.tokens):
        server.shutdown()
        server.server_close()


class Site:
    def __init__(self, tmp_path, provider):
        self.provider = provider
        self.server = MemoryServer(ServerConfig(
            data_dir=tmp_path / "data", team=True, public_url=PUBLIC, oauth_issuer=provider.issuer, dashboard_client_id=CLIENT))
        self.server.store.create_project("secret-plan", Signature("S", "s@example.com"), files={"a.md": b"# Hidden\n"})
        self.ana = self.server.members.add("Ana Author", "ana@example.com")
        self.record, self.token = self.server.tokens.create("Rui", "rui@example.com")
        self.client = self.browser()

    def browser(self):
        return TestClient(self.server.app, base_url=PUBLIC, follow_redirects=False)

    def start(self, client=None, query=""):
        answer = (client or self.client).get(f"/signin/account{query}")
        assert answer.status_code == 303, answer.text
        return answer.headers["location"]

    def back(self, query, client=None):
        return (client or self.client).get("/signin/callback", params=query)

    def enter(self, user="ana", client=None, query=""):
        return self.back(self.provider.approve(self.start(client, query), user), client)

    def enter_token(self, client=None, headers=ORIGIN, **form):
        return (client or self.client).post("/signin/token", data={"token": self.token, **form}, headers=headers)

    def inside(self, client=None):
        return (client or self.client).get("/").status_code == 200


@pytest.fixture()
def site(tmp_path, provider):
    return Site(tmp_path, provider)


# -- without a session -----------------------------------------------------------------------------


def test_without_a_session_nothing_is_told(site):
    for path in ("/", "/p/secret-plan", "/p/secret-plan/documents", "/p/secret-plan/doc/a.md", "/p/secret-plan/item/B-001",
                 "/p/none", "/p/none/documents"):
        answer = site.client.get(path)
        assert answer.status_code == 303 and answer.headers["location"].startswith("/signin"), path
        assert not answer.content and "etag" not in answer.headers
    page = site.client.get("/signin")
    assert page.status_code == 200 and "secret-plan" not in page.text and "/signin/account" in page.text
    assert page.headers["cache-control"] == "no-store"
    for value in ("x", "", "é", "a" * 5000):
        assert site.client.get("/", headers={"cookie": f"{SESSION}={value}".encode()}).status_code == 303


def test_no_address_looks_like_an_attack_to_a_proxy(site):
    """Nginx Proxy Manager ("block common exploits") refuses a query with ``name=/x/``."""

    rule = re.compile(r"[a-zA-Z0-9_]=/([a-z0-9_.]//?)+|[a-zA-Z0-9_]=(\.\.//?)+|[a-zA-Z0-9_]=https?://")
    first = site.client.get("/p/secret-plan/documents").headers["location"]
    assert first == "/signin?next=%2Fp%2Fsecret-plan%2Fdocuments"
    page = site.client.get(first).text
    links = [*re.findall(r'href="([^"]+)"', page), site.client.get(first + "&lang=en").headers["location"]]
    assert any("/signin/account?next=" in link for link in links) and any("lang=" in link for link in links)
    for link in [first, *links]:
        assert not rule.search(link), link


def test_a_session_opens_only_the_dashboard(site):
    assert site.enter().status_code == 303 and site.inside()
    assert site.client.get("/v1/projects").status_code == 401
    assert site.client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 401
    assert site.client.get("/", headers={"authorization": f"Bearer {site.token}"}).status_code == 200  # the cookie, not the token
    assert site.browser().get("/", headers={"authorization": f"Bearer {site.token}"}).status_code == 303


# -- account ---------------------------------------------------------------------------------------


def test_sign_in_with_an_account(site):
    answer = site.enter(query="?next=/p/secret-plan/documents")
    assert answer.status_code == 303 and answer.headers["location"] == "/p/secret-plan/documents"
    cookies = answer.headers.get_list("set-cookie")
    session = next(c for c in cookies if c.startswith(SESSION))
    assert all(part in session for part in ("HttpOnly", "Secure", "SameSite=lax", "Path=/", f"Max-Age={SESSION_SECONDS}"))
    assert any(c.startswith(VISIT) and "Max-Age=0" in c for c in cookies)
    page = site.client.get("/p/secret-plan/documents")
    assert page.status_code == 200 and "Hidden" in page.text and "Ana Author" in page.text
    assert page.headers["cache-control"] == "no-store"
    assert site.server.members.list()[0].sub == "sub-ana"  # tied, as at /mcp
    assert "client_secret" not in site.provider.forms[0]


def refused(site, answer, status=401):
    assert answer.status_code == status, answer.text
    assert 'role="alert"' in answer.text and SESSION not in answer.headers.get("set-cookie", "")
    assert not site.inside()


@pytest.mark.parametrize("change", [
    {"state": "other"}, {"state": ""}, {"code": ""}, {"code": "x" * 5000}, {"code": "unknown"}, {"iss": "https://evil.example"},
    {"error": "access_denied"}, {"state": "é"},
])
def test_wrong_ways_back(site, change):
    refused(site, site.back({**site.provider.approve(site.start()), **change}))


@pytest.mark.parametrize("changes", [
    {"nonce": "other"}, {"nonce": ...}, {"nonce": 1}, {"aud": "other-client"}, {"aud": f"{PUBLIC}/mcp"}, {"azp": "other-client"},
    {"aud": [CLIENT, "x"], "azp": ...}, {"typ": "Bearer"}, {"typ": "Refresh"}, {"exp": 1}, {"exp": ...}, {"iss": "https://evil.example"},
    {"sub": ""}, {"sub": ...}, {"key": KEY2}, {"kid": "unknown"}, {"key": "a" * 32, "alg": "HS256"},
])
def test_wrong_id_tokens(site, changes):
    site.provider.changes = changes
    refused(site, site.enter())


def test_a_code_and_a_state_work_once(site):
    first = site.browser()
    query = site.provider.approve(site.start(first))
    kept = first.cookies[VISIT]
    assert site.back(query, first).status_code == 303
    again = site.browser()
    again.cookies.set(VISIT, kept)
    refused(site, site.back({**query, "code": "code-9"}, again))
    assert len(site.provider.forms) == 1  # the provider was not asked again


def test_the_way_back_belongs_to_one_browser_and_one_time(site, monkeypatch):
    query = site.provider.approve(site.start(site.browser()))
    refused(site, site.back(query))  # another browser: nobody signs a victim in to another account
    query = site.provider.approve(site.start())
    body, signature = site.client.cookies[VISIT].split(".")
    forged = json.loads(base64.urlsafe_b64decode(body))
    forged["next"] = "https://evil.example"
    site.client.cookies.clear()
    site.client.cookies.set(VISIT, base64.urlsafe_b64encode(json.dumps(forged).encode()).decode() + "." + signature)
    refused(site, site.back(query))
    late = site.browser()
    query, real = site.provider.approve(site.start(late)), time.time
    kept = late.cookies[VISIT]
    late.cookies.clear()
    late.cookies.set(VISIT, kept)  # without its age: the server must not depend on the browser to forget it
    monkeypatch.setattr("mdbind.platform.dashboard_session.time.time", lambda: real() + SIGN_IN_SECONDS + 1)
    asked = len(site.provider.forms)
    refused(site, site.back(query, late))
    assert len(site.provider.forms) == asked  # refused by the server, before the provider


def test_who_may_enter(site):
    refused(site, site.enter("eva"), 403)
    assert "member list" in site.enter("eva").text
    site.provider.changes = {"email_verified": False}
    assert "not verified" in site.enter().text
    site.provider.changes = {}
    assert site.enter().status_code == 303
    site.provider.changes = {"sub": "sub-other"}
    other = site.browser()
    assert "another account" in site.enter(client=other).text and not site.inside(other)


def test_provider_that_does_not_answer(site):
    query = site.provider.approve(site.start())
    site.provider.metadata["token_endpoint"] = "http://127.0.0.1:1/token"
    site.server.oauth.provider._metadata = None
    refused(site, site.back(query), 503)
    site.provider.down, site.server.oauth.provider._metadata = True, None
    assert site.client.get("/signin/account").status_code == 503
    assert site.enter_token().status_code == 303  # the token does not depend on the provider


@pytest.mark.parametrize("answer", [{"id_token": None}, {"id_token": 3}, {"access_token": None}, {"id_token": "a.b.c"}])
def test_strange_answers_of_the_provider(site, answer):
    site.provider.answer_changes = answer
    refused(site, site.enter())


def test_another_address_of_the_server_goes_to_the_public_one(site):
    answer = site.client.get("/signin/account?next=/p/secret-plan", headers={"host": "10.0.0.1:8765"})
    assert answer.headers["location"] == f"{PUBLIC}/signin/account?next=%2Fp%2Fsecret-plan" and VISIT not in answer.headers.get("set-cookie", "")


# -- token -----------------------------------------------------------------------------------------


def test_sign_in_with_a_token(site):
    answer = site.enter_token(next="/p/secret-plan/documents")
    assert answer.status_code == 303 and answer.headers["location"] == "/p/secret-plan/documents"
    assert site.inside() and site.token not in str(answer.headers) and site.token not in site.client.get("/").text


def test_wrong_tokens(site):
    for token in ("", "mdb_x", "x" * 100, site.token[:-1], "é"):
        answer = site.enter_token(token=token)
        refused(site, answer)
        assert not token or token not in answer.text
    refused(site, site.enter_token(token="x" * 5000), 413)
    refused(site, site.client.post("/signin/token", content=b"&" * 50, headers=ORIGIN))


@pytest.mark.parametrize("headers", [
    {}, {"origin": "https://evil.example"}, {"origin": "null"}, {"origin": f"{PUBLIC}.evil.example"},
    {"origin": PUBLIC.replace("https", "http")}, {"sec-fetch-site": "cross-site"}, {"sec-fetch-site": "same-site"},
])
def test_posts_of_other_sites(site, headers):
    refused(site, site.enter_token(headers=headers), 403)
    assert site.enter_token().status_code == 303
    assert site.client.post("/signout", headers=headers).status_code == 403 and site.inside()


# -- life of a session -----------------------------------------------------------------------------


def test_sign_out_ends_the_session_in_the_server(site):
    site.enter()
    kept = site.client.cookies[SESSION]
    answer = site.client.post("/signout", headers=ORIGIN)
    assert answer.headers["location"] == "/signin?out=1" and not site.inside()
    copy = site.browser()
    copy.cookies.set(SESSION, kept)
    assert not site.inside(copy)
    assert "again=1" in site.client.get("/signin?out=1").text
    assert "prompt=login" in site.start(query="?again=1") and "prompt" not in site.start()


def test_removed_members_and_revoked_tokens_lose_access_at_once(site):
    site.enter()
    other = site.browser()
    site.enter_token(other)
    assert site.inside() and site.inside(other)
    site.server.members.remove(site.ana.id)
    assert not site.inside() and site.inside(other)
    site.server.tokens.revoke(site.record.id)
    assert not site.inside(other)


def test_a_new_sign_in_changes_the_session(site):
    site.enter_token()
    old = site.client.cookies[SESSION]
    site.enter_token()
    copy = site.browser()
    copy.cookies.set(SESSION, old)
    assert site.client.cookies[SESSION] != old and not site.inside(copy)


def test_sessions_expire_and_are_limited(site):
    now = [0.0]
    sessions = Sessions(site.server.tokens, site.server.members, clock=lambda: now[0])
    values = [sessions.start(site.record.id, "Rui", is_member=False) for _ in range(MAX_SESSIONS_EACH + 1)]
    assert sessions.get(values[0]) is None and all(map(sessions.get, values[1:]))
    assert not any(v in repr(sessions._open) for v in values)  # only hashes are kept
    now[0] = SESSION_SECONDS
    assert not any(map(sessions.get, values))


# -- addresses, options, and logs ------------------------------------------------------------------


@pytest.mark.parametrize("value", [
    "https://evil.example", "//evil.example", "/\\evil.example", "/p//evil.example", "javascript:alert(1)", "/p/x\r\nSet-Cookie: a=b",
    "/p/../v1", "/signout", "/p/x?lang=en", "p/x", "", None, "/p/" + "a" * 600, "/p/x\n",
])
def test_only_pages_of_the_dashboard_open_after_the_sign_in(value):
    assert safe_next(value) == "/"
    assert safe_next("/p/demo/doc/a%20b.md") == "/p/demo/doc/a%20b.md"


def test_options(tmp_path, provider):
    base = {"data_dir": tmp_path, "dashboard_client_id": CLIENT}
    oauth = {"team": True, "public_url": PUBLIC, "oauth_issuer": provider.issuer}
    for options in ({}, {"team": True}, {**oauth, "dashboard": False}, {**oauth, "dashboard_client_id": " "}):
        with pytest.raises(ServerConfigError):
            MemoryServer(ServerConfig(**{**base, **options}))
    without = TestClient(MemoryServer(ServerConfig(data_dir=tmp_path, **oauth)).app, base_url=PUBLIC, follow_redirects=False)
    page = without.get("/signin").text
    assert "/signin/account" not in page and 'name="token"' in page
    assert without.get("/signin/account").status_code == without.get("/signin/callback").status_code == 404


def test_a_team_without_https_can_enter_with_a_token(tmp_path):
    server = MemoryServer(ServerConfig(data_dir=tmp_path, team=True))
    _, token = server.tokens.create("Rui", "rui@example.com")
    client = TestClient(server.app, base_url="http://10.0.0.5:8765", follow_redirects=False)
    answer = client.post("/signin/token", data={"token": token}, headers={"origin": "http://10.0.0.5:8765"})
    assert answer.status_code == 303 and "Secure" not in answer.headers["set-cookie"]
    assert client.get("/").status_code == 200


def test_no_secret_in_the_log(site, caplog):
    caplog.set_level("DEBUG", logger="mdbind")
    query = site.provider.approve(site.start())
    visit = site.client.cookies[VISIT]
    site.back(query)
    site.enter_token()
    site.provider.changes = {"nonce": "x"}
    site.enter(client=site.browser())
    for secret in (query["code"] + '"', query["state"], visit, site.token, site.client.cookies[SESSION]):
        assert secret not in caplog.text


def test_the_access_log_hides_the_code():
    record = logging.LogRecord("uvicorn.access", 20, "", 0, '%s - "%s %s HTTP/%s" %d', ("ip", "GET", "/signin/callback?code=abc", "1.1", 303), None)
    assert HideCodes().filter(record) and record.getMessage() == 'ip - "GET /signin/callback?... HTTP/1.1" 303'
    other = logging.LogRecord("uvicorn.access", 20, "", 0, "%s", ("/p/x?lang=en",), None)
    assert HideCodes().filter(other) and other.getMessage() == "/p/x?lang=en"


def test_the_language_can_change_after_an_error(site):
    page = site.enter_token(token="x", next="/p/secret-plan")
    link = re.search(r'href="([^"]*lang=pt-BR)"', page.text).group(1).replace("&amp;", "&")
    answer = site.client.get(link)
    assert link.startswith("/signin?") and answer.headers["location"] == "/signin?next=%2Fp%2Fsecret-plan"


def test_the_sign_in_page_speaks_portuguese(site):
    page = site.client.get("/signin?next=/p/x", headers={"accept-language": "pt-BR"}).text
    assert "Entrar com a minha conta" in page and re.search(r'name="next" value="/p/x"', page)
    answer = site.client.get("/signin?lang=en&next=/p/x")
    assert answer.headers["location"] == "/signin?next=%2Fp%2Fx"
