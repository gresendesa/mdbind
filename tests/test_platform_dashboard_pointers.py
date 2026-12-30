"""B-094: what points to each record and document, in the pages of the dashboard."""

import re
import time
from html import unescape
from pathlib import Path

import pytest

pytest.importorskip("starlette")
from starlette.testclient import TestClient  # noqa: E402

import mdbind  # noqa: E402
from mdbind.platform import dashboard_pages as pages  # noqa: E402
from mdbind.platform.dashboard_pointers import EXCERPT  # noqa: E402
from mdbind.platform.git import Signature  # noqa: E402
from mdbind.platform.graph_reads import GraphCache  # noqa: E402
from mdbind.platform.server import MemoryServer, ServerConfig  # noqa: E402
from mdbind.platform.store import MAIN_REF  # noqa: E402

ADAPTER = (Path(mdbind.__file__).parent / "templates/default/dashboard/adapter.yaml").read_bytes()
LAYOUT = {"layout_version": 1, "artifact_types": {
    "B": {"directory": "backlog", "record_type": "backlog-item"}, "SPR": {"directory": "sprints", "record_type": "sprint"},
    "X": {"directory": "odd"}}}
PT = {"accept-language": "pt-BR"}


def record(name, metadata="", body=""):
    return f"# {name} - Title of {name}\n\n```yaml\nsection: {name}\nstatus: todo\n{metadata}\n```\n\n{body}\n".encode()


FILES = {
    "CONSTITUTION.md": b"# C\n\n```yaml\nsection: constitution\n```\n",
    "backlog/B-001.md": record("B-001"),
    "backlog/B-002.md": record("B-002", "dependencies: [B-001]", "[@ref: B-001](B-001.md#B-001) and B-001 again. Follows [the law](../CONSTITUTION.md)."),
    "backlog/B-003.md": record("B-003", "", "Uses [the first](<B-001.md>) and itself, B-003.\n\n```text\nB-002 in a block\n```\n"),
    "backlog/B-004.md": record("B-004", "", "- [ ] It was `not` **clear** in (B-001), nor in XB-002, B-0021, B-002-x or a/B-002."),
    "sprints/SPR-2026-01.md": record("SPR-2026-01", "po_priority: [B-001=1, B-002=1]\nselected_items: [B-001, B-002]", "Kept DEC-002."),
    "odd/X-1.md": record("X-1", "", "See B-001."),
    "decisions.md": b"# Decisions\n\nAbout B-003.\n\n---\n\n- ID: DEC-002\n- Date: 2026-12-02\n- Status: approved (seen by B)\n- Decision: Second\n- Context: B-001\n\n---\n\n"
                    b"- ID: DEC-001\n- Date: 2026-12-01\n- Decision: First, before DEC-002\n\n## Notes\n\nSee B-002.\n",
    "docs/plan.md": b"# The plan\n\nB-001 and [the decision](../decisions.md#DEC-001).\n",
    ".mdb/dashboard/adapter.yaml": ADAPTER,
}


class Site:
    def __init__(self, folder, files):
        self.server = MemoryServer(ServerConfig(data_dir=folder, mcp=False))
        self.server.store.create_project("demo", Signature("L", "l@example.com"), layout=LAYOUT, files=files)
        self.client = TestClient(self.server.app, base_url="http://127.0.0.1:8765")

    def html(self, path):
        answer = self.client.get("/p/demo" + path, headers=PT)
        assert answer.status_code == 200, (path, answer.status_code)
        return answer.text

    def points(self, path):
        """``[(address, how)]`` of the section in a page."""

        part = self.html(path).split('<section id="points">')[1].split("</section>")[0]
        return [(a, unescape(re.sub("<[^>]+>", "", how))) for a, how in
                re.findall(r'<li>.*?<a href="([^"]+)".*?<div class="s how">(.*?)</div>', part, re.S)]


@pytest.fixture()
def site(tmp_path):
    return Site(tmp_path / "data", FILES)


def test_what_points_to_a_record_and_how(site):
    item = "/p/demo/item/"
    assert site.points("/item/B-001") == [
        (item + "SPR-2026-01", "No campo “Itens”"),
        (item + "B-002", "No campo “Depende de”"),  # also a link and a citation: the strongest one counts, once
        (item + "B-003", "Tem um link para cá"),
        ("/p/demo/decisions#DEC-002", "No texto: Context: B-001"),
        (item + "X-1", "No texto: See B-001."),
        (item + "B-004", "No texto: It was not clear in (B-001), nor in XB-002, B-0021, B-002-x or a/B-002."),
        ("/p/demo/doc/docs/plan.md", "No texto: B-001 and the decision."),
    ]


def test_only_real_citations_count(site):
    assert site.points("/item/B-002") == [
        ("/p/demo/item/SPR-2026-01", "No campo “Itens”"), ("/p/demo/doc/decisions.md", "No texto: See B-002.")]
    assert site.points("/item/B-003") == [("/p/demo/doc/decisions.md", "No texto: About B-003.")]
    assert site.points("/item/B-004") == [] and "Nada aponta para cá ainda" in site.html("/item/B-004")


def test_status_of_each_source_in_words_and_icon(tmp_path):
    done = record("B-002", "dependencies: [B-001]").replace(b"status: todo", b"status: done")
    part = Site(tmp_path / "data", {**FILES, "backlog/B-002.md": done}).html("/item/B-001").split('<section id="points">')[1].split("</section>")[0]
    rows = {re.search(r'href="[^"]*[/#]([^"/#]+)"', row).group(1): row for row in part.split("<li>")[1:]}
    assert 'class="ic done"' in rows["B-002"] and "Pronto, B-002" in rows["B-002"]
    assert 'class="ic waiting"' in rows["B-003"] and "A fazer, B-003" in rows["B-003"]
    assert 'class="ic page"' in rows["DEC-002"] and "em vigor, DEC-002" in rows["DEC-002"]  # words of a decision
    assert 'class="ic page"' in rows["plan.md"] and "Documento" in rows["plan.md"]


def test_every_kind_of_page_has_it(site):
    assert site.points("/constitution") == [("/p/demo/item/B-002", "Tem um link para cá")]
    assert site.points("/doc/docs/plan.md") == []
    page = site.html("/decisions")
    second = page.split('<details id="DEC-002">')[1].split('<details id="DEC-001">')[0]
    assert "/p/demo/item/SPR-2026-01" in second and '/p/demo/decisions#DEC-001"' in second  # two in one file
    assert "/p/demo/doc/docs/plan.md" in page.split('<details id="DEC-001">')[1]


def test_ten_first_and_the_rest_on_demand(tmp_path):
    many = {f"backlog/B-{n:03d}.md": record(f"B-{n:03d}", "dependencies: [B-001]") for n in range(2, 34)}
    sprints = {f"sprints/SPR-2026-0{n}.md": record(f"SPR-2026-0{n}", "", "B-001") for n in range(1, 4)}
    index = b"# Everything\n\n" + b"\n".join(f"- B-{n:03d}".encode() for n in range(1, 34)) + b"\n"
    site = Site(tmp_path / "data", {**FILES, **many, **sprints, "backlog.md": index})
    page = site.html("/item/B-001")
    part = page.split('<section id="points">')[1].split("</section>")[0]
    assert part.split('<details class="next">')[0].count("<li>") == 10 and "Carregar mais 10, de" in part
    assert part.count("<li>") == len(site.points("/item/B-001")) >= 35
    assert "Também aparece nas listas:" in part and "/p/demo/doc/backlog.md" in part  # a list that cites them all
    assert not any("backlog.md" in address for address, _ in site.points("/item/B-001"))
    assert re.search(r'href="\?from=SPR#points">Sprints 3<', part) and re.search(r"<small>\d+</small>", part)
    assert {a.rsplit("/", 1)[1][:3] for a, _ in site.points("/item/B-001?from=SPR")} == {"SPR"}
    assert [a for a, _ in site.points("/item/B-001?from=doc")] == ["/p/demo/doc/docs/plan.md"]
    assert site.points("/item/B-001?from=%3Cscript%3E") == site.points("/item/B-001")  # unknown: everything


def test_the_links_are_those_of_mdb(tmp_path):
    """On the real memory of this project, every link that ``mdb backlinks`` knows is here."""

    scrum = Path(__file__).resolve().parents[1] / "scrum"
    files = {p.relative_to(scrum).as_posix(): p.read_bytes() for p in scrum.rglob("*.md")}
    layout = {"layout_version": 1, "artifact_types": {"B": {"directory": "backlog"}, "SPR": {"directory": "sprint"}}}
    server = MemoryServer(ServerConfig(data_dir=tmp_path / "data", mcp=False))
    server.store.create_project("demo", Signature("L", "l@example.com"), layout=layout, files={**files, ".mdb/dashboard/adapter.yaml": ADAPTER})
    dashboard = pages.Dashboard(pages.ReadOnlyMemory(server.store), "x")
    view = dashboard.view("demo", pages.Language("en", pages.now()))
    started = time.monotonic()
    pointers = view.pointers
    assert time.monotonic() - started < 2 and dashboard.view("demo", view.t).pointers is pointers  # once for each commit
    repo = server.store.open_project("demo")
    graph = GraphCache(tmp_path / "work").get(repo, repo.resolve_commit(MAIN_REF))

    def file(uri):
        return graph.relative(uri).split("#")[0]

    known = {(file(a), file(b)) for a, found in graph.graph.outgoing_edges.items() for b in found if file(a) != file(b)}

    def place(key):
        return view.snapshot.artifacts[key].path if key in view.snapshot.artifacts else view._together[key][1].path if key in view._together else key

    assert len(known) > 50 and known <= {(place(p.source), place(p.target)) for found in pointers.to.values() for p in found}
    assert {"backlog.md", "sprint.md"} <= pointers.lists


@pytest.mark.parametrize("body", [
    "[" * 200_000, "](" * 100_000, "](a" * 60_000, "B-" * 100_000, "B-001 " * 100_000, "A" * 200_000, "`" * 200_000, "A-1" * 60_000,
    "](" + "../" * 60_000 + "x.md)", "](%00)](../../../../etc/passwd)](//x)](#)", "B-001 <script>alert(1)</script><img src=x onerror=y>",
])
def test_hostile_text_is_quick_and_stays_text(tmp_path, body):
    site = Site(tmp_path / "data", {**FILES, "evil.md": f"# <b>Evil\n\n{body}\n".encode()})
    started = time.monotonic()
    page = site.html("/item/B-001")
    assert time.monotonic() - started < 3
    assert "<script>alert" not in page and "<img src=x" not in page and "<b>Evil" not in page and "etc/passwd" not in page
    assert all(len(how) <= EXCERPT + 40 for _, how in site.points("/item/B-001"))


def test_a_large_memory(tmp_path):
    files = {f"backlog/B-{n:05d}.md": record(f"B-{n:05d}", f"dependencies: [B-{max(1, n - 1):05d}, B-00001]", f"Like B-{n // 2:05d}. " * 20)
             for n in range(1, 3001)}
    site = Site(tmp_path / "data", {"CONSTITUTION.md": FILES["CONSTITUTION.md"], ".mdb/dashboard/adapter.yaml": ADAPTER, **files})
    site.html("/item/B-00002")
    started = time.monotonic()
    page = site.html("/item/B-00001")  # the index is made: only the page
    assert time.monotonic() - started < 2
    assert "Mostrando 300 de 2999" in page
    assert len(site.points("/item/B-00001")) == pages.MAX_POINTERS


def test_a_page_of_many_decisions_that_everything_cites(tmp_path):
    ids = [f"DEC-{n:03d}" for n in range(1, 201)]
    decisions = "# Decisions\n\n" + "\n---\n\n".join(f"- ID: {i}\n- Date: 2026-12-01\n- Status: approved\n- Decision: Rule {i}\n" for i in ids)
    items = {f"backlog/B-{n:03d}.md": record(f"B-{n:03d}", "", " ".join(ids)) for n in range(1, 301)}
    site = Site(tmp_path / "data", {**FILES, **items, "decisions.md": decisions.encode()})
    site.html("/item/B-001")
    started = time.monotonic()
    page = site.html("/decisions")
    assert time.monotonic() - started < 8, time.monotonic() - started
    assert len(re.findall(r"Mostrando 30 de 30[01]\.", page)) == 200  # two are cited by one more file
