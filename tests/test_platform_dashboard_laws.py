"""B-099 (S45-T06): the laws next to the constitution in the dashboard."""

import re
import time

import pytest

from tests.test_platform_dashboard_pages import EN, LIA, PT, TEMPLATES, Tags, site  # noqa: F401 - a fixture

LAWS = {"default": 6, "kanban": 5, "engineering": 5, "product": 5, "minimal": 3}
CONSTITUTION = b"# Constitution\n\nWe follow [@ref: Law 1](laws/zeal.md#law.zeal) and [the other](laws/care.md).\n"


def law(name, title, text="Everyone does it."):
    return f"# {title}\n\n```yaml\nsection: law.{name}\n```\n\n## Art. 1\n\n```yaml\nsection: law.{name}.art-1\nchange: process\n```\n\n{text}\n".encode()


def menu(html):
    """``[(address, title, whether it is this page)]`` of the links beside the text."""

    nav = re.search(r'<nav class="toc".*?</nav>', html, re.S).group()
    return [(href, re.sub(r"<[^>]+>", "", title), "aria-current" in rest) for href, rest, title in re.findall(r'<a href="([^"]+)"([^>]*)>(.*?)</a>', nav)]


def laws_of(html):
    return [m for m in menu(html) if "/doc/laws/" in m[0]]


@pytest.mark.parametrize("lang", ["en", "pt_br"])
@pytest.mark.parametrize("name", LAWS)
def test_every_template_shows_its_laws_beside_the_constitution(site, name, lang):  # noqa: F811
    assert (TEMPLATES / name / "laws.yaml").is_file()
    site.template(name, lang)
    page = site.client.get(f"/p/{name}/constitution", headers=PT).text
    found = laws_of(page)
    assert len(found) == LAWS[name] and f"{LAWS[name]} leis as completam" in page
    numbers = [int(re.search(r"\d+", title).group()) for _, title, _ in found]
    assert numbers == list(range(1, LAWS[name] + 1)), "in the order of the constitution"
    for address, title, _ in found:
        html = site.client.get(address, headers=PT).text
        assert [m for m in laws_of(html) if m[2]] == [(address, title, True)] and len(laws_of(html)) == LAWS[name]
        assert (f"/p/{name}/constitution", "Constituição", False) in menu(html)
        assert '<article class="law one"' in html and html.count("<h1") == 1
        assert re.search(r'constitution" aria-current="page"', html), "it lives under the constitution"
        assert "section: law" not in html and "change: process" not in html
    documents = site.client.get(f"/p/{name}/documents").text
    assert "/doc/laws/" not in documents


def test_links_to_an_article_of_a_law_arrive_at_it(site):  # noqa: F811
    site.template("default")
    page = site.client.get("/p/default/constitution").text
    assert 'href="/p/default/doc/laws/done.md#s-law.done"' in page
    assert 'id="s-law.done.art-1"' in site.client.get("/p/default/doc/laws/done.md").text


def test_the_order_is_that_of_the_constitution_and_what_it_does_not_list_comes_last(site):  # noqa: F811
    site.store.create_project("home", LIA, files={
        "CONSTITUTION.md": CONSTITUTION, "laws/care.md": law("care", "Of care"), "laws/zeal.md": law("zeal", "Of zeal"),
        "laws/another.md": law("another", "Of another"), "laws/notes.md": b"# Notes\n\nNot a law.\n", "laws/old/x.md": law("x", "Of x"),
        "laws/wrong.md": law("other", "Of a wrong name")})
    page = site.client.get("/p/home/constitution", headers=EN).text
    assert [title for _, title, _ in laws_of(page)] == ["Of zeal", "Of care", "Of another"]
    documents = site.text("/p/home/documents", EN)
    assert "Notes" in documents and "Of x" in documents and "Of a wrong name" in documents and "Of zeal" not in documents
    assert '<article class="md"' in site.client.get("/p/home/doc/laws/notes.md").text


def test_a_project_without_laws_is_as_before(site):  # noqa: F811
    site.store.create_project("home", LIA, files={"CONSTITUTION.md": CONSTITUTION})
    page = site.client.get("/p/home/constitution", headers=EN).text
    assert menu(page) == [] and "The rules of this project, in full.</p>" in page and "Laws" not in page


@pytest.mark.parametrize("files", [{}, {"CONSTITUTION.md": b" \n"}])
def test_without_a_constitution_a_law_is_still_found(site, files):  # noqa: F811
    site.store.create_project("home", LIA, files={**files, "laws/care.md": law("care", "Of care")})
    assert "Of care" in site.text("/p/home/documents")
    assert "Everyone does it." in site.text("/p/home/doc/laws/care.md")


def test_one_law_and_what_points_to_it(site):  # noqa: F811
    site.store.create_project("home", LIA, files={
        "CONSTITUTION.md": b"# C\n\nSee [care](laws/care.md).\n", "laws/care.md": law("care", "Of care"), "a.md": b"# A note\n\n[x](laws/care.md)\n"})
    assert "1 law completes them" in site.text("/p/home/constitution", EN)
    html = site.client.get("/p/home/doc/laws/care.md", headers=EN).text
    points = html[html.index('id="points"'):]
    assert "A note" in points and "/p/home/constitution" in points and "Updated" in html


def test_a_hostile_law_is_only_text(site):  # noqa: F811
    evil = '"><script>alert(1)</script>'
    site.store.create_project("home", LIA, files={
        "CONSTITUTION.md": CONSTITUTION, "laws/care.md": law("care", evil, f"{evil} ![x](https://evil.example/a.png) [y](javascript:alert(1))"),
        "laws/a\"b.md": law('a"b', evil)})
    for path in ("/p/home/constitution", "/p/home/doc/laws/care.md"):
        html = site.client.get(path).text
        tags = Tags(html).found
        assert sum(t == "script" for t, _ in tags) == 1 and not any(t == "img" for t, _ in tags)
        assert not [a for _, a in tags if any(n.startswith("on") for n in a) or str(a.get("href")).startswith("javascript")]


def test_many_laws_and_links_do_not_make_it_slow(site):  # noqa: F811
    links = b"[a](laws/zz.md) " * 60_000 + b"](laws/" * 20_000
    site.store.create_project("home", LIA, files={
        "CONSTITUTION.md": b"# C\n\n" + links, **{f"laws/l{n}.md": law(f"l{n}", f"Law {n}") for n in range(500)}})
    site.client.get("/p/home/constitution")
    start = time.monotonic()
    assert len(laws_of(site.client.get("/p/home/constitution").text)) == 500
    assert time.monotonic() - start < 5
