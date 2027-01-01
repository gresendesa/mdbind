"""B-096 (S44-T04): the page that shows the project as a whole."""

import re
import time
from datetime import date, datetime, timezone
from html import unescape

import pytest

pytest.importorskip("starlette")
from mdbind.platform import dashboard_web  # noqa: E402
from mdbind.platform.dashboard_overview import MONTHS, months  # noqa: E402

from .test_platform_dashboard_finished import BASE, commit, item  # noqa: E402
from .test_platform_dashboard_pages import PT  # noqa: E402
from .test_platform_dashboard_pages import Site as TemplateSite  # noqa: E402
from .test_platform_dashboard_pointers import ADAPTER, Site  # noqa: E402


def words(html):
    return " ".join(unescape(re.sub("<[^>]+>", " ", html)).split())


def section(page, title):
    return next(words(p) for p in re.split(r"<section", page) if f"<h2>{title}" in p)


WORK = {
    **BASE,
    "backlog/B-001.md": item("B-001", metadata='created: "2026-01-05"\npo_priority: 1'),
    "backlog/B-002.md": item("B-002", "todo", 'created: "2026-02-05"\npo_priority: 1\nrisk: 3\ndependencies: [B-001]'),
    "backlog/B-003.md": item("B-003", "todo", 'created: "2026-02-06"\npo_priority: 2\nrisk: low\ndependencies: [B-002, B-002]'),
    "backlog/B-004.md": item("B-004", "todo", "po_priority: 9\ndependencies: [B-002, B-999]"),
    "backlog/B-005.md": item("B-005", "doing", "po_priority: 1\nrisk: high"),
    "backlog/B-006.md": item("B-006", "obsolete"),
    "backlog/B-007.md": item("B-007", "strange"),
    "sprints/SPR-2026-01.md": item("SPR-2026-01", "doing", "selected_items: [B-001, B-002]"),
    "backlog.md": b"# All\n\n" + b" ".join(b"B-%03d" % n for n in range(1, 11)) + b"\n",
}


@pytest.fixture()
def site(tmp_path):
    return Site(tmp_path / "data", WORK)


def test_the_numbers(site):
    page = site.html("/overview")
    assert "1 de 6 itens já terminou" in page  # the one that left the plan does not count
    assert "1 já pode começar e 2 esperam por outros. 1 saiu do plano." in words(page)
    assert re.search(r'href="/p/demo/overview" aria-current="page">Visão geral', page)
    assert "B-002 destrava 2" in section(page, "O que destrava mais trabalho")
    ready = section(page, "Prontos para começar")
    assert "B-002 prioridade: crítica" in ready and "B-003" not in ready and "B-004" not in ready  # B-999 is not known


def test_what_is_missing_opens_the_records(site):
    page = site.html("/overview")
    assert "O que falta, por prioridade e risco" in page and "Mais 1 não tem esses valores anotados" in page  # B-004
    cells = dict(re.findall(r'href="\?at=([\d-]+)#missing"[^>]*>(\d+)<', page))
    assert cells == {"0-2": "2", "1-0": "1"}  # "3" and "high" are the same risk; "low" and "1" too
    chosen = section(site.html("/overview?at=0-2"), "O que falta, por")
    assert "Prioridade: crítica, risco: alto 2" in chosen and "B-002" in chosen and "B-005" in chosen
    for wrong in ("9-9", "0", "0-1", "%3Cscript%3E", "-1--1", ""):
        assert "<h3" not in site.html(f"/overview?at={wrong}")


def test_months(site, monkeypatch):
    monkeypatch.setattr(dashboard_web, "now", lambda: datetime(2026, 12, 31, tzinfo=timezone.utc))  # only 12 months are shown
    chart = section(site.html("/overview"), "Criados e concluídos por mês")
    assert "Janeiro de 2026: 1 criados, 0 concluídos" in chart and "Fevereiro de 2026: 2 criados" in chart
    assert "1 terminou em dia não conhecido" in chart
    commit(site, {"backlog/B-002.md": item("B-002", metadata='created: "2026-02-05"')}, "2026-03-09")
    assert "Março de 2026: 0 criados, 1 concluídos" in site.html("/overview")


def test_months_go_over_the_year_and_stop_at_twelve():
    got = months([date(2025, 11, 3), date(2024, 1, 1), date(2030, 1, 1)], [date(2026, 1, 9)], date(2026, 2, 1))
    assert len(got["bars"]) == MONTHS and got["older"] == 1  # a date in the future is not counted
    assert [b["month"] for b in got["bars"]][-4:] == [date(2025, 11, 1), date(2025, 12, 1), date(2026, 1, 1), date(2026, 2, 1)]
    assert sum(b["created"] for b in got["bars"]) == 1 and got["bars"][-2]["finished"] == 1
    assert months([], [], date(2026, 2, 1))["bars"] == []


def test_central_records_do_not_count_general_lists(site):
    central = section(site.html("/overview"), "Registros centrais")
    assert "Title of B-002 3" in central  # B-003, B-004, and the sprint, but not backlog.md
    assert " All " not in central


@pytest.mark.parametrize("lang", ["en", "pt_br"])
def test_a_new_kanban_has_it_too(tmp_path, lang):
    site = TemplateSite(tmp_path)
    site.template("kanban", lang)
    assert "Ainda não há trabalho registrado" in site.text("/p/kanban/overview")
    made = site.client.post("/v1/projects/kanban/commands/artifact.create", json={"type": "C", "title": "Sell bread"}).json()
    assert made["error"] is None
    page = site.client.get("/p/kanban/overview", headers=PT).text
    assert "Nada terminou ainda" in page and "O que falta, por" not in page and "O que destrava" not in page  # no such fields


def test_projects_without_statuses_and_with_a_page_of_their_own(tmp_path):
    bare = Site(tmp_path / "a", {"CONSTITUTION.md": BASE["CONSTITUTION.md"]})
    assert bare.client.get("/p/demo/overview", headers=PT).status_code == 404
    own = ADAPTER.replace(b"  - id: sprints\n    title: {en: All sprints, pt: Todas as sprints}", b"  - id: overview\n    title: {en: Mine, pt: Minha}")
    page = Site(tmp_path / "b", {**WORK, ".mdb/dashboard/adapter.yaml": own}).html("/overview")
    assert ">Minha</a>" in page and ">Visão geral</a>" not in page and 'class="nums"' not in page


def test_strange_values_do_not_break_it(tmp_path):
    odd = {f"backlog/B-00{n}.md": item(f"B-00{n}", "todo", text) for n, text in enumerate([
        "po_priority: [1]\nrisk: {a: 1}\ndependencies: B-001", "po_priority: null\ndependencies: [null, [B-001], {b: 1}]",
        "created: 2026-99-99\ndependencies: [B-004]", "created: [1]\npo_priority: '<script>alert(1)</script>'", "risk: true"], 1)}
    page = Site(tmp_path / "data", {**BASE, **odd}).html("/overview")
    assert "Nada terminou ainda" in page and "<script>alert" not in page


def test_many(tmp_path):
    files = {f"backlog/B-{n:04d}.md": item(f"B-{n:04d}", "done" if n % 2 else "todo", f"po_priority: {n % 4 + 1}\nrisk: 2\ndependencies: [B-{max(1, n - 2):04d}]")
             for n in range(1, 3001)}
    site = Site(tmp_path / "data", {**BASE, **files})
    site.html("/overview")
    started = time.monotonic()
    page = site.html("/overview")
    assert time.monotonic() - started < 6 and "1500 de 3000 itens já terminaram" in page
