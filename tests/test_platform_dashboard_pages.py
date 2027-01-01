"""B-070 (S42-T04): pages of the dashboard, the built-in adapters, and hostile text."""

import re
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

import pytest
import yaml

pytest.importorskip("starlette")
from starlette.testclient import TestClient  # noqa: E402
from typer.testing import CliRunner  # noqa: E402

import mdbind  # noqa: E402
from mdbind.cli import app  # noqa: E402
from mdbind.platform.dashboard_adapter import check_adapter  # noqa: E402
from mdbind.platform.dashboard_pages import ReadOnlyMemory, ReadOnlyRepository  # noqa: E402
from mdbind.platform.dashboard_text import _WORDS, Language, Markdown, choose_language, guess_language  # noqa: E402
from mdbind.platform.git import CommitMutation, Signature  # noqa: E402
from mdbind.platform.server import MemoryServer, ServerConfig  # noqa: E402
from mdbind.platform.store import MAIN_REF, MemoryStore  # noqa: E402

TEMPLATES = Path(mdbind.__file__).parent / "templates"
LIA = Signature("Lia", "lia@example.com")
NOW = datetime.now(timezone.utc)
PT, EN = {"accept-language": "pt-BR,pt;q=0.9"}, {"accept-language": "en-US"}
PAGES = {"default": ["sprint", "backlog", "sprints", "decisions", "lessons"], "kanban": ["board", "flow", "people", "decisions", "lessons"]}


class Site:
    def __init__(self, tmp_path):
        self.tmp, self.data = tmp_path, tmp_path / "data"
        self.store = MemoryStore(self.data)
        self.client = TestClient(MemoryServer(ServerConfig(data_dir=self.data)).app, base_url="http://127.0.0.1:8765")

    def template(self, name, lang="en", project=None, **variables):
        """A project made by ``mdb init`` and brought to the server."""

        package, workspace = self.tmp / f"{name}.zip", self.tmp / f"ws-{name}-{lang}"
        run = CliRunner().invoke
        assert run(app, ["pack", str(TEMPLATES / name), "-o", str(package), "--force"]).exit_code == 0
        result = run(app, ["init", "--template", str(package), "--root", str(workspace), "--lang", lang,
                           "--hook-placement", "none", "--var", "project_name=Bakery", "--var", "owner=Lia",
                           *(part for k, v in variables.items() for part in ("--var", f"{k}={v}"))], input="\n" * 30)
        assert result.exit_code == 0, result.output
        assert run(app, ["validate", "--root", str(workspace)]).exit_code == 0
        root = next(p for p in workspace.iterdir() if p.is_dir() and p.name != ".mdb")
        files = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        layout = yaml.safe_load(files.pop(".mdb/memory.yaml", b""))  # some templates have none
        self.store.create_project(project or name, LIA, layout=layout, files=files)

    def commit(self, project, files, days_ago=0):
        repo = self.store.open_project(project)
        head = repo.resolve_commit(MAIN_REF)
        new = repo.create_commit(CommitMutation(parent_commit=head, message="x", files=files, author=LIA,
                                                timestamp=int((NOW - timedelta(days=days_ago)).timestamp())))
        repo.compare_and_swap_ref(MAIN_REF, head, new)

    def text(self, path, headers=PT, status=200):
        answer = self.client.get(path, headers=headers)
        assert answer.status_code == status, (path, answer.status_code)
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", answer.text))


@pytest.fixture()
def site(tmp_path):
    return Site(tmp_path)


def card(card_id, title, body="", **meta):
    dumped = yaml.safe_dump({"section": card_id, "title": title, **meta}, allow_unicode=True, sort_keys=False)
    return f"# {card_id} - {title}\n\n```yaml\n{dumped}```\n\n{body}".encode()


# -- the built-in templates ------------------------------------------------------------------------


@pytest.mark.parametrize("name", PAGES)
def test_built_in_adapters_are_valid_and_speak_both_languages(name):
    raw = (TEMPLATES / name / "dashboard" / "adapter.yaml").read_bytes()
    assert check_adapter(raw) == []

    def look(value):
        if isinstance(value, dict):
            if "en" in value:
                assert set(value) == {"en", "pt"}, value
            for inner in value.values():
                look(inner)
        elif isinstance(value, list):
            for inner in value:
                look(inner)

    look(yaml.safe_load(raw))


@pytest.mark.parametrize("lang", ["en", "pt_br"])
@pytest.mark.parametrize("name", PAGES)
def test_a_new_project_shows_the_pages_of_its_method(site, name, lang):
    site.template(name, lang)
    first = site.client.get(f"/p/{name}", follow_redirects=False)
    assert first.status_code == 303 and first.headers["location"] == f"/p/{name}/{PAGES[name][0]}"
    for page in [*PAGES[name], "constitution", "overview", "finished", "map", "documents"]:
        for headers in (PT, EN):
            html = site.client.get(f"/p/{name}/{page}", headers=headers)
            assert html.status_code == 200, page
            assert html.text.count("<h1") == (2 if page == "constitution" else 1)
            assert not re.search(r"<h1[^>]*>\s*0 ", html.text), "an empty memory is explained, not a zero"
    assert "Bakery" in site.text("/")


def test_cards_made_through_the_server_reach_the_board(site):
    site.template("kanban")
    call = lambda command, **p: site.client.post(f"/v1/projects/kanban/commands/{command}", json=p).json()  # noqa: E731
    made = call("artifact.create", type="C", title="Sell bread")
    assert made["error"] is None, made
    card = made["data"]["id"]
    assert card.startswith("C-20") and card.endswith("-001")  # year, month, and number
    assert "Sell bread" in site.text("/p/kanban/board") and "Ainda não escolhido" in site.text("/p/kanban/board")
    head = made["new_commit"]
    moved = call("artifact.update", id=card, metadata={"status": "doing"}, base_commit=head)
    assert moved["error"] is None, moved
    assert "1 cartão em andamento" in site.text("/p/kanban/board")
    assert "passou de “Ainda não escolhido” para “Em andamento”" in site.text(f"/p/kanban/item/{card}")


def test_board_over_its_limit_is_the_main_message(site):
    site.template("kanban", limit_doing=3)
    for n in range(1, 5):
        site.commit("kanban", {f"cards/C-00{n}.md": card(f"C-00{n}", f"Card {n}", status="doing")}, days_ago=9 if n == 1 else 1)
    text = site.text("/p/kanban/board")
    assert "Há trabalho demais ao mesmo tempo em “Em andamento”: 4, e o limite é 3" in text
    assert "1 cartão não anda há 7 dias ou mais." in text and "Sem andar há 9 dias" in text
    assert "Há trabalho demais" in site.text("/")


def test_sprint_backlog_and_unknown_status(site):
    site.template("default")
    tasks = "## Focus\n\nBake *more* bread.\n\n| Task | Status | Detail |\n|--|--|--|\n| T-1 | [x] | Buy flour |\n| T-2 | [ ] | Light the oven |\n"
    site.commit("default", {
        "sprints/SPR-2026-01.md": card("SPR-2026-01", "S", tasks, status="doing", focus="Bread for all", sprint_risk="low"),
        "sprints/SPR-2026-02.md": card("SPR-2026-02", "Next one", status="planned"),
        "backlog/B-001.md": card("B-001", "Oven", status="todo", po_priority=1, dependencies=["B-002"]),
        "backlog/B-002.md": card("B-002", "Gas", status="todo", po_priority=2),
        "backlog/B-003.md": b"# B-003 - Old one\n\nNo metadata.\n",
    })
    sprint = site.text("/p/default/sprint")
    for expected in ("Bread for all", "Bake more bread", "1 de 2 terminou", "Risco: baixo", "Light the oven", "Não dá para dizer"):
        assert expected in sprint, expected
    backlog = site.text("/p/default/backlog")
    for expected in ("2 itens esperam a vez", "De 3 itens no total", "1 sem status", "Prioridade: crítica", "Depende de Gas", "Old one"):
        assert expected in backlog, expected
    assert "1 de 2 tarefas" in site.text("/p/default/sprints")
    assert "não tem metadados" in site.text("/p/default/item/B-003")


# -- every project ---------------------------------------------------------------------------------


def test_project_without_an_adapter_shows_documents_and_the_constitution(site):
    law = "# Constitution\n\nVersion: 1\nOwner: Lia\n\n## 1. Rules\n\nThe rules of the house, and the reasons for them.\n"
    site.store.create_project("notes", LIA, files={"CONSTITUTION.md": law.encode(), "ideas.md": b"# Ideas\n\ntext"})
    assert site.client.get("/p/notes", follow_redirects=False).headers["location"] == "/p/notes/documents"
    text = site.text("/p/notes/documents")
    assert "ainda não diz como quer ser mostrado" in text and "Ideas" in text
    html = site.client.get("/p/notes/constitution").text
    assert '<article class="law" lang="en">' in html and '<p class="fm">Version: 1<br' in html
    words = set(re.findall(r"\w+", law))
    assert words <= set(re.findall(r"\w+", re.sub(r"<[^>]+>", " ", html)))


def test_a_constitution_written_by_hand_is_whole(site):
    law = (Path(__file__).parent / "fixtures/memory/CONSTITUTION.md").read_text(encoding="utf-8")
    site.store.create_project("mdbind", LIA, files={"CONSTITUTION.md": law.encode()})
    article = re.search(r"<article.*</article>", site.client.get("/p/mdbind/constitution").text, re.S).group()
    assert set(re.findall(r"\w+", law)) <= set(re.findall(r"\w+", re.sub(r"<[^>]+>", " ", article)))


def test_a_broken_page_does_not_hide_the_others(site):
    site.template("kanban")
    raw = (TEMPLATES / "kanban/dashboard/adapter.yaml").read_text(encoding="utf-8")
    site.commit("kanban", {".mdb/dashboard/adapter.yaml": raw.replace("measure: finished_by_week", "measure: magic").encode()})
    assert "Não foi possível montar esta página" in site.text("/p/kanban/flow")
    assert "Quadro" in site.text("/p/kanban/board")
    site.commit("kanban", {".mdb/dashboard/adapter.yaml": b"{"})
    assert "O adaptador deste projeto tem um problema" in site.text("/p/kanban/documents")
    assert "O adaptador deste projeto tem um problema" in site.text("/")


def test_unknown_addresses(site):
    site.template("kanban")
    for path in ("/p/none", "/p/none/board", "/p/kanban/none", "/p/kanban/item/C-999", "/p/%2e%2e/x",
                 "/p/kanban/doc/none.md", "/p/kanban/doc/.mdb/memory.yaml", "/p/kanban/doc/../../x.md", "/p/KANBAN/board"):
        assert site.client.get(path).status_code == 404, path


def test_new_data_changes_the_tag(site):
    site.template("kanban")
    first = site.client.get("/p/kanban/board")
    tag = first.headers["etag"]
    assert site.client.get("/p/kanban/board", headers={"if-none-match": tag}).status_code in (200, 304)
    site.commit("kanban", {"cards/C-001.md": card("C-001", "Fresh", status="todo")})
    again = site.client.get("/p/kanban/board", headers={"if-none-match": tag})
    assert again.status_code == 200 and "Fresh" in again.text


# -- safety ----------------------------------------------------------------------------------------


def test_the_dashboard_cannot_write(site):
    site.template("kanban")
    repo = ReadOnlyMemory(site.store).open("kanban")
    assert isinstance(repo, ReadOnlyRepository)
    public = {n for n in dir(repo) if not n.startswith("_")}
    assert public == {"root", *ReadOnlyRepository._READS}
    for path in ("/", "/p/kanban/board"):
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            assert site.client.request(method, path).status_code == 405


def test_the_dashboard_can_be_off(tmp_path):
    for team in (False, True):
        config = ServerConfig(data_dir=tmp_path, team=team, dashboard=False)
        client = TestClient(MemoryServer(config).app, base_url="http://127.0.0.1")
        assert {client.get(path).status_code for path in ("/", "/p/x/y", "/signin")} == {404}
        assert client.get("/v1/health").status_code == 200


def test_headers_and_names_of_other_sites(site):
    site.template("kanban")
    answer = site.client.get("/p/kanban/board")
    policy = answer.headers["content-security-policy"]
    assert "default-src 'none'" in policy and "unsafe" not in policy and answer.headers["x-frame-options"] == "DENY"
    for host in ("evil.example", "evil.example:8765", "127.0.0.1.evil.example", ""):
        assert site.client.get("/", headers={"host": host}).status_code == 421, host
    assert site.client.get("/", headers={"host": "localhost:8765"}).status_code == 200


class Tags(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.found = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.found.append((tag, dict(attrs)))


HOSTILE = """<script>alert(1)</script> <img src=x onerror=alert(1)>

[a](javascript:alert(1)) [b](JaVaScRiPt:alert(1)) [c](data:text/html,x) [d](//evil.example) [e](/etc/passwd) [f](file:///etc)
[g](../../../etc/passwd) [h](https://example.com/?a="><script>) [i](\\\\evil.example) [j](vbscript:x) <https://ok.example>

![track](https://evil.example/pixel.png) <a href="https://evil.example" onclick="x">raw</a>

[@ref: board](../BOARD.md#kanban-board)

| <b>x</b> | `<script>` |
|--|--|
| ![p](https://evil.example/2.png) | <iframe src=x> |
"""


def test_hostile_text_is_only_text(site):
    site.template("kanban")
    evil = '"><script>alert(1)</script>'
    site.commit("kanban", {
        "cards/C-001.md": card("C-001", evil, HOSTILE, status="doing", owner=evil, reason="<img src=x>"),
        "cards/C-002.md": card("C-002", "x", status=evil),
        "decisions.md": f"# D\n\n* **DEC-001 (2026-01-01):** {evil} [x](javascript:alert(1)) ![i](https://evil.example/3.png)\n".encode(),
        "CONSTITUTION.md": ("# " + evil + "\n\n```yaml\nsection: constitution\nproject_name: '" + evil + "'\n```\n\n## Part " + evil
                            + "\n\n```yaml\nsection: '\"><script>'\n```\n\n" + HOSTILE).encode(),
        "evil.md": ("# T\n\n" + HOSTILE).encode(),
    })
    paths = ["/", *(f"/p/kanban/{p}" for p in PAGES["kanban"]), "/p/kanban/constitution", "/p/kanban/documents",
             "/p/kanban/item/C-001", "/p/kanban/item/C-002", "/p/kanban/doc/evil.md", "/p/kanban/overview", "/p/kanban/finished",
             "/p/kanban/finished?q=%22%3E%3Cscript%3E", "/p/kanban/map", "/p/kanban/map?at=C-001", "/p/kanban/map?q=%22%3E%3Cimg%20src=x%3E"]
    for path in paths:
        answer = site.client.get(path)
        assert answer.status_code == 200, path
        tags = Tags(answer.text).found
        assert [a for t, a in tags if t == "script"] == [a for t, a in tags if t == "script" and a.get("src", "").startswith("/_dashboard/")]
        assert sum(t == "script" for t, _ in tags) == 1 + ("/map" in path), path
        assert not {t for t, _ in tags} & {"img", "iframe", "object", "embed", "style", "base"}, path
        assert not [a for t, a in tags if t == "form" and (a.get("method") != "get" or "action" in a)], path
        for tag, attributes in tags:
            assert not [n for n in attributes if n.startswith("on") or n == "style"], (path, tag, attributes)
            href = attributes.get("href")
            if tag == "a" and href is not None:
                assert href.startswith(("#", "?lang=", "/p/", "https://")) or href == "/", (path, href)
                if href.startswith("https://"):
                    assert attributes["rel"] == "noopener noreferrer nofollow"
    assert any(a.get("href") == "/p/kanban/doc/BOARD.md#s-kanban-board" for _, a in Tags(site.client.get("/p/kanban/item/C-001").text).found)


# -- words -----------------------------------------------------------------------------------------


def test_every_sentence_has_the_same_values_in_both_languages():
    def names(value):
        return {n for s in ([value] if isinstance(value, str) else value) for n in re.findall(r"\{(\w+)", s)}

    for key, (english, portuguese) in _WORDS.items():
        assert names(english) == names(portuguese) and type(english) is type(portuguese), key


def test_language_of_the_person(site):
    assert choose_language(None, "pt-PT,en;q=0.5") == "pt-BR" and choose_language(None, "fr,en;q=0.3,pt;q=0.2") == "en"
    assert choose_language("en", "pt-BR") == "en" and choose_language("xx", None) == "en"
    assert '<html lang="pt-BR">' in site.client.get("/", headers=PT).text
    answer = site.client.get("/?lang=en", headers=PT, follow_redirects=False)
    assert answer.status_code == 303 and answer.headers["location"] == "/"
    assert '<html lang="en">' in site.client.get("/", headers=PT).text  # the cookie wins
    assert site.client.get("//evil.example/?lang=en", follow_redirects=False).headers.get("location", "/").count("//") == 0


def test_relative_times():
    now = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
    t = Language("pt-BR", now)
    shown = {re.sub(r"<[^>]+>", "", t.ago(int((now - timedelta(minutes=m)).timestamp()))) for m in (0, 5, 60, 1500, 4 * 1440)}
    assert shown == {"agora há pouco", "há 5 minutos", "há 1 hora", "ontem", "há 4 dias"}
    assert 'title="31 de dezembro de 2026"' in t.ago(datetime(2026, 12, 31).date()) and "em 2 dias" in t.ago(datetime(2026, 12, 31).date())
    assert Language("en", now).date(now.date()) == "December 29, 2026"


def test_language_of_a_text():
    assert guess_language("As regras da casa e o que não pode ser feito por uma pessoa sem os outros") == "pt-BR"
    assert guess_language("The rules of the house and what is not to be done") == "en"
    assert guess_language("xyz") is None


def test_metadata_is_hidden_only_after_a_heading():
    markdown = Markdown(lambda path: None, Language("en", NOW))
    html, parts = markdown.render("# T\n\n## A\n\n```yaml\nsection: x.a\n```\n\ntext\n\n```yaml\nsection: example\n```\n", "a.md")
    assert "example" in html and "x.a</" not in html and parts == [("s-x.a", "A")] and 'id="s-x.a"' in html


def test_the_server_code_names_no_method():
    folder = Path(mdbind.__file__).parent / "platform"
    files = [*folder.glob("dashboard_*.py"), *(folder / "dashboard").rglob("*.html"), *(folder / "dashboard").rglob("*.js")]
    for path in files:
        code = re.sub(r'""".*?"""|^\s*#.*$|\s#\s.*$|\{#.*?#\}', "", path.read_text(encoding="utf-8"), flags=re.S | re.M)
        code = code.replace("The Scrum and Kanban templates", "").replace("Os modelos Scrum e Kanban", "")
        assert not re.search(r"(?i)\b(sprints?|backlog|kanban|scrum|SPR|todo|doing)\b", code), path.name


def test_the_package_carries_the_files_of_the_pages():
    root = Path(__file__).parents[1]
    assert "platform/dashboard/**/*" in (root / "pyproject.toml").read_text() and "platform/dashboard" in (root / "MANIFEST.in").read_text()
    static = Path(mdbind.__file__).parent / "platform/dashboard/static"
    css = (static / "dashboard.css").read_text()
    for name in re.findall(r"url\(([^)]+)\)", css):
        assert (static / name).is_file(), name
    assert "http" not in css and {"figtree-OFL.txt", "caslon-OFL.txt"} <= {p.name for p in static.iterdir()}
