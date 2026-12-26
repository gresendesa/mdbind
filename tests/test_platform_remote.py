"""B-076: remote Git repository of a memory: push, retries, divergence, clone, credentials."""

import base64
import http.server
import json
import logging
import os
import shutil
import subprocess
import threading
import time

import pytest
from typer.testing import CliRunner

pytest.importorskip("starlette")
if not shutil.which("git"):
    pytest.skip("needs the git binary as remote server", allow_module_level=True)

import httpx  # noqa: E402
from dulwich.objects import Blob, Commit, Tree  # noqa: E402
from dulwich.repo import Repo  # noqa: E402

from mdbind.cli import app as cli_app  # noqa: E402
from mdbind.platform.commands import CommandRequest  # noqa: E402
from mdbind.platform.git import CommitMutation, Signature  # noqa: E402
from mdbind.platform.git_dulwich import DulwichGitRepository  # noqa: E402
from mdbind.platform.migration import MigrationError, clone_memory  # noqa: E402
from mdbind.platform.remote import (  # noqa: E402
    DivergedError, Remote, RemoteConfig, RemoteConfigError, RemoteError, RemoteStore, parse_url, sync_status,
)
from mdbind.platform.remote_sync import RemoteSync  # noqa: E402
from mdbind.platform.server import MemoryServer, ServerConfig  # noqa: E402
from mdbind.platform.service import MemoryCommandService  # noqa: E402
from mdbind.platform.store import MAIN_REF, MemoryStore  # noqa: E402

from .test_platform_mcp import LAYOUT, SERVER_ID, Running, env as mcp_env, mcp_session  # noqa: E402

TOKEN = "tok-SECRET-0123456789"
OUTSIDER = Signature("Outsider", "out@example.com")
runner = CliRunner()


class GitHttp:
    """Smart HTTP Git server (git http-backend) with basic authentication."""

    def __init__(self, root, port=0):
        self.root, outer = root, self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _go(self):
                if self.headers.get("Authorization") != "Basic " + base64.b64encode(f"git:{TOKEN}".encode()).decode():
                    self.send_response(401)
                    self.send_header("WWW-Authenticate", 'Basic realm="git"')
                    self.end_headers()
                    return
                if self.headers.get("Transfer-Encoding") == "chunked":
                    body = b""
                    while size := int(self.rfile.readline(), 16):
                        body += self.rfile.read(size)
                        self.rfile.readline()
                    self.rfile.readline()
                else:
                    body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                path, _, query = self.path.partition("?")
                environ = {**os.environ, "GIT_PROJECT_ROOT": str(outer.root), "GIT_HTTP_EXPORT_ALL": "1",
                           "PATH_INFO": path, "QUERY_STRING": query, "REQUEST_METHOD": self.command,
                           "CONTENT_TYPE": self.headers.get("Content-Type", ""), "CONTENT_LENGTH": str(len(body)),
                           "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", ""),
                           "GIT_PROTOCOL": self.headers.get("Git-Protocol", ""), "REMOTE_USER": "git"}
                out = subprocess.run(["git", "http-backend"], input=body, env=environ, capture_output=True).stdout
                head, _, payload = out.partition(b"\r\n\r\n")
                headers = dict(line.split(": ", 1) for line in head.decode().split("\r\n"))
                self.send_response(int(headers.pop("Status", "200")[:3]))
                for item in headers.items():
                    self.send_header(*item)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST = _go

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def url(self, name="memory.git"):
        return f"http://127.0.0.1:{self.port}/{name}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture()
def git_http(tmp_path):
    root = tmp_path / "provider"
    DulwichGitRepository.init_bare(root / "memory.git")
    server = GitHttp(root)
    yield server
    server.close()


@pytest.fixture()
def memory(tmp_path):
    store = MemoryStore(tmp_path / "data")
    store.create_project("demo", SERVER_ID, layout=LAYOUT)
    return store, MemoryCommandService(store)


@pytest.fixture()
def config(tmp_path, git_http):
    token = tmp_path / "token"
    token.write_text(TOKEN + "\n")
    token.chmod(0o600)
    return RemoteConfig(git_http.url(), token_file=str(token))


def write(service, title="Item"):
    result = service.execute(CommandRequest(
        "artifact.create", {"project": "demo", "type": "B", "title": title}, author=SERVER_ID))
    assert result.ok, result.error
    return result.new_commit


def provider(git_http):
    return DulwichGitRepository(git_http.root / "memory.git")


def outside_commit(git_http):
    repo = provider(git_http)
    head = repo.head(MAIN_REF)
    commit = repo.create_commit(CommitMutation(head, "outside", {"outside.md": b"x\n"}, OUTSIDER))
    repo.compare_and_swap_ref(MAIN_REF, head, commit)
    return commit


def wait_state(store, expected, timeout=15):
    deadline = time.time() + timeout
    while (status := sync_status(store, "demo"))["state"] != expected:
        assert time.time() < deadline, status
        time.sleep(0.02)
    return status


@pytest.fixture()
def syncing(memory):
    started = []

    def start():
        sync = RemoteSync(memory[0], interval=0.05, first_delay=0.05, max_delay=0.2)
        memory[1].on_commit = sync.notify
        sync.start()
        started.append(sync)
        return sync

    yield start
    for sync in started:
        sync.stop()


# -- configuration and credentials -----------------------------------------------------------------


@pytest.mark.parametrize("url", [
    "", "https://", "https://host", "https://host/", "file:///etc/passwd", "/tmp/repo.git", "ext::sh -c id",
    "git://host/r.git", "http://example.com/r.git", f"https://git:{TOKEN}@host/r.git", f"https://{TOKEN}@host/r.git",
    f"ssh://git:{TOKEN}@host/r.git", f"https://host/r.git?token={TOKEN}", f"https://host/r.git#{TOKEN}",
    "-oProxyCommand=id:repo", "ssh://-oProxyCommand=id/repo", "git@-oProxyCommand=id:repo", "-x@host:repo",
    "git@host:-repo", "git@host:a b", "git@host:repo\n", "https://host:99999/r.git", "https://ho\u202est/r.git",
    f"git:{TOKEN}@host:repo",
])
def test_unsafe_urls_are_refused_without_repeating_them(url):
    with pytest.raises(RemoteConfigError) as error:
        parse_url(url)
    assert TOKEN not in str(error.value)


@pytest.mark.parametrize("url", [
    "https://git.example.com/team/memory.git", "https://host:8443/r", "ssh://git@host:2222/srv/r.git",
    "git@github.com:org/repo.git", "host:repo.git", "http://127.0.0.1:3000/r.git",
])
def test_common_urls_are_accepted(url):
    assert parse_url(url).host


@pytest.mark.parametrize("options", [
    {"branch": "../x"}, {"branch": "a..b"}, {"branch": "-x"}, {"branch": "x.lock"}, {"branch": "a b"},
    {"ssh_key": "/k"}, {"token_env": TOKEN}, {"token_env": "A", "token_file": "/x"}, {"username": "a:b"},
])
def test_invalid_options_are_refused(options):
    with pytest.raises(RemoteConfigError):
        RemoteConfig("https://host/r.git", **options).validate()


def test_ssh_options_are_refused_when_wrong():
    for options in ({"ssh_key": "/home/me/.ssh/id.pub"}, {"token_file": "/x"}):
        with pytest.raises(RemoteConfigError):
            RemoteConfig("git@host:r.git", **options).validate()


def test_token_sources(tmp_path, monkeypatch):
    path = tmp_path / "token"
    config = RemoteConfig("https://host/r.git", token_file=str(path))
    with pytest.raises(RemoteConfigError):
        config.token()  # absent
    path.write_text(TOKEN)
    path.chmod(0o644)
    with pytest.raises(RemoteConfigError, match="chmod 600"):
        config.token()
    path.chmod(0o600)
    assert config.token() == TOKEN
    path.write_text(f"{TOKEN}\nX-Header: injected")
    with pytest.raises(RemoteConfigError) as error:
        config.token()
    assert TOKEN not in str(error.value)
    by_env = RemoteConfig("https://host/r.git", token_env="MDB_TEST_REMOTE")
    with pytest.raises(RemoteConfigError):
        by_env.token()
    monkeypatch.setenv("MDB_TEST_REMOTE", TOKEN)
    assert by_env.token() == TOKEN


def test_configuration_is_private_and_holds_only_a_reference(memory, config):
    store, _ = memory
    remotes = RemoteStore(store.data_dir)
    remotes.set("demo", config)
    path = store.data_dir / "remotes" / "demo.json"
    assert path.stat().st_mode & 0o077 == 0 and TOKEN not in path.read_text()
    assert remotes.projects() == ["demo"] and remotes.get("demo") == config
    path.write_text("{broken")
    assert sync_status(store, "demo")["state"] == "failed"
    assert remotes.remove("demo") and not remotes.remove("demo")
    assert sync_status(store, "demo")["state"] == "not_configured"


# -- one push --------------------------------------------------------------------------------------


def test_push_sends_the_same_commits_and_a_repeat_sends_nothing(memory, config, git_http):
    store, service = memory
    repo = store.open_project("demo")
    for _ in range(2):
        head = write(service)
        Remote(config).push(repo, head)
        assert Remote(config).head() == head == provider(git_http).resolve_commit(MAIN_REF)
        Remote(config).push(repo, head)
    subprocess.run(["git", "-C", git_http.root / "memory.git", "fsck", "--strict"], check=True, capture_output=True)


@pytest.mark.parametrize("local_moves", [True, False])
def test_outside_commit_is_never_overwritten(memory, config, git_http, local_moves):
    store, service = memory
    repo = store.open_project("demo")
    head = write(service)
    Remote(config).push(repo, head)
    outside = outside_commit(git_http)
    if local_moves:
        head = write(service)
    with pytest.raises(DivergedError) as error:
        Remote(config).push(repo, head)
    assert error.value.remote_commit == outside == provider(git_http).resolve_commit(MAIN_REF)


def test_outside_commit_during_the_push_is_not_overwritten(memory, config, git_http, monkeypatch):
    store, service = memory
    repo = store.open_project("demo")
    Remote(config).push(repo, write(service))
    head, original, made = write(service), DulwichGitRepository.is_ancestor, []

    def racing(self, *args):
        answer = original(self, *args)
        made.append(outside_commit(git_http))  # right after our check
        return answer

    monkeypatch.setattr(DulwichGitRepository, "is_ancestor", racing)
    with pytest.raises(RemoteError) as error:
        Remote(config).push(repo, head)
    assert error.value.kind == "unavailable"  # tried again, and then seen as divergence
    assert provider(git_http).resolve_commit(MAIN_REF) == made[0]


def test_a_refusal_by_the_provider_is_reported(memory, config, git_http):
    store, service = memory
    hook = git_http.root / "memory.git" / "hooks" / "pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    with pytest.raises(RemoteError, match="hook declined") as error:
        Remote(config).push(store.open_project("demo"), write(service))
    assert error.value.kind == "refused"


def test_wrong_token_and_missing_repository(config, git_http, tmp_path):
    with pytest.raises(RemoteError, match="not found") as error:
        Remote(RemoteConfig(git_http.url("none.git"), token_file=config.token_file)).head()
    assert error.value.kind == "refused"
    (tmp_path / "token").write_text("wrong-token")
    with pytest.raises(RemoteError, match="refused the credential") as error:
        Remote(config).head()
    assert "wrong-token" not in str(error.value)


def test_ssh_runs_with_strict_options_and_no_shell_injection(memory, tmp_path, monkeypatch):
    """A stand-in 'ssh' records its arguments and runs the remote command locally."""

    store, service = memory
    DulwichGitRepository.init_bare(tmp_path / "provider" / "memory.git")
    fake = tmp_path / "bin" / "ssh"
    fake.parent.mkdir()
    fake.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {tmp_path}/args\nfor last; do :; done\nexec sh -c "$last"\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:{os.environ['PATH']}")
    config = RemoteConfig(f"ssh://git@host:2222{tmp_path}/provider/memory.git", ssh_key="/keys/id one")
    head = write(service)
    Remote(config).push(store.open_project("demo"), head)
    assert Remote(config).head() == head
    args = (tmp_path / "args").read_text().splitlines()
    assert {"BatchMode=yes", "StrictHostKeyChecking=yes", "IdentitiesOnly=yes", "/keys/id one", "2222"} <= set(args)
    assert "git@host" in args
    marker = tmp_path / "injected"
    with pytest.raises(RemoteError):
        Remote(RemoteConfig(f"git@host:x';touch${{IFS}}{marker};'")).head()
    assert not marker.exists()


def test_ssh_failures_are_classified(tmp_path, monkeypatch):
    fake = tmp_path / "ssh"
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    for message, kind in (("ssh: connect to host h port 22: Connection timed out", "unavailable"),
                          ("Host key verification failed.", "refused"),
                          ("git@h: Permission denied (publickey).", "refused")):
        fake.write_text(f"#!/bin/sh\necho '{message}' >&2\nexit 255\n")
        fake.chmod(0o755)
        with pytest.raises(RemoteError) as error:
            Remote(RemoteConfig("git@h:r.git")).head()
        assert error.value.kind == kind and message.rstrip(".") in str(error.value)


# -- background synchronization ----------------------------------------------------------------------


def test_writes_continue_while_the_provider_is_down_and_are_pushed_later_even_after_a_restart(
    memory, config, git_http, syncing
):
    store, service = memory
    RemoteStore(store.data_dir).set("demo", config)
    first = syncing()
    assert wait_state(store, "up_to_date")["pending_commits"] == 0
    port = git_http.port
    git_http.close()
    for _ in range(3):
        head = write(service)
    deadline = time.time() + 10
    while not (status := sync_status(store, "demo"))["error"]:
        assert time.time() < deadline
        time.sleep(0.02)
    assert status["state"] == "pending" and status["pending_commits"] == 3
    first.stop()

    back = GitHttp(git_http.root, port)
    try:
        syncing()  # a new process finds what is pending by comparing commits
        assert wait_state(store, "up_to_date")["remote_commit"] == head
        assert provider(git_http).resolve_commit(MAIN_REF) == head
    finally:
        back.close()


def test_divergence_stops_pushes_and_recovers_when_resolved(memory, config, git_http, syncing):
    store, service = memory
    RemoteStore(store.data_dir).set("demo", config)
    syncing()
    good = wait_state(store, "up_to_date")["head"]
    outside = outside_commit(git_http)
    head = write(service)
    status = wait_state(store, "diverged")
    assert status["remote_commit"] == outside and "outside" in status["error"]
    head = write(service)  # writes are still accepted
    time.sleep(0.5)
    assert provider(git_http).resolve_commit(MAIN_REF) == outside
    provider(git_http).compare_and_swap_ref(MAIN_REF, outside, good)  # the operator restores the branch
    assert wait_state(store, "up_to_date")["remote_commit"] == head


def test_a_fixed_credential_or_configuration_is_picked_up(memory, config, git_http, tmp_path, syncing):
    store, _ = memory
    (tmp_path / "token").write_text("wrong")
    RemoteStore(store.data_dir).set("demo", config)
    syncing()
    assert "credential" in wait_state(store, "failed")["error"]
    (tmp_path / "token").write_text(TOKEN)
    wait_state(store, "up_to_date")


# -- transports, end to end ---------------------------------------------------------------------------


def test_mcp_write_reaches_the_remote_and_the_token_appears_nowhere(tmp_path, git_http, config, caplog):
    caplog.set_level(logging.DEBUG)
    server = MemoryServer(ServerConfig(data_dir=tmp_path / "data", identity=SERVER_ID))
    server.store.create_project("demo", SERVER_ID, layout=LAYOUT)
    RemoteStore(server.store.data_dir).set("demo", config)
    outputs = []
    with Running(server) as running:
        async def flow(client):
            made = await client.call_tool("artifact_create", {"project": "demo", "type": "B", "title": "Shared"})
            return made, await client.call_tool("memory_sync_status", {"project": "demo"})

        made, status = (mcp_env(r) for r in mcp_session(running)(flow))
        outputs += [made, status]
        wait_state(server.store, "up_to_date")
        assert provider(git_http).resolve_commit(MAIN_REF) == made["new_commit"]
        (tmp_path / "token").write_text(TOKEN + "x")  # now refused by the provider
        httpx.post(f"{running.base}/v1/projects/demo/commands/artifact.create", json={"type": "B", "title": "T"})
        wait_state(server.store, "failed")
        over_http = httpx.post(f"{running.base}/v1/projects/demo/commands/memory.sync_status", json={}).json()
        assert over_http["data"]["state"] == "failed" and over_http["data"]["pending_commits"] == 1
        outputs.append(over_http)
        cli = runner.invoke(cli_app, ["serve", "remote", "status", "--data", str(tmp_path / "data"), "--project", "demo"])
        assert "failed" in cli.output
        outputs.append(cli.output)
    secret = base64.b64encode(f"git:{TOKEN}".encode()).decode()[:-4]
    for text in [json.dumps(o) for o in outputs] + [caplog.text]:
        assert TOKEN not in text and secret not in text
    for path in (tmp_path / "data").rglob("*"):
        if path.is_file():
            assert TOKEN.encode() not in path.read_bytes(), path


# -- creating a project from a remote -------------------------------------------------------------------


def test_clone_continues_the_same_history(memory, config, git_http, tmp_path):
    store, service = memory
    write(service, "One")
    head = write(service, "Two")
    Remote(config).push(store.open_project("demo"), head)

    report = clone_memory(tmp_path / "other", "demo", config)
    assert report["head"] == head and report["commits"] == 3
    other = MemoryStore(tmp_path / "other")
    assert sync_status(other, "demo")["state"] == "up_to_date"
    result = MemoryCommandService(other).execute(CommandRequest(
        "artifact.create", {"project": "demo", "type": "B", "title": "Three"}, author=SERVER_ID))
    assert result.data["id"] == "B-003" and result.previous_commit == head
    with pytest.raises(MigrationError, match="already exists"):
        clone_memory(tmp_path / "other", "demo", config)
    assert not any((tmp_path / "other" / "tmp").iterdir())


def _raw_commit(path, entries):
    repo = Repo(str(path))
    blob = Blob.from_string(b"evil\n")
    repo.object_store.add_object(blob)
    tree = Tree()
    for parts, mode in entries:
        sha = blob.id
        for name in reversed(parts[1:]):
            inner = Tree()
            inner.add(name, 0o100644, sha)
            repo.object_store.add_object(inner)
            sha = inner.id
        tree.add(parts[0], mode, sha)
    repo.object_store.add_object(tree)
    commit = Commit()
    commit.tree, commit.message = tree.id, b"x\n"
    commit.author = commit.committer = b"X <x@example.com>"
    commit.author_time = commit.commit_time = commit.author_timezone = commit.commit_timezone = 0
    repo.object_store.add_object(commit)
    repo.refs[b"refs/heads/main"] = commit.id


@pytest.mark.parametrize("entries,message", [
    ([((b"..", b"evil.md"), 0o040000)], "unsafe file name"),
    ([((b".git", b"config"), 0o040000)], "unsafe file name"),
    ([((b"\xff.md",), 0o100644)], "unsafe file name"),
    ([((b"sub",), 0o160000)], "submodule"),
    ([((b"README.md",), 0o100644)], "mdb import"),
    ([((b".mdb", b"memory.yaml"), 0o040000)], "invalid .mdb/memory.yaml"),
])
def test_clone_refuses_hostile_or_foreign_repositories(config, git_http, tmp_path, entries, message):
    _raw_commit(git_http.root / "memory.git", entries)
    with pytest.raises(MigrationError, match=message):
        clone_memory(tmp_path / "other", "demo", config)
    assert MemoryStore(tmp_path / "other").list_projects() == []
    assert RemoteStore(tmp_path / "other").projects() == []


def test_cli_set_checks_the_remote_and_clone_reports_an_empty_one(memory, config, git_http, tmp_path):
    store, service = memory
    options = ["--data", str(store.data_dir), "--url", git_http.url(), "--token-file", config.token_file]
    empty = runner.invoke(cli_app, ["serve", "remote", "clone", "--project", "new", *options])
    assert empty.exit_code == 1 and "no branch 'main'" in empty.output
    done = runner.invoke(cli_app, ["serve", "remote", "set", "--project", "demo", *options])
    assert done.exit_code == 0, done.output
    assert runner.invoke(cli_app, ["serve", "remote", "remove", "--data", str(store.data_dir), "--project", "demo"]).exit_code == 0
    Remote(config).push(store.open_project("demo"), write(service))
    outside_commit(git_http)
    foreign = runner.invoke(cli_app, ["serve", "remote", "set", "--project", "demo", *options])
    assert foreign.exit_code == 1 and "Nothing was saved" in foreign.output
    assert RemoteStore(store.data_dir).get("demo") is None
    secret = runner.invoke(cli_app, ["serve", "remote", "set", "--project", "demo", "--data", str(store.data_dir),
                                     "--url", f"https://{TOKEN}@host/r.git"])
    assert secret.exit_code == 1 and TOKEN not in secret.output
