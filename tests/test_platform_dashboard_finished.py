"""B-096 (S44-T03): the page of what ended, with search, type, and period."""

import re
import time
from datetime import datetime
from html import unescape

import pytest

pytest.importorskip("starlette")
from mdbind.platform.git import CommitMutation, Signature  # noqa: E402
from mdbind.platform.store import MAIN_REF  # noqa: E402
from tests.test_platform_dashboard_pointers import ADAPTER, FILES, PT, Site, record  # noqa: E402

BASE = {"CONSTITUTION.md": FILES["CONSTITUTION.md"], ".mdb/dashboard/adapter.yaml": ADAPTER}


def item(name, status="done", metadata="", title=None):
    text = record(name, metadata).replace(b"status: todo", f"status: {status}".encode())
    return text.replace(f"Title of {name}".encode(), title.encode()) if title else text


def commit(site, files, day):
    repo = site.server.store.open_project("demo")
    head = repo.resolve_commit(MAIN_REF)
    at = int(datetime.fromisoformat(day + "T12:00:00+00:00").timestamp())
    new = repo.create_commit(CommitMutation(parent_commit=head, message="x", files=files, author=Signature("L", "l@example.com"), timestamp=at))
    repo.compare_and_swap_ref(MAIN_REF, head, new)


def rows(page):
    """``{ID: words of its row}``, in the order of the page."""

    part = page.split('<ul class="l pt">')[1].split("</ul>")[0]
    return {m[0]: " ".join(unescape(re.sub("<[^>]+>", " ", m[1])).split()) for m in re.findall(r'<li id="([^"]+)">(.*?)</li>', part, re.S)}


@pytest.fixture()
def site(tmp_path):
    site = Site(tmp_path / "data", {
        **BASE,
        "backlog/B-001.md": item("B-001", title="Pão de queijo"),
        "backlog/B-002.md": item("B-002", "todo", title="Bolo de fubá"),
        "backlog/B-003.md": item("B-003", "todo"),
        "backlog/B-004.md": item("B-004", "todo"),
        "backlog/B-005.md": item("B-005", metadata="sprint: SPR-2026-02"),
        "backlog/B-006.md": item("B-006"),
        "sprints/SPR-2026-01.md": item("SPR-2026-01", metadata='created: "2026-03-10"\nselected_items: [B-001]\nfocus: First bakery'),
        "sprints/SPR-2026-02.md": item("SPR-2026-02", "doing", "selected_items: [B-002, B-006]"),
    })
    commit(site, {"backlog/B-002.md": item("B-002", title="Bolo de fubá")}, "2026-05-04")
    commit(site, {"backlog/B-003.md": item("B-003", "obsolete")}, "2026-05-06")
    commit(site, {"backlog/B-004.md": item("B-004")}, "2026-06-01")
    return site


def test_newest_first_with_exact_approximate_and_unknown_days(site):
    page = site.html("/finished")
    found = rows(page)
    assert list(found) == ["B-004", "B-002", "B-001", "B-006", "B-005"]
    assert "B-004, 1 de junho de 2026" in found["B-004"] and "por volta" not in found["B-004"]
    assert "B-002, 4 de maio de 2026" in found["B-002"] and "Feito em" in found["B-002"]
    assert "B-001, por volta de 10 de março de 2026" in found["B-001"] and "Feito em First bakery" in found["B-001"]
    assert "dia não conhecido" in found["B-006"] and "dia não conhecido" in found["B-005"]  # their sprint is still open
    assert "5 itens e 1 sprint já terminaram" in page and "“Por volta de” é a data da sprint" in page
    assert re.search(r'href="/p/demo/finished" aria-current="page">Concluídos', page)


def test_choices(site):
    assert list(rows(site.html("/finished?kind=SPR"))) == ["SPR-2026-01"]
    assert list(rows(site.html("/finished?kind=B.dropped"))) == ["B-003"]
    assert "Itens fora do plano (1)" in site.html("/finished")
    month = site.html("/finished?kind=B&period=2026-05")
    assert list(rows(month)) == ["B-002"] and "Mais 2 não têm dia conhecido" in month
    assert "Maio de 2026</option>" in month and "Abril de 2026" not in month  # only months with something
    for words in ("pao", "PÃO  queijo", "b-001", "queijo pão"):
        assert list(rows(site.html(f"/finished?q={words}"))) == ["B-001"], words
    assert list(rows(site.html("/finished?kind=SPR&q=first+bakery"))) == ["SPR-2026-01"]  # the title that is shown
    empty = site.html("/finished?q=nada+disso")
    assert "Nada encontrado" in empty and rows(empty) == {}


@pytest.mark.parametrize("query", ["kind=X", "kind=B%00", "period=9999-99", "period=../..", "n=-5", "n=99999999999999", "n=%C2%B2", "n=1e9", "q="])
def test_what_is_not_a_choice_shows_everything(site, query):
    assert list(rows(site.html(f"/finished?{query}"))) == ["B-004", "B-002", "B-001", "B-006", "B-005"]


def test_hostile_search_stays_text(site):
    page = site.html("/finished?q=%22%3E%3Cscript%3Ealert(1)%3C/script%3E&kind=%22%3E%3Cb%3E")
    assert "<script>alert" not in page and "<b>\"" not in page and 'value="&#34;&gt;&lt;script&gt;' in page
    started = time.monotonic()
    site.html("/finished?q=" + "a+" * 3000)
    assert time.monotonic() - started < 2


def test_twenty_at_a_time_and_the_numbers_are_those_of_the_files(tmp_path):
    files = {f"backlog/B-{n:03d}.md": item(f"B-{n:03d}", ("done", "todo", "obsolete")[n % 3] if n % 3 else "done") for n in range(1, 91)}
    site = Site(tmp_path / "data", {**BASE, **files})
    done = sum(b"status: done" in f for f in files.values())
    seen, address = [], "/finished"
    while address:
        page = site.html(address)
        assert f"{done} encontrados" in page
        assert len(rows(page)) == min(len(seen) + 20, done)
        seen = list(rows(page))
        more = re.search(r'<p class="load"><a href="([^"#]+)', page)
        address = "/finished" + unescape(more.group(1)) if more else None
    assert len(set(seen)) == done and all(b"status: done" in files[f"backlog/{i}.md"] for i in seen)


def test_nothing_finished_and_projects_without_statuses(tmp_path):
    site = Site(tmp_path / "a", {**BASE, "backlog/B-001.md": item("B-001", "todo")})
    page = site.html("/finished")
    assert "Nada terminou ainda" in page and "O que terminar aparece aqui sozinho" in page
    bare = Site(tmp_path / "b", {"CONSTITUTION.md": BASE["CONSTITUTION.md"], "backlog/B-001.md": item("B-001")})
    assert bare.client.get("/p/demo/finished", headers=PT).status_code == 404
    assert "Concluídos" not in bare.html("/documents")


def test_a_page_of_the_adapter_takes_its_place(tmp_path):
    own = ADAPTER.replace(b"  - id: sprints\n    title: {en: All sprints, pt: Todas as sprints}", b"  - id: finished\n    title: {en: Mine, pt: Minha}")
    assert own != ADAPTER
    page = Site(tmp_path / "data", {**BASE, ".mdb/dashboard/adapter.yaml": own, "backlog/B-001.md": item("B-001")}).html("/finished")
    assert ">Minha</a>" in page and ">Concluídos</a>" not in page and 'class="find"' not in page


def test_records_that_name_each_other_and_lists_of_anything(tmp_path):
    site = Site(tmp_path / "data", {
        **BASE, "backlog/B-001.md": item("B-001", metadata="sprint: SPR-2026-01\nother: [[B-002], {a: 1}, null, 3]"),
        "sprints/SPR-2026-01.md": item("SPR-2026-01", metadata="main: B-001\ncreated: soon")})
    assert "Feito em" not in rows(site.html("/finished"))["B-001"]


def test_many(tmp_path):
    files = {f"backlog/B-{n:04d}.md": item(f"B-{n:04d}", metadata="sprint: SPR-2026-01") for n in range(1, 3001)}
    site = Site(tmp_path / "data", {**BASE, **files, "sprints/SPR-2026-01.md": item("SPR-2026-01", metadata='created: "2026-03-10"')})
    site.html("/finished")
    started = time.monotonic()
    page = site.html("/finished?q=title&n=99999")
    assert time.monotonic() - started < 6 and len(rows(page)) == 2000 and "Mostrando 2000 de 3000" in page
