"""B-095: the map of the files, and the same links in lists."""

import json
import re
import shutil
import subprocess
import time
from html import unescape
from pathlib import Path

import pytest

pytest.importorskip("starlette")
import mdbind  # noqa: E402
from mdbind.platform import dashboard_map  # noqa: E402

from .test_platform_dashboard_pages import PT  # noqa: E402
from .test_platform_dashboard_pointers import ADAPTER, FILES, Site, record  # noqa: E402

SCRIPT = Path(mdbind.__file__).parent / "platform/dashboard/static/map.js"


@pytest.fixture()
def site(tmp_path):
    return Site(tmp_path / "data", FILES)


def drawn(page):
    """``(points by ID, lines as (from, to, strength), everything)``"""

    data = json.loads(unescape(re.search(r'data-map="([^"]*)"', page)[1]))
    names = [p[0] for p in data["points"]]
    return {p[0]: p for p in data["points"]}, {(names[a], names[b], how) for a, b, how in data["lines"]}, data


def side(page):
    return unescape(re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", page.split('id="side">')[1].split("</section>")[0])))


def test_every_file_is_a_point_and_every_citation_a_line(site):
    page = site.html("/map")
    points, lines, data = drawn(page)
    assert set(points) == {"B-001", "B-002", "B-003", "B-004", "SPR-2026-01", "X-1", "CONSTITUTION.md", "decisions.md", "docs/plan.md"}
    field, link, text = 0, 1, 2
    assert {("B-002", "B-001", field), ("SPR-2026-01", "B-001", field), ("B-003", "B-001", link), ("B-002", "CONSTITUTION.md", link),
            ("B-004", "B-001", text), ("X-1", "B-001", text)} <= lines
    # decisions live together in one file, and that file is the point
    assert {("SPR-2026-01", "decisions.md", text), ("docs/plan.md", "decisions.md", link), ("decisions.md", "B-001", text)} <= lines
    assert not any(a == b for a, b, _ in lines) and len({(a, b) for a, b, _ in lines}) == len(lines)
    assert points["B-001"][3:7] == ["waiting", "A fazer", "/p/demo/item/B-001", 7]
    assert points["CONSTITUTION.md"][5] == "/p/demo/constitution" and points["docs/plan.md"][5] == "/p/demo/doc/docs/plan.md"
    assert len(set(data["shapes"])) == 4 and not data["part"]
    assert re.search(r'href="/p/demo/map" aria-current="page">Mapa', page)


def test_the_page_works_without_the_drawing(site):
    page = site.html("/map")
    assert '<div class="stage" hidden>' in page and re.search(r'class="chips"[^>]* hidden>', page)
    assert "Arquivos à vista 9" in side(page) and side(page).index("Title of B-001") < side(page).index("Title of B-003")
    chosen = side(site.html("/map?at=B-002"))
    assert "Abrir a página" in chosen and "Apontam para cá 2" in chosen and "Aponta para 2" in chosen
    assert 'href="/p/demo/map?at=B-001"' in site.html("/map?at=B-002")


@pytest.mark.parametrize(("asked", "chosen"), [
    ("at=b-002", "B-002"), ("at=docs%2Fplan.md", "docs/plan.md"), ("at=DEC-001", "decisions.md"), ("q=dec-002", "decisions.md"),
    ("q=the+plan", "docs/plan.md"), ("q=TITLE+of+b-003", "B-003"), ("q=title", None), ("at=nothing", None), ("at=..%2F..%2Fetc", None), ("q=%20", None),
])
def test_a_person_finds_a_file(site, asked, chosen):
    page = site.html(f"/map?{asked}")
    assert drawn(page)[2]["at"] == chosen


def test_search_with_many_and_with_none(site):
    many = site.html("/map?q=title")
    assert "Encontrados 6" in side(many) and "The plan" not in side(many) and drawn(many)[2]["found"] == 6
    none = site.html("/map?q=%22%3E%3Cscript%3Ealert(1)%3C/script%3E")
    assert "Nenhum arquivo com “&#34;&gt;&lt;script&gt;" in none and "<script>alert" not in none and "Arquivos à vista 9" in side(none)


def test_pages_lead_to_the_map(site):
    for path, key in (("/item/B-001", "B-001"), ("/doc/docs/plan.md", "docs%2Fplan.md"), ("/constitution", "CONSTITUTION.md")):
        assert f'<a href="/p/demo/map?at={key}">Ver no mapa</a>' in site.html(path)


def test_a_page_of_the_project_with_this_name_takes_its_place(tmp_path):
    own = ADAPTER.replace(b"  - id: sprints\n    title: {en: All sprints, pt: Todas as sprints}", b"  - id: map\n    title: {en: Mine, pt: Minha}")
    site = Site(tmp_path / "data", {**FILES, ".mdb/dashboard/adapter.yaml": own})
    assert "data-map" not in site.html("/map") and "Ver no mapa" not in site.html("/item/B-001")


def test_without_adapter_and_with_one_file(tmp_path):
    bare = Site(tmp_path / "a", {k: v for k, v in FILES.items() if "adapter" not in k})
    points, _, _ = drawn(bare.html("/map"))
    assert "B-001" in points and "decisions.md" in points
    one = Site(tmp_path / "b", {"CONSTITUTION.md": FILES["CONSTITUTION.md"]}).html("/map")
    assert "data-map" not in one and "Ainda não há nada para mostrar aqui." in one


def test_hostile_titles_stay_as_text(tmp_path):
    evil = '"><script>alert(1)</script><img src=x onerror=alert(1)>'
    site = Site(tmp_path / "data", {**FILES, "backlog/B-009.md": f"# B-009 - {evil}\n\n```yaml\nsection: B-009\nstatus: '{evil}'\n```\n\nB-001\n".encode(),
                                    'docs/a" onx="1.md': f"# {evil}\n\nB-009\n".encode()})
    for path in ("/map", "/map?at=B-009", "/map?q=script"):
        page = site.html(path)
        assert "<script>alert" not in page and "<img" not in page and 'onx="1' not in page
        assert "B-009" in drawn(page)[0]


def test_the_script_never_writes_html():
    text = SCRIPT.read_text(encoding="utf-8")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|Function\(|https?://(?!www\.w3\.org/2000/svg)", text)


def test_a_large_memory_shows_a_part_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(dashboard_map.FileLinks.choose, "__defaults__", ((), 10))
    monkeypatch.setattr(dashboard_map.FileLinks.lines, "__defaults__", (5,))
    chain = {f"backlog/B-{n:03d}.md": record(f"B-{n:03d}", f"dependencies: [B-{n - 1:03d}, B-010]") for n in range(11, 61)}
    site = Site(tmp_path / "data", {**FILES, **chain, "backlog/B-010.md": record("B-010")})
    page = site.html("/map")
    points, lines, data = drawn(page)
    assert len(points) == 10 and "B-010" in points and data["part"] and len(lines) == 5
    assert "Mostrando 10 de 60 arquivos: os mais citados." in page and "mais fracas não couberam" in page
    around = site.html("/map?at=B-040")
    assert {"B-039", "B-040", "B-041"} <= set(drawn(around)[0]) and "os mais próximos do que você escolheu" in around
    assert drawn(site.html("/map?q=B-055"))[2]["at"] == "B-055"  # the search reaches what is not drawn
    assert "Aponta para 2" in side(site.html("/map?at=B-040"))


def test_many_files_in_time(tmp_path):
    files = {f"backlog/B-{n:05d}.md": record(f"B-{n:05d}", f"dependencies: [B-{max(1, n - 1):05d}, B-00001]", f"Like B-{n // 2 + 1:05d}.") for n in range(1, 3001)}
    site = Site(tmp_path / "data", {**FILES, **files})
    site.html("/backlog")
    started = time.monotonic()
    page = site.html("/map")
    assert time.monotonic() - started < 8 and len(page) < 1_000_000
    started = time.monotonic()
    assert "B-02000" in drawn(site.html("/map?at=B-02000"))[0]
    assert time.monotonic() - started < 3
    assert len(drawn(page)[0]) == dashboard_map.MAX_POINTS


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_the_places_are_always_the_same_and_no_point_hides_another():
    text = SCRIPT.read_text(encoding="utf-8")
    code = text[text.index("  const start = (id)"):text.index("  const begin = ")]
    found = subprocess.run(["node", "-e", "const STEPS = 300;" + code + """
      const make = (n) => { const p = [...Array(n)].map((_, i) => ({ i, id: "B-" + i, r: 5 + (i % 7) * 2 }));
        return [p, p.slice(1).map((e, i) => ({ from: e, to: p[i >> 1], how: i % 3 }))]; };
      const [p, l] = make(120), [x, y] = place(p, l), again = place(...make(120));
      let least = 1e9;
      for (let i = 0; i < 120; i++) for (let j = 0; j < i; j++) least = Math.min(least, Math.hypot(x[i] - x[j], y[i] - y[j]) - p[i].r - p[j].r);
      console.log(JSON.stringify({ same: x.every((v, i) => v === again[0][i]) && y.every((v, i) => v === again[1][i]),
        whole: [...x, ...y].every(Number.isFinite), least, wide: Math.max(...x) - Math.min(...x), one: place(...make(1)).map((v) => v.length) }));
    """], capture_output=True, text=True, timeout=60, check=True)
    got = json.loads(found.stdout)
    assert got["same"] and got["whole"] and got["least"] > 0 and 200 < got["wide"] < 5000 and got["one"] == [1, 1]


def test_english(site):
    page = site.client.get("/p/demo/map", headers={"accept-language": "en"}).text
    assert "How the files are linked" in page and "Files in view" in page
    assert site.client.get("/p/demo/map", headers=PT).headers["content-security-policy"].startswith("default-src 'none'")
