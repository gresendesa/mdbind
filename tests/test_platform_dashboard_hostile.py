"""B-070 (S42-T06): texts made to stop the server, big projects, adapters of others, and no writes."""

import random
import re
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest
import yaml

pytest.importorskip("starlette")
from starlette.testclient import TestClient  # noqa: E402

from mdbind.platform.dashboard_data import MAX_METADATA, MAX_ROWS, HistoryCache, file_entries  # noqa: E402
from mdbind.platform.dashboard_text import MAX_FORMATTED, Language  # noqa: E402
from mdbind.platform.git import CommitMutation, NotFoundError  # noqa: E402
from mdbind.platform.server import MemoryServer, ServerConfig  # noqa: E402
from mdbind.platform.store import MAIN_REF  # noqa: E402

from .test_platform_dashboard_pages import EN, LIA, PT, TEMPLATES, card, site  # noqa: E402, F401

HOSTILE = "<script>alert(1)</script><img src=x onerror=alert(1)>"


def heads(site):
    return {p: site.store.open_project(p).resolve_commit(MAIN_REF) for p in site.store.list_projects()}


# -- texts made to be slow -------------------------------------------------------------------------


@pytest.mark.parametrize("piece", ["[", "- a\n", "# a\n", "|a", "a\n-\n", "*a **a "])
def test_a_very_long_text_is_shown_whole_and_quickly(site, piece):
    site.template("default")
    text = "# Long\n\n" + piece * (1_000_000 // len(piece)) + "\n\n" + HOSTILE + " THE END"
    site.commit("default", {"backlog/long.md": text.encode(), "CONSTITUTION.md": text.encode()})
    for path in ("/p/default/doc/backlog/long.md", "/p/default/constitution"):
        start = time.monotonic()
        answer = site.client.get(path, headers=EN)
        assert time.monotonic() - start < 10, path  # it took minutes
        assert answer.status_code == 200 and "without formatting" in answer.text and "THE END" in answer.text
        assert "<script>alert" not in answer.text and "<img" not in answer.text


def test_the_limit_is_far_from_real_texts(site):
    site.template("default")
    text = "# Rules\n\n" + "## Part\n\nA sentence with **weight** and a [link](a.md).\n\n" * 1000
    assert 50_000 < len(text) < MAX_FORMATTED
    site.commit("default", {"CONSTITUTION.md": text.encode()})
    assert "<strong>weight</strong>" in site.client.get("/p/default/constitution").text


@pytest.mark.parametrize("text", [
    "# a\n" * 250_000,
    "".join(f"{'#' * (n % 6 + 1)} a\n" for n in range(200_000)),
    "* **DEC-1:** x\n" * 60_000,
    "- ID: DEC-1\n" * 60_000,
    "## D\n\n```yaml\nid: DEC-1\n```\n\n" * 9_000,
    "## D\n\n```yaml\nsection: x\n```\n\n" * 30_000,
    "## D\n\n```yaml\nid: DEC-1\n" + "k: v\n" * 150_000 + "```\n",
])
def test_files_with_too_many_records(text):
    start = time.monotonic()
    assert len(file_entries(text, "DEC", ["Decision"])) <= MAX_ROWS
    assert time.monotonic() - start < 10


def test_metadata_of_any_size(site):
    site.template("default")
    body = "# B-900 - Big\n\n```yaml\nsection: B-900\nstatus: todo\n" + "".join(f"k{n}: v\n" for n in range(90_000)) + "```\n"
    assert len(body) > MAX_METADATA
    site.commit("default", {"backlog/B-900.md": body.encode()})
    start = time.monotonic()
    text = site.text("/p/default/backlog", EN)
    assert time.monotonic() - start < 5
    assert "1 item is waiting" in text and "Big" in text  # the first keys are used


# -- numbers ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["pending", "Done", "''", "[done]", "7", "{a: b}"])
def test_a_status_unknown_to_the_template_never_disappears(site, status):
    site.template("default")
    site.template("kanban")
    site.commit("default", {"backlog/B-901.md": f"# B-901 - Odd\n\n```yaml\nsection: B-901\nstatus: {status}\n```\n".encode()})
    site.commit("kanban", {"cards/C-901.md": card("C-901", "Odd card", status=yaml.safe_load(status))})
    text = site.text("/p/default/backlog", EN)
    assert "0 done, 0 in progress, and 1 with no known status" in text and "Odd" in text
    assert "no known status" in site.text("/p/kanban/board", EN) and "Odd card" in site.text("/p/kanban/people", EN)


# -- many readers and big histories ----------------------------------------------------------------


def test_many_people_at_once_read_the_history_once(site, monkeypatch):
    site.template("default")
    calls, real = [], HistoryCache._read

    def slow(self, *args):
        calls.append(1)
        time.sleep(0.3)
        return real(self, *args)

    monkeypatch.setattr(HistoryCache, "_read", slow)
    dashboard = next(r.endpoint.__self__ for r in site.client.app.routes if r.path == "/").dashboard
    language = Language("en", datetime.now(timezone.utc))
    with ThreadPoolExecutor(8) as pool:
        pages = list(pool.map(lambda _: dashboard.page("default", "backlog", language), range(8)))
    assert len(calls) == 1 and len({html for _, html in pages}) == 1


def test_slow_pages_leave_the_other_transports_alone(site, monkeypatch):
    """A page never takes a thread of ``/v1``, even with more readers than threads."""

    import anyio
    import httpx

    site.template("default")
    gate = threading.Event()
    dashboard = next(r.endpoint.__self__ for r in site.client.app.routes if r.path == "/").dashboard
    monkeypatch.setattr(dashboard, "projects", lambda language: (gate.wait(20), (200, "x"))[1])
    done = []

    async def main():
        transport = httpx.ASGITransport(app=site.client.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8765") as client, anyio.create_task_group() as group:
            async def page():
                done.append((await client.get("/")).status_code)
            for _ in range(60):
                group.start_soon(page)
            await anyio.sleep(0.3)
            with anyio.fail_after(5):
                answer = await client.post("/v1/projects/default/commands/artifact.list", json={})
            assert answer.status_code == 200 and not done
            gate.set()

    try:
        anyio.run(main)
    finally:
        gate.set()
    assert done == [200] * 60


def test_changed_paths_equal_those_of_dulwich(site):
    """Our comparison of folders keeps the last ones in memory; the result must be the same."""

    site.template("default")
    repo, rng = site.store.open_project("default"), random.Random(7)
    names = ["a", "b.md", "a/x.md", "a/y/z.md", "a/y/w.md", "a.b/c", "é/ç.md", "a-b", "deep/1/2/3/4.md"]
    commit = repo.resolve_commit(MAIN_REF)
    chain, files = [commit], set()
    for step in range(80):
        name = rng.choice(names)
        clash = {f for f in files if f.startswith(name + "/") or name.startswith(f + "/")}
        gone = [*clash, *([rng.choice(sorted(files))] if files and rng.random() < 0.4 else [])]
        change = {**{g: None for g in gone}, name: str(rng.randint(0, 5)).encode()}
        gone = {g: None for g in gone}
        for part in filter(None, (gone, {name: change[name]})):  # a file and a folder with its name: two commits
            commit = repo.create_commit(CommitMutation(parent_commit=commit, message="x", files=part, author=LIA))
            chain.append(commit)
        files = (files - set(gone)) | {name}
    store = repo._repo.object_store
    for _ in range(300):
        old, new = rng.choice([None, *chain]), rng.choice(chain)
        trees = [store[c.encode()].tree if c else None for c in (old, new)]
        expected = {p.decode() for pair, _, _ in store.tree_changes(*trees) for p in pair if p}
        assert repo.changed_paths(old, new) == tuple(sorted(expected))
    for path in ("", "a/", "/backlog", "nothing", "CONSTITUTION.md/x", "../x"):
        with pytest.raises(NotFoundError):
            repo.read_blob(chain[0], path)


# -- nothing is written ----------------------------------------------------------------------------


@pytest.mark.parametrize("team", [False, True])
def test_no_method_at_any_address_writes(site, team):
    site.template("default")
    server = MemoryServer(ServerConfig(data_dir=site.data, team=team))
    client = TestClient(server.app, base_url="http://127.0.0.1:8765", follow_redirects=False)
    if team:
        _, token = server.tokens.create("Lia", "lia@example.com")
        assert client.post("/signin/token", data={"token": token}, headers={"origin": "http://127.0.0.1:8765"}).status_code == 303
    before = heads(site)
    paths = ["/", "/p/default", "/p/default/backlog", "/p/default/item/B-001", "/p/default/doc/decisions.md", "/p/default/constitution",
             "/_dashboard/dashboard.css", "/signin", "/signin/token", "/signout", "/p/new", "/p/default/doc/new.md"]
    for method in ("GET", "HEAD", "OPTIONS", "PUT", "PATCH", "DELETE", "POST", "PROPFIND"):
        for path in paths:
            answer = client.request(method, path, content=b"x=1")
            assert answer.status_code < 500, (method, path)
            if method not in ("GET", "HEAD", "POST"):
                assert answer.status_code in (404, 405), (method, path)
    assert heads(site) == before


def test_pages_are_the_same_without_the_projection(site):
    site.template("default")
    site.template("kanban")
    paths = ["/p/default/sprint", "/p/default/backlog", "/p/default/documents", "/p/kanban/board", "/p/kanban/flow"]

    def pages():
        client = TestClient(MemoryServer(ServerConfig(data_dir=site.data)).app, base_url="http://127.0.0.1:8765")
        assert client.post("/v1/projects/default/commands/artifact.list", json={}).status_code == 200
        return [re.sub(r"<footer>.*?</footer>", "", client.get(p, headers=PT).text, flags=re.S) for p in paths]

    first = pages()
    caches = [p for p in site.data.iterdir() if p.name != "projects"]
    assert caches
    for path in caches:
        shutil.rmtree(path) if path.is_dir() else path.unlink()
    assert pages() == first


# -- adapters of others ----------------------------------------------------------------------------

LAB = """
interface: 1
statuses:
  brewing: {meaning: active, label: {en: Brewing, pt: Fermentando}}
  proved: {meaning: done, label: {en: Proved, pt: Provado}}
sources:
  trials: {artifacts: EXP}
pages:
  - id: bench
    title: {en: On the bench, pt: Na bancada}
    headline: {en: "{n} trials on the bench", pt: "{n} ensaios na bancada"}
    values: {n: {count: trials}}
    blocks:
      - {block: board, source: trials, columns: [brewing, proved]}
      - {block: list, source: trials}
"""


def lab(site, adapter):
    files = {f"trials/EXP-{n:03d}.md": f"# EXP-{n:03d} - Trial {n}\n\n```yaml\nsection: EXP-{n:03d}\nstatus: {s}\n```\n".encode()
             for n, s in ((1, "brewing"), (2, "proved"))}
    layout = yaml.safe_load((TEMPLATES / "default/dashboard/layout.yaml").read_text())
    kind = next(iter(layout["artifact_types"].values()))
    layout["artifact_types"] = {"EXP": {**kind, "directory": "trials"}}
    site.store.create_project("lab", LIA, layout=layout, files={**files, ".mdb/dashboard/adapter.yaml": adapter.encode()})


def test_a_method_that_mdbind_does_not_know_has_its_pages(site):
    lab(site, LAB)
    text = site.text("/p/lab/bench", PT)
    for expected in ("2 ensaios na bancada", "Fermentando", "Provado", "Trial 1", "Trial 2"):
        assert expected in text, expected
    assert "Na bancada" in site.text("/p/lab/item/EXP-001", PT)


def test_code_and_addresses_in_an_adapter_are_text(site):
    adapter = yaml.safe_load(LAB)
    page = adapter["pages"][0]
    page["title"] = {"en": HOSTILE + "{{ 7*7 }}", "pt": HOSTILE}
    page["headline"] = {"en": "{n} " + HOSTILE + " [x](https://evil.example) ![y](https://evil.example/i.png)", "pt": "x"}
    adapter["statuses"]["brewing"]["label"] = {"en": HOSTILE, "pt": HOSTILE}
    lab(site, yaml.safe_dump(adapter))
    for path in ("/p/lab/bench", "/p/lab/item/EXP-001", "/"):
        html = site.client.get(path, headers=EN).text
        assert "<script>alert" not in html and "<img" not in html and 'href="https://evil' not in html, path
        assert "49" not in html.split("<main")[0]


@pytest.mark.parametrize("raw", [
    "pages: [", "[]", "x: &a [*a]", "a" * 200_000, "\0", "!!python/object/apply:os.system [id]", "- " * 5000,
    "a0: &a0 [x]\n" + "".join(f"a{n}: &a{n} [*a{n - 1}, *a{n - 1}, *a{n - 1}, *a{n - 1}]\n" for n in range(1, 40)),
])
def test_an_adapter_that_is_not_valid_leaves_the_documents(site, raw):
    lab(site, raw)
    start = time.monotonic()
    assert site.client.get("/p/lab", headers=EN).status_code == 200
    assert "Trial" not in site.text("/p/lab/constitution", EN)
    assert site.client.get("/").status_code == 200 and time.monotonic() - start < 5


# -- pages of SPR-2026-44 --------------------------------------------------------------------------


def test_metadata_is_the_same_without_reading_the_inside_of_paragraphs():
    from markdown_it import MarkdownIt

    from mdbind import metadata

    pieces = ["# A\n", "## B `x`\n", "Title\n===\n", "> # q\n", "```yaml\nsection: a\n```\n", "~~~yaml\nsection: b\n~~~\n", "    ```yaml\n",
              "- x\n  ```yaml\n  section: a\n  ```\n", "[r]: http://x\n", "[r]: <\n", "```yaml\n", "```\n", "<div>\n", "\n", "**b\n", "| a |\n|---|\n", "#\n", "`\n"]
    chance, found = random.Random(3), 0

    def read(text):
        try:
            return metadata._find_metadata_block(text, "a")
        except (metadata.MetadataError, metadata.ParseError) as exc:
            return type(exc), str(exc)

    quick = metadata._BLOCKS
    for _ in range(1500):
        text = "".join(chance.choices(pieces, k=chance.randint(1, 12)))
        try:
            metadata._BLOCKS = MarkdownIt()
            whole = read(text)
        finally:
            metadata._BLOCKS = quick
        assert read(text) == whole, text
        found += not isinstance(whole, tuple)
    assert found > 50


@pytest.mark.parametrize("name", ["everything cites everything", "ids", "links", "cycle", "decisions", "names"])
def test_memories_made_to_be_slow_or_strange_in_the_new_pages(site, name):
    site.template("default")
    every = " ".join(f"B-{n:03d}" for n in range(1, 151))
    item = lambda n, meta="", body="": f"# B-{n:03d} - T\n\n```yaml\nsection: B-{n:03d}\nstatus: todo\n{meta}\n```\n\n{body}\n".encode()  # noqa: E731
    files = {
        "everything cites everything": {f"backlog/B-{n:03d}.md": item(n, body=every) for n in range(1, 151)},
        "ids": {"docs/x.md": b"# x\n\n" + b"B-001 " * 150_000}, "links": {"docs/x.md": b"# x\n\n" + b"[a](../backlog/B-001.md) " * 40_000},
        "cycle": {f"backlog/B-{n:03d}.md": item(n, f"dependencies: [B-{n % 90 + 1:03d}]") for n in range(1, 91)},
        "decisions": {"decisions.md": b"# D\n\n" + b"".join(b"- ID: DEC-%04d\n- Decision: x DEC-%04d B-001\n\n" % (n, n // 2) for n in range(1500))},
        "names": {"docs/__proto__.md": b"# {title} {n}\nB-001\n", 'docs/a"b<c>&#.md': b"\xff\xfe B-001\n", "docs/%2e%2e%2f.md": b"# p\n"},
    }[name]
    site.commit("default", {"backlog/B-001.md": item(1), **files})
    for page in ("overview", "finished", "map", "map?at=B-001", "map?q=B", "item/B-001", "decisions"):
        start = time.monotonic()
        assert site.client.get(f"/p/default/{page}", headers=EN).status_code == 200, page
        assert time.monotonic() - start < 10, page
