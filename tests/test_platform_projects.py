"""Creation of projects on the server, from a template and an approved constitution (B-084)."""

import copy
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
import yaml
from starlette.testclient import TestClient

from mdbind.cli import locate_templates_dir
from mdbind.platform.auth import Caller
from mdbind.platform.git import Signature
from mdbind.platform.projects import ProjectCreator
from mdbind.platform.server import MemoryServer, ServerConfig
from mdbind.platform.store import MAIN_REF, MemoryStore, ProjectExistsError
from mdbind.template_packages import pack_template_package

ANA = {"X-Mdb-Author": "Ana <ana@example.com>"}
RUI = {"X-Mdb-Author": "Rui <rui@example.com>"}
LAW = {
    "constituent": "Ana",
    "choices": {"origin": "dogmatic", "purpose": "guarantee", "extension": "synthetic", "stability": "flexible"},
    "articles": {name: [{"text": f"Regra de {name}."}] for name in ("project", "people", "agents", "done", "changes")},
}
ANALYSIS = {
    "practice": {"class": "nominal", "reason": "A meta ainda depende da prática."},
    "ideology": {"class": "orthodox", "reason": "Segue uma só ideia."},
    "content": {"class": "material", "reason": "Trata de poder e limites."},
    "permitted": True,
}
NEW = {"project": "horta", "template": "default", "language": "pt_br", "name": "Horta da Vila", "constitution": LAW}
BUILT_IN = ["default", "engineering", "kanban", "minimal", "product"]


class Site:
    def __init__(self, data):
        self.data = data
        self.server = MemoryServer(ServerConfig(data_dir=data, mcp=False))
        self.client = TestClient(self.server.app, base_url="http://127.0.0.1:8765")
        self.store = self.server.store

    def preview(self, body=NEW, who=ANA):
        return self.client.post("/v1/project-previews", json=body, headers=who).json()

    def create(self, body=NEW, code=None, who=ANA):
        code = code or self.preview(body, who)["data"]["code"]
        return self.client.post("/v1/projects", json={**body, "code": code}, headers=who).json()

    def files(self, project="horta"):
        repo = self.store.open_project(project)
        return {k: v.decode() for k, v in repo.read_files(repo.resolve_commit(MAIN_REF)).items()}


@pytest.fixture()
def site(tmp_path):
    return Site(tmp_path / "data")


def but(**changes):
    body = copy.deepcopy(NEW)
    body.update(changes)
    return body


def law(**changes):
    return but(constitution={**copy.deepcopy(LAW), **changes})


def test_the_templates_and_what_they_ask(site):
    listed = site.client.get("/v1/templates").json()
    assert [t["template"] for t in listed["data"]["templates"]] == BUILT_IN and all(t["description"] for t in listed["data"]["templates"])
    told = site.client.get("/v1/templates/kanban?language=pt_br").json()["data"]
    assert told["definitions"] == 8 and told["placeholders"][0]["description"] == "O que o projeto resolve, e para quem."
    assert [s["name"] for s in told["settings"]] == ["limit_doing", "limit_blocked"]
    assert [c["id"] for c in told["analysis"]] == ["practice", "ideology", "content"]
    assert site.client.get("/v1/templates/nothing").status_code == 404
    assert site.client.get("/v1/templates/kanban?language=xx").status_code == 400
    assert "project.create" in site.client.get("/v1/schema").json()["server_commands"]


@pytest.mark.parametrize("language", ["en", "pt_br"])
@pytest.mark.parametrize("template", BUILT_IN)
def test_what_is_created_is_what_was_shown(site, template, language):
    body = but(template=template, language=language, analysis=ANALYSIS)
    shown = site.preview(body)
    assert shown["ok"], shown
    assert site.store.list_projects() == []  # a preview writes nothing
    made = site.create(body, shown["data"]["code"])
    assert made["ok"] and made["new_commit"] == made["data"]["commit"], made
    files = site.files()
    assert files["CONSTITUTION.md"] == shown["data"]["constitution"] and files["constitution-analysis.md"] == shown["data"]["analysis"]
    assert sorted(files) == shown["data"]["files"] == made["affected_files"]
    everything = "\n".join(files.values())
    assert "canary" not in everything and "{{" not in everything and "{%" not in everything
    repo = site.store.open_project("horta")
    (entry,) = repo.history(MAIN_REF)  # one commit
    assert entry.author == Signature("Ana", "ana@example.com") and entry.trailers["Mdb-Template"].startswith(f"{template}@")
    assert list((site.data / "tmp").iterdir()) == []
    assert site.client.get("/p/horta/constitution").status_code == 200 and site.client.get("/p/horta").status_code == 200


def test_the_new_memory_accepts_work(site):
    site.create(but(template="kanban", settings={"limit_doing": 3}))
    assert "wip_limits: { doing: 3 }" in site.files()["BOARD.md"]
    made = site.client.post("/v1/projects/horta/commands/artifact.create", json={"type": "C", "title": "Regar"}).json()
    assert made["ok"], made
    site.create(but(project="notas", template="minimal"))
    assert site.client.post("/v1/projects/notas/commands/artifact.create", json={"type": "B", "title": "x"}).json()["error"]["type"] == "invalid_request"


def test_another_text_needs_another_preview(site):
    code = site.preview()["data"]["code"]
    other = {**copy.deepcopy(LAW), "articles": {**LAW["articles"], "done": [{"text": "Outra regra."}]}}
    for body in (but(constitution=other), but(name="Outra"), but(project="outra"), but(template="kanban"), but(language="en"), but(analysis=ANALYSIS)):
        refused = site.client.post("/v1/projects", json={**body, "code": code}, headers=ANA)
        assert refused.status_code == 409 and refused.json()["error"]["type"] == "preview_required", refused.json()
    for bad in ("x", "é" * 40, code[:-1]):
        assert site.create(code=bad)["error"]["type"] == "preview_required"
    assert site.create(code=code, who=RUI)["error"]["type"] == "preview_required"  # it was shown to another person
    assert Site(site.data).create(code=code)["error"]["type"] == "preview_required"  # after a restart
    assert site.client.post("/v1/projects", json=NEW, headers=ANA).json()["error"]["type"] == "invalid_request"  # no code
    assert site.store.list_projects() == []
    assert site.create(code=code)["ok"]


def test_an_existing_project_never_changes(site):
    code = site.preview()["data"]["code"]
    first = site.create(code=code)
    again = site.create(code=code)  # the answer was lost, and the agent repeats the call
    assert again["ok"] and again["data"]["replayed"] and again["new_commit"] == first["new_commit"]
    assert site.preview()["error"]["type"] == "project_exists"
    assert site.create(but(name="Outra"), code)["error"]["type"] == "project_exists"
    assert site.create(code=code, who=RUI)["error"]["type"] == "project_exists"
    site.client.post("/v1/projects/horta/commands/artifact.create", json={"type": "B", "title": "x"})
    head = site.store.open_project("horta").resolve_commit(MAIN_REF)
    assert site.create(code=code)["error"]["type"] == "project_exists"
    assert site.store.open_project("horta").resolve_commit(MAIN_REF) == head


def test_two_creations_at_the_same_time(tmp_path):
    store = MemoryStore(tmp_path)
    start = threading.Barrier(8)

    def create(n):
        start.wait()
        try:
            store.create_project("horta", Signature(f"P{n}", "p@example.com"), files={"a.md": str(n).encode()})
            return n
        except ProjectExistsError:
            return None

    with ThreadPoolExecutor(8) as pool:
        done = [n for n in pool.map(create, range(8)) if n is not None]
    repo = store.open_project("horta")
    assert len(done) == 1 and repo.read_blob(repo.resolve_commit(MAIN_REF), "a.md").data == str(done[0]).encode()
    assert list((tmp_path / "tmp").iterdir()) == []


def test_what_is_missing_is_told(site):
    refused = site.preview(law(articles={"project": [{"text": "x"}]}, choices={"origin": "dogmatic"}))
    assert refused["error"]["type"] == "invalid_request" and refused["data"]["definitions"] == 8
    assert refused["data"]["missing"] == ["people", "agents", "done", "purpose", "extension", "stability"] and refused["data"]["left"] == 6


@pytest.mark.parametrize("body, reason", [
    (law(constituent='Ana" x: "y'), "constituent"), (law(constituent="Ana: x"), "constituent"), (law(constituent="Ana # x"), "constituent"),
    (law(constituent="[@include: x](y)"), "constituent"), (law(constituent="42"), "constituent"),
    (but(name="{{ 7 * 7 }}"), "name"), (but(name="a\nb"), "name"), (but(name="*x"), "name"), (but(name="  "), "name"),
    (but(settings={"other": 1}), "unknown setting"), (but(template="kanban", settings={"limit_doing": "{{ x }}"}), "limit_doing"),
    (but(analysis={**ANALYSIS, "permitted": False}), "permitted"),
    (but(analysis={**ANALYSIS, "practice": {"class": "other", "reason": "x"}}), "practice"),
    (but(analysis={**ANALYSIS, "ideology": {"class": "orthodox", "reason": "# x"}}), "ideology"),
    (but(project="../x"), "project"), (but(template="../default"), "template"), (but(template="https://x/y.zip"), "template"),
    (but(extra=1), "extra"), (law(choices="x"), "choices"),
])
def test_hostile_or_wrong_values_are_refused(site, body, reason):
    refused = site.preview(body)
    assert refused["error"]["type"] == "invalid_request" and reason in refused["error"]["detail"], refused
    assert site.store.list_projects() == []


def test_the_analysis_is_marked_as_a_forecast_of_the_ai(site):
    site.create(but(analysis=ANALYSIS))
    head = yaml.safe_load(site.files()["constitution-analysis.md"].split("```yaml\n")[1].split("```")[0])
    assert head["written_by"] == "ai" and head["forecast"] is True and head["practice"] == "nominal"
    assert "constitution-analysis.md#constitution-analysis" in site.files()["CONSTITUTION.md"]
    site.create(but(project="sem"))
    assert "constitution-analysis.md" not in site.files("sem") and "Análise" not in site.files("sem")["CONSTITUTION.md"]


def test_packages_of_the_administrator(site, tmp_path):
    own = site.data / "templates"
    own.mkdir(parents=True)
    source = locate_templates_dir() / "minimal"
    pack_template_package(source, own / "garden.zip")
    pack_template_package(source, own / "kanban.zip")  # cannot replace the one of MdBind
    (own / "broken.zip").write_bytes(b"not a zip")
    (own / "Bad Name.zip").write_bytes(b"x")
    names = [t["template"] for t in site.client.get("/v1/templates").json()["data"]["templates"]]
    assert names == sorted([*BUILT_IN, "garden"])
    assert site.create(but(template="garden"))["ok"]
    assert site.preview(but(project="k", template="kanban"))["data"]["files"].count("BOARD.md") == 1
    assert site.preview(but(project="b", template="broken"))["error"]["type"] == "validation_failed"


def test_a_package_cannot_run_code_or_leave_the_memory(site, tmp_path):
    import shutil

    own = site.data / "templates"
    own.mkdir(parents=True)
    for name, change in {
        "code": lambda r: (r / "en/minimal/todo.md.j2").write_text("{{ ''.__class__.__mro__[1].__subclasses__() }}"),
        "broken-memory": lambda r: (r / "en/minimal/todo.md.j2").write_text("# A\n\n```yaml\nsection: a\n```\n\n[@ref: x](nothing.md#x)\n"),
        "outside": lambda r: (r / "manifest.yaml").write_text((r / "manifest.yaml").read_text().replace("target: minimal/todo.md", "target: other/todo.md")),
    }.items():
        root = tmp_path / name
        shutil.copytree(locate_templates_dir() / "minimal", root)
        change(root)
        pack_template_package(root, own / f"{name}.zip")
        refused = site.preview(but(template=name, language="en"))
        assert refused["error"]["type"] == "validation_failed", (name, refused)
    assert site.store.list_projects() == []


def test_the_first_way_to_create_still_works(site):
    made = site.client.post("/v1/projects", json={"project": "old"}, headers=ANA).json()
    assert made["ok"] and made["affected_files"] == [".mdb/memory.yaml"]


def test_the_routes_ask_for_a_token_in_team_mode(tmp_path):
    client = TestClient(MemoryServer(ServerConfig(data_dir=tmp_path, team=True, mcp=False)).app)
    for answer in (client.get("/v1/templates"), client.get("/v1/templates/kanban"), client.post("/v1/project-previews", json=NEW),
                   client.post("/v1/projects", json={**NEW, "code": "x"})):
        assert answer.status_code == 401 and answer.json()["error"]["type"] == "unauthorized"


def test_the_text_of_one_day_is_not_created_in_the_next(tmp_path):
    now = [1_800_000_000.0]
    creator = ProjectCreator(MemoryStore(tmp_path), clock=lambda: now[0], errors_for_tree=lambda files: ())
    who = Caller(Signature("Ana", "ana@example.com"))
    code = creator.execute("project.preview", NEW, who).data["code"]
    now[0] += 86_400
    assert creator.execute("project.create", {**NEW, "code": code}, who).error.type == "preview_required"
