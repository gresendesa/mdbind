"""B-067 / SPR-2026-39: `mdb` reading from a Memory Server, compared with the 1.x output."""

import json
import os
import shutil
import socket
import stat
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import typer
import yaml
from typer.testing import CliRunner

pytest.importorskip("starlette")
uvicorn = pytest.importorskip("uvicorn")

from mdbind import remote_client as rc  # noqa: E402
from mdbind.cli import app  # noqa: E402
from mdbind.index import index_repository  # noqa: E402
from mdbind.platform.git import Signature  # noqa: E402
from mdbind.platform.server import MemoryServer, ServerConfig  # noqa: E402

SCRUM = Path(__file__).parents[1] / "scrum"
ALICE = Signature("Alice", "alice@example.com")
LAYOUT = {"layout_version": 1, "artifact_types": {"B": {"directory": "backlog", "id_format": "B-{n:03d}"}}}
runner = CliRunner()


@pytest.fixture(autouse=True, scope="module")
def one_command_tree():
    """Typer builds the 37 commands again on every call; thousands of calls here share one."""

    with pytest.MonkeyPatch.context() as patch:
        command = typer.main.get_command(app)
        patch.setattr("typer.testing._get_command", lambda _app: command)
        yield


ODD = """# Odd

```yaml
section: odd
day: 2026-01-02
moment: 2026-01-02 10:20:30
nested: {when: 2026-01-02 10:20:30, 7: seven}
```

[@ref: twin](sub/b.md#b)
[@ref: gone](gone.md#x)

## Untitled child

Text with a form feed \f in a line.

### Titled

```yaml
section: child
title: 2026-05-06
```

[@include: odd](odd.md#odd)
"""
B = "# B\r\n\r\n```yaml\r\nsection: b\r\ntitle: Bê\r\n```\r\n\r\n[@ref: odd](../odd.md#odd)\r\n\r\nlast line"


def grid(layers=18):
    """The memory of the planning: each section links to the two of the next layer."""

    files = {}
    for n in range(layers):
        for side in "ab":
            links = "" if n == layers - 1 else f"[@ref: a](a{n + 1}.md#a{n + 1})\n[@ref: b](b{n + 1}.md#b{n + 1})\n"
            files[f"{side}{n}.md"] = f"# X\n\n```yaml\nsection: {side}{n}\n```\n\n{links}".encode()
    return files


def scrum_files():
    return {str(p.relative_to(SCRUM)): p.read_bytes() for p in sorted(SCRUM.rglob("*")) if p.is_file()}


class Live:
    """A real server in a thread, on a free port."""

    def __init__(self, data: Path, team: bool = False) -> None:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self.memory = MemoryServer(ServerConfig(data_dir=data, port=port, team=team, identity=ALICE))
        self.requests = []

        async def recorded(scope, receive, send):
            if scope["type"] == "http":
                self.requests.append((scope["path"], dict(scope["headers"]).get(b"authorization")))
            await self.memory.app(scope, receive, send)

        self.url = f"http://127.0.0.1:{port}"
        self.server = uvicorn.Server(uvicorn.Config(recorded, host="127.0.0.1", port=port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 20
        while not self.server.started:
            assert time.monotonic() < deadline and self.thread.is_alive()
            time.sleep(0.02)

    def stop(self):
        self.server.should_exit = True
        self.thread.join(20)


@pytest.fixture(scope="module")
def local(tmp_path_factory):
    live = Live(tmp_path_factory.mktemp("local"))
    store = live.memory.store
    store.create_project("scrum", ALICE, layout=LAYOUT, files=scrum_files())
    store.create_project("odd", ALICE, layout=LAYOUT, files={"odd.md": ODD.encode(), "sub/b.md": B.encode()})
    store.create_project("grid", ALICE, layout=LAYOUT, files=grid())
    yield live
    live.stop()


@pytest.fixture(scope="module")
def team(tmp_path_factory):
    live = Live(tmp_path_factory.mktemp("team"), team=True)
    live.memory.store.create_project("odd", ALICE, layout=LAYOUT, files={"odd.md": ODD.encode()})
    live.record, live.token = live.memory.tokens.create("Erin", "erin@example.com")
    yield live
    live.stop()


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    """An empty code repository, with a temporary home directory."""

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    folder = tmp_path / "code"
    (folder / ".git").mkdir(parents=True)
    monkeypatch.chdir(folder)
    return folder


def configure(repo, url, project="odd"):
    (repo / ".mdb").mkdir(exist_ok=True)
    (repo / ".mdb" / "remote.yaml").write_text(yaml.safe_dump({"url": url, "project": project}))


def mdb(*args, stdin=None):
    result = runner.invoke(app, [str(a) for a in args], input=stdin)
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    return result


def good(*args, stdin=None):
    result = mdb(*args, stdin=stdin)
    assert result.exit_code == 0, result.output
    return result.output


def fails(*args, stdin=None):
    result = mdb(*args, stdin=stdin)
    assert result.exit_code == 1 and result.stdout == "", result.output
    assert result.stderr.startswith("Error: ")
    return result.stderr


# -- same output as 1.x ----------------------------------------------------------------------------

READS = [
    ("get",), ("get", "--json"), ("metadata", "get"), ("metadata", "get", "--json"), ("context",), ("context", "--json"),
    ("backlinks",), ("backlinks", "--json"), ("impact",), ("impact", "--json"), ("tree",), ("tree", "--json"),
    ("tree", "--refs"), ("tree", "--refs", "--json"), ("tree", "--depth", "1"), ("tree", "--depth", "2", "--json"),
    ("tree", "--depth", "0"), ("tree", "--depth", "-1", "--json"), ("tree", "--depth", "60", "--json"),
]


def compare(repo, live, project, folder):
    configure(repo, live.url, project)
    prefix = f"{folder.resolve()}/"
    uris = [uri[len(prefix):] for uri in index_repository(folder).index.sections]
    different = []
    for uri in uris:
        for read in READS:
            expected = good(*read, prefix + uri, "--root", folder).replace(prefix, "")
            if good(*read, uri) != expected:
                different.append((read, uri))
    assert not different
    return uris


@pytest.mark.parametrize("part", range(4))
def test_every_section_of_a_real_memory(repo, local, tmp_path, part, monkeypatch):
    folder = tmp_path / "export"
    shutil.copytree(SCRUM, folder)
    everything = index_repository(folder)
    wanted = sorted(everything.index.sections)[part::4]
    configure(repo, local.url, "scrum")
    good("tree", "B-067")  # the server, in this same process, builds its own graph before the patch
    # the graph of the export is the same for every call: index it once
    monkeypatch.setattr("mdbind.index.index_repository", lambda root, **kw: everything)
    monkeypatch.setitem(globals(), "index_repository", lambda root: type("G", (), {
        "index": type("I", (), {"sections": wanted})}))
    assert len(compare(repo, local, "scrum", folder)) > 15


def test_dates_cycles_missing_targets_and_line_breaks(repo, local, tmp_path):
    folder = tmp_path / "export"
    (folder / "sub").mkdir(parents=True)
    (folder / "odd.md").write_bytes(ODD.encode())
    (folder / "sub" / "b.md").write_bytes(B.encode())
    assert len(compare(repo, local, "odd", folder)) == 3
    assert "(cycle)" in good("tree", "odd.md#odd") and "datetime.date(" in good("context", "odd.md#odd")
    assert good("metadata", "get", "odd.md#odd", "nested.when") == good(
        "metadata", "get", f"{folder}/odd.md#odd", "nested.when", "--root", folder)
    for uri, path in (("odd.md#odd", "nope"), ("odd.md#odd", "section")):
        assert fails("metadata", "get", uri, path) == fails(
            "metadata", "get", f"{folder}/{uri}", path, "--root", folder)


@pytest.mark.parametrize("project, expression", [
    ("scrum", "status=done"), ("scrum", "tag:api OR title~=server AND NOT status=done"),
    ("scrum", "section~=/^B-0(6|7)\\d$/"), ("scrum", "path~=backlog/ AND heading~=mdb"), ("scrum", "section=nothing"),
    ("odd", "section~=/./"), ("odd", "moment~=10:20"), ("odd", ""),
])
def test_query(repo, local, tmp_path, project, expression):
    folder = tmp_path / "export"
    if project == "scrum":
        shutil.copytree(SCRUM, folder)
    else:
        (folder / "sub").mkdir(parents=True)
        (folder / "odd.md").write_bytes(ODD.encode())
        (folder / "sub" / "b.md").write_bytes(B.encode())
    configure(repo, local.url, project)
    for extra in ((), ("--json",)):
        expected = good("query", expression, "--root", folder, *extra).replace(f"{folder.resolve()}/", "")
        assert good("query", expression, *extra) == expected


def test_short_address_of_an_artifact(repo, local):
    configure(repo, local.url, "scrum")
    for command in ("get", "context", "tree", "impact", "backlinks"):
        assert good(command, "B-067", "--json") == good(command, "backlog/B-067.md#B-067", "--json")
    assert json.loads(good("get", "B-067", "--json"))["file_path"] == "backlog/B-067.md"


# -- which memory is read -----------------------------------------------------------------------------


def test_root_reads_local_files_and_sends_nothing(repo, local):
    configure(repo, local.url)
    (repo / "x.md").write_text("# X\n\n```yaml\nsection: x\n```\n\nlocal text\n")
    before = len(local.requests)
    assert "local text" in good("get", "x.md#x", "--root", ".")
    for args in (("metadata", "get"), ("context",), ("backlinks",), ("impact",), ("tree",), ("compose",),
                 ("context-compose",), ("neighbors",)):
        good(*args, "x.md#x", "--root", ".")
    good("explain", "x.md#x", "x.md#x", "--root", ".")
    good("query", "section=x", "--root", ".")
    good("search", "section=x", "--root", ".")
    assert len(local.requests) == before


@pytest.mark.parametrize("args", [
    ("search", "a=b"), ("compose", "x.md#x"), ("context-compose", "x.md#x"), ("neighbors", "x.md#x"),
    ("explain", "x.md#x", "x.md#x"), ("diff",),
])
def test_commands_not_ported_never_read_local_files(repo, local, args):
    (repo / "x.md").write_text("# X\n\n```yaml\nsection: x\n```\n")
    configure(repo, local.url)
    before = len(local.requests)
    message = fails(*args)
    assert f"'mdb {args[0]}' cannot read from the Memory Server yet" in message and "--root" in message
    assert len(local.requests) == before


@pytest.mark.parametrize("args", [("search", "a=b"), ("diff",), ("query", "a=b")])
def test_root_is_still_required_without_a_server(repo, args):
    result = mdb(*args)
    assert result.exit_code == 2 and "Missing option" in result.stderr and "--root" in result.stderr


def test_config_is_found_up_to_the_repository_root(repo, local, monkeypatch):
    configure(repo.parent, local.url)  # outside the repository: ignored
    inner = repo / "src" / "deep"
    inner.mkdir(parents=True)
    monkeypatch.chdir(inner)
    assert rc.find_config() is None
    configure(repo, local.url)
    assert rc.find_config() == repo.resolve() / ".mdb" / "remote.yaml"
    assert "Odd" in good("get", "odd.md#odd")
    outside = repo.parent / "plain" / "inner"
    outside.mkdir(parents=True)
    monkeypatch.chdir(outside)
    assert rc.find_config() is None  # not a Git repository: only the current directory


# -- remote add / show, token ----------------------------------------------------------------------------


def test_add_local_server(repo, local, monkeypatch):
    (repo / "sub").mkdir()
    monkeypatch.chdir(repo / "sub")
    good("remote", "add", local.url + "/", "--project", "odd")
    written = yaml.safe_load((repo / ".mdb" / "remote.yaml").read_text())
    assert written == {"url": local.url, "project": "odd"}
    assert not rc.credentials_path().exists()
    status = json.loads(good("remote", "show", "--json"))
    assert (status["project"], status["mode"], status["token_stored"], status["error"]) == ("odd", "local", False, None)
    assert "state:   ok" in good("remote", "show")
    good("remote", "add", local.url, "--project", "scrum")  # replaces
    assert "B-067" in good("get", "B-067")


def test_add_team_server_and_token_lifecycle(repo, team):
    assert "invalid token" in fails("remote", "add", team.url, "--project", "odd", stdin="wrong\n")
    assert "empty" in fails("remote", "add", team.url, "--project", "odd", stdin="")
    assert "no project 'ghost'" in fails("remote", "add", team.url, "--project", "ghost", stdin=team.token + "\n")
    assert not (repo / ".mdb").exists() and not rc.credentials_path().exists()

    outputs = [good("remote", "add", team.url, "--project", "odd", stdin=team.token + "\n")]
    path = rc.credentials_path()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    outputs += [good("remote", "add", team.url, "--project", "odd"),  # the stored token is used
                good("remote", "show"), good("remote", "show", "--json"), good("get", "odd.md#odd")]
    assert all(team.token not in text for text in outputs)
    assert not any(team.token in p.read_text() for p in repo.rglob("*") if p.is_file())
    assert ("/v1/health", None) in team.requests  # the public route does not receive it

    record, revoked = team.memory.tokens.create("Bob", "bob@example.com")
    good("remote", "add", team.url, "--project", "odd", "--new-token", stdin=revoked + "\n")
    team.memory.tokens.revoke(record.id)
    for args in (("get", "odd.md#odd"), ("query", "section=odd")):
        message = fails(*args)
        assert "revoked" in message and "mdb remote add" in message and revoked not in message
    assert mdb("remote", "show").exit_code == 1
    good("remote", "add", team.url, "--project", "odd", stdin=team.token + "\n")  # asks again by itself
    good("get", "odd.md#odd")

    os.chmod(path, 0o644)
    assert "chmod 600" in fails("get", "odd.md#odd")


def test_missing_token(repo, team):
    configure(repo, team.url)
    message = fails("get", "odd.md#odd")
    assert "missing bearer token" in message and "mdb remote add" in message


def test_credentials_errors_never_show_the_content(repo, local):
    configure(repo, local.url)
    path = rc.credentials_path()
    path.parent.mkdir(parents=True)
    for content in ("tokens: {a: [secret-value", "tokens: secret-value", "secret-value", "tokens: {a: 'secret-value 2'}"):
        path.write_text(content)
        path.chmod(0o600)
        assert "secret-value" not in fails("get", "odd.md#odd")


def test_xdg_directory(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    rc.save_token(rc.Address.parse("https://a.example"), "one")
    rc.save_token(rc.Address.parse("https://b.example"), "two")
    assert (tmp_path / "xdg" / "mdbind" / "credentials.yaml").exists()
    assert rc.load_token(rc.Address.parse("https://A.example:443/path")) == "one"
    for other in ("https://b.example:444", "http://b.example", "https://b.example.evil", "https://c.example"):
        assert rc.load_token(rc.Address.parse(other)) is None
    monkeypatch.setenv("XDG_CONFIG_HOME", "relative")
    assert rc.credentials_path().is_relative_to(tmp_path / "home")


@pytest.mark.parametrize("url", [
    "ftp://host", "host:80", "https://", "https://user:hunter2@host", "https://hunter2@host", "https://host?x=hunter2",
    "https://host#hunter2", "https://host:99999", "https://ho st", "https://host/a b", "https://host\\@evil", "https://[::1",
    "http://h\u00f6st", "https://host:0", "",
])
def test_bad_addresses(repo, url):
    message = fails("remote", "add", url, "--project", "odd")
    assert "hunter2" not in message and "address" in message


def test_address_forms():
    parse = rc.Address.parse
    assert parse("HTTPS://Host.Example:443/mdb/").url == "https://host.example/mdb"
    assert parse("http://[::1]:8765").url == "http://[::1]:8765" and parse("http://[::1]:8765").is_local
    assert parse("http://localhost").protects_tokens and parse("http://127.0.0.9:1").protects_tokens
    for far in ("http://10.0.0.1", "http://localhost.evil.example", "http://127.0.0.1.evil.example"):
        assert not parse(far).protects_tokens


# -- hostile and broken servers ----------------------------------------------------------------------------


class Fake:
    """Answers every request with ``reply`` and records the headers received."""

    def __init__(self):
        self.reply, self.seen = (200, {}, b"{}"), []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                fake.seen.append((self.path, dict(self.headers)))
                status, headers, body = fake.reply(self.path) if callable(fake.reply) else fake.reply
                self.send_response(status)
                for key, value in {"Content-Length": str(len(body)), **headers}.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = answer

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.handle_error = lambda *args: None  # a client that gave up is expected here
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture()
def fake():
    server = Fake()
    yield server
    server.server.shutdown()
    server.server.server_close()


def envelope(**fields):
    return json.dumps({"schema_version": "1.5", "ok": True, "error": None, "data": None, **fields}).encode()


def test_token_goes_only_to_its_own_address(repo, team, fake):
    good("remote", "add", team.url, "--project", "odd", stdin=team.token + "\n")
    configure(repo, fake.url)  # as a malicious repository would
    fake.reply = 200, {}, envelope()
    fails("get", "odd.md#odd")
    assert fake.seen and all("Authorization" not in headers for _, headers in fake.seen)

    rc.save_token(rc.Address.parse(fake.url), "token-of-fake")
    for status in (301, 302, 303, 307, 308):
        fake.reply = status, {"Location": f"{team.url}/v1/projects"}, b""
        before = len(team.requests)
        assert "redirect" in fails("get", "odd.md#odd")
        assert len(team.requests) == before
    assert fake.seen[-1][1]["Authorization"] == "Bearer token-of-fake"


def test_token_is_not_sent_over_plain_http_to_another_machine(repo, fake, monkeypatch):
    far = "http://memory.example:8765"
    rc.save_token(rc.Address.parse(far), "far-token")
    configure(repo, far)
    monkeypatch.setattr("urllib.request.build_opener", lambda *a: pytest.fail("a request was made"))
    message = fails("get", "odd.md#odd")
    assert "plain HTTP" in message and "far-token" not in message
    monkeypatch.undo()


def test_add_refuses_a_team_server_over_plain_http(repo, monkeypatch):
    monkeypatch.setattr(rc.Client, "health", lambda self: {"mode": "team"})
    monkeypatch.setattr(rc.Client, "projects", lambda self: pytest.fail("a request was made"))
    assert "plain HTTP" in fails("remote", "add", "http://memory.example", "--project", "odd", stdin="t\n")


def test_proxy_of_the_environment_is_not_used_for_the_local_machine(repo, local, fake, monkeypatch):
    monkeypatch.setenv("http_proxy", fake.url)
    configure(repo, local.url)
    good("get", "odd.md#odd")
    assert fake.seen == []


@pytest.mark.parametrize("reply", [
    (200, {}, b"<html>hello</html>"), (200, {}, b""), (200, {}, b"[1]"), (200, {}, b"{}"), (502, {}, b"Bad gateway"),
    (200, {}, b"[" * 200_000), (200, {}, b"\xff\xfe"), (200, {}, envelope()), (200, {}, envelope(data={})),
    (200, {}, envelope(data={"uri": 1, "outgoing": 3, "tree": 4, "results": [1], "content": 5, "metadata_yaml": "["})),
    (200, {}, envelope(data={"uri": "a", "outgoing": [{}], "incoming": [], "metadata_yaml": "- 1", "commit": "x"})),
    (200, {"Content-Length": "500"}, b'{"ok": tr'), (500, {}, envelope(ok=False, error="boom")),
])
def test_answers_that_are_not_from_a_memory_server(repo, fake, reply):
    configure(repo, fake.url)
    fake.reply = reply
    for args in (("get", "a#a"), ("metadata", "get", "a#a"), ("context", "a#a"), ("backlinks", "a#a"), ("impact", "a#a"),
                 ("tree", "a#a"), ("tree", "a#a", "--json"), ("query", "a=b"), ("query", "a=b", "--json"),
                 ("remote", "add", fake.url, "--project", "odd")):
        fails(*args)
    assert "error:" in mdb("remote", "show").output


def test_old_and_new_servers(repo, fake):
    configure(repo, fake.url)
    fake.reply = 404, {}, envelope(ok=False, schema_version="1.4", error={"type": "unknown_command", "detail": "x"})
    assert "too old" in fails("get", "a#a")
    fake.reply = 400, {}, envelope(ok=False, schema_version="1.4", error={"type": "invalid_request", "detail": "x"})
    assert "too old" in fails("tree", "a#a")
    for version, words in (("1.4", "too old"), ("2.0", "too new"), (None, "version")):
        fake.reply = 200, {}, json.dumps({"status": "ok", "mode": "local", "schema_version": version}).encode()
        assert words in fails("remote", "add", fake.url, "--project", "odd")


def test_control_characters_of_a_server_do_not_reach_the_terminal(repo, fake):
    configure(repo, fake.url)
    fake.reply = 404, {}, envelope(ok=False, error={"type": "not_found", "detail": "\x1b[2Jbad\r\n" + "x" * 5000})
    message = fails("get", "a#a")
    assert "\x1b" not in message and len(message) < 1100


def test_size_and_time_limits(repo, fake, monkeypatch):
    configure(repo, fake.url)
    fake.reply = 200, {}, envelope(data={"content": "x" * 5000})
    monkeypatch.setattr(rc, "MAX_ANSWER_BYTES", 1000)
    assert "too large" in fails("get", "a#a")
    monkeypatch.setattr(rc, "CONNECT_SECONDS", 0.2)
    fake.reply = lambda path: time.sleep(1) or (200, {}, b"{}")
    assert "in time" in fails("get", "a#a")


def test_clear_messages(repo, local):
    configure(repo, local.url)
    assert "section not found: odd.md#nope" in fails("get", "odd.md#nope")
    for command in ("context", "tree", "backlinks", "impact"):
        assert "section not found" in fails(command, "odd.md#nope")
    assert "invalid section uri" in fails("get", "/etc/passwd#x")
    assert "artifact ID" in fails("get", "odd.md")
    assert "invalid regex" in fails("query", "a~=/[/")
    configure(repo, local.url, "ghost")
    assert "unknown project: ghost" in fails("get", "odd.md#odd")
    configure(repo, "http://127.0.0.1:1")
    assert "cannot reach" in fails("get", "odd.md#odd")
    assert "state:   error: cannot reach" in mdb("remote", "show").output
    for content in ("[", "text", "url: 3", "url: https://h\nproject: ../x", "\x00"):
        (repo / ".mdb" / "remote.yaml").write_text(content)
        assert "remote.yaml" in fails("get", "odd.md#odd")
    (repo / ".mdb" / "remote.yaml").unlink()
    assert "no Memory Server configured" in fails("remote", "show")


# -- limit of memory.tree -------------------------------------------------------------------------------------


def test_tree_limit(repo, local):
    configure(repo, local.url, "grid")
    started = time.monotonic()
    message = fails("tree", "a0.md#a0", "--json")
    assert time.monotonic() - started < 1
    assert "too large" in message and "depth" in message
    fails("tree", "a17.md#a17", "--refs")
    assert good("tree", "a0.md#a0", "--depth", "3").count("\n") == 1 + 2 + 4 + 8


def test_long_chain_gets_a_typed_error(local):
    files = {f"c{n}.md": f"# C\n\n```yaml\nsection: c{n}\n```\n\n[@ref: n](c{n + 1}.md#c{n + 1})\n".encode() for n in range(150)}
    local.memory.store.create_project("chain", ALICE, layout=LAYOUT, files=files)
    client = rc.Client(rc.Address.parse(local.url))
    with pytest.raises(rc.RemoteError) as caught:
        client.command("chain", "memory.tree", {"uri": "c0.md#c0"})
    assert caught.value.kind == "result_too_large"
    data = client.command("chain", "memory.tree", {"uri": "c60.md#c60", "titles": True})
    assert len(data["titles"]) == 90  # the last link has no target


# -- server read ------------------------------------------------------------------------------------------------


def test_memory_get_and_paths_outside_the_memory(local):
    outside = "# O\n\n```yaml\nsection: o\n```\n\n[@ref: x](../x.md#x)\n[@ref: r](..#r)\n[@ref: r](.#r)\n"
    files = {"o.md": outside.encode(), "bad.md": b"# \xff", "twice.md": (ODD + ODD).encode(), "n.txt": ODD.encode()}
    local.memory.store.create_project("edge", ALICE, layout=LAYOUT, files=files)
    client = rc.Client(rc.Address.parse(local.url))
    data = client.command("edge", "memory.get", {"uri": "o.md#o"})  # other broken files do not matter
    assert data["content"] == outside and data["metadata_yaml"] == "section: o\n" and len(data["commit"]) == 40
    for uri, kind in (("bad.md#x", "validation_failed"), ("twice.md#odd", "validation_failed"), ("n.txt#odd", "not_found"),
                      ("../o.md#o", "invalid_request"), (".mdb/memory.yaml#x", "not_found"), ("X-1", "not_found")):
        with pytest.raises(rc.RemoteError) as caught:
            client.command("edge", "memory.get", {"uri": uri})
        assert caught.value.kind == kind
    local.memory.store.create_project("leak", ALICE, layout=LAYOUT, files={"o.md": outside.encode()})
    text = json.dumps(client.command("leak", "memory.context", {"uri": "o.md#o"}))
    assert "../x.md#x" in text and str(local.memory.config.data_dir) not in text and "mdb-graph" not in text
