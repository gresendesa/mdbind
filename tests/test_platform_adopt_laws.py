"""The laws for a project that exists: proposed, and written only after an approval (B-099, DEC-028, item 9)."""

import json
from dataclasses import replace

import pytest
import yaml
from typer.testing import CliRunner

from mdbind import constitution as law
from mdbind.cli import app
from mdbind.platform.commands import CommandRequest
from mdbind.platform.git import Signature
from mdbind.platform.service import MemoryCommandService
from mdbind.platform.store import MAIN_REF, MemoryStore
from mdbind.template_packages import open_template

from tests.test_platform_projects import BUILT_IN, LAW, Site, but, locate_templates_dir

WHO = Signature("Ana", "ana@example.com")
HAND = "# Rules\n\n## 1. Work\n\nEverything is tested.\n"


@pytest.fixture()
def site(tmp_path):
    return Site(tmp_path / "data")


def old_constitution(template, language, stability):
    """As 1.6.0 wrote it: finished work is a title of the constitution, and there are no laws."""

    values = {**LAW, "choices": {**LAW["choices"], "stability": stability}, "immutable_confirmed": True}
    with open_template(locate_templates_dir() / template) as (_root, package):
        contract = package.constitution
    done = law.Placeholder("done", {"en": "Of the finished work", "pt_br": "Do trabalho concluído"}, {"en": "x", "pt_br": "x"}, True)
    contract = replace(contract, laws=(), placeholders=(*contract.placeholders[:3], done, *contract.placeholders[3:]))
    if stability == "super_rigid":
        values["articles"] = {**LAW["articles"], "limits": [{"text": "Nunca.", "change": "never"}]}
    text = law.render(contract, values, project_name="Horta", lang=language, today="2026-12-01")
    return text.replace(f"language: {language}\n", "")


class Old:
    """A project without laws, on the server."""

    def __init__(self, site, template="default", language="pt_br", stability="rigid", constitution=None, layout=None, trailer=True):
        made = site.create(but(project="novo", template=template, language=language))
        assert made["ok"], made
        files = {p: t.encode() for p, t in site.files("novo").items() if not p.startswith("laws/")}
        text = old_constitution(template, language, stability) if constitution is None else constitution
        files["CONSTITUTION.md"] = text.encode()
        if not text:
            del files["CONSTITUTION.md"]
        if layout:
            layout(files)
        site.store.create_project("horta", WHO, layout=yaml.safe_load(files[".mdb/memory.yaml"]), files=files,
                                  trailers={"Mdb-Template": f"{template}@0.3.0"} if trailer else {})
        self.site, self.language = site, language
        self.service, self.repo = MemoryCommandService(site.store), site.store.open_project("horta")

    def run(self, name, **params):
        params = {"project": "horta", "language": self.language, **params}
        return self.service.execute(CommandRequest(name, params, author=WHO))

    def shown(self, **params):
        result = self.run("laws.preview", **params)
        assert result.ok, result.to_dict()
        return result.data

    def adopt(self, code=None, **params):
        code = code or self.shown(**params)["code"]
        return self.run("laws.adopt", code=code, approved_by="Marta", **params)

    def head(self):
        return self.repo.resolve_commit(MAIN_REF)

    def refused(self, kind, name="laws.preview", **params):
        head = self.head()
        result = self.run(name, **params)
        assert not result.ok and result.error.type == kind, result.to_dict()
        assert self.head() == head
        return result.error.detail


@pytest.mark.parametrize("language", law.LANGUAGES)
@pytest.mark.parametrize("template", BUILT_IN)
def test_a_project_of_before_receives_the_laws_after_the_approval(site, template, language):
    old = Old(site, template, language)
    before, head = site.files(), old.head()
    shown = old.shown()
    assert old.head() == head and site.files() == before  # the preview writes nothing
    assert shown["template"] == template and shown["problems"] == [] and shown["listed"]
    made = old.adopt(shown["code"])
    assert made.ok, made.to_dict()
    after = site.files()
    assert sorted(made.affected_files) == shown["files"] == sorted(p for p in after if after[p] != before.get(p))
    assert {p for p in before if before[p] != after[p]} == {"CONSTITUTION.md"}
    assert {p for p in after if p.startswith("laws/")} == {f"laws/{w['id']}.md" for w in shown["laws"]}
    assert old.repo.history(MAIN_REF, limit=1)[0].trailers["Mdb-Approved-By"] == "Marta"
    assert f"language: {language}" in after["laws/memory.md"] and "owner: Ana" in after["laws/memory.md"]
    # the rules of before stay, with their numbers
    kept = before["CONSTITUTION.md"].replace("last_updated: '2026-12-01'", "")
    start = after["CONSTITUTION.md"][:after["CONSTITUTION.md"].index("defines: laws")]
    assert all(line in start for line in kept.splitlines()) and "Regra de done." in start
    assert "section: constitution.art-6\n" in after["CONSTITUTION.md"] and "Regra de done." in shown["already"]["done"]
    # and the laws behave as those of a new project
    assert site.client.get("/p/horta/constitution").status_code == 200
    change = {"changes": [{"action": "delete", "path": "laws/done.md"}], "base_commit": old.head()}
    result = old.service.execute(CommandRequest("file.change", {"project": "horta", **change}, author=WHO))
    assert result.error.type == "approval_required"


def test_the_text_has_the_new_title_and_the_changed_law(site):
    old = Old(site)
    laws = {"done": [{"text": "Davi confere no celular."}]}
    shown = old.shown(laws=laws, without=["closing"])
    assert "Das leis complementares" in shown["text"] and "Davi confere no celular." in shown["text"]
    assert "encerramento" not in shown["text"] and "O idioma oficial" not in shown["text"]
    assert [w["id"] for w in shown["laws"] if w["changed"]] == ["done"]
    assert old.adopt(shown["code"], laws=laws, without=["closing"]).data == {
        "laws": ["done", "memory", "naming", "planning", "sessions"], "listed": True}
    assert "laws/closing.md" not in site.files() and "closing.md" not in site.files()["CONSTITUTION.md"]


@pytest.mark.parametrize("stability", ["flexible", "semi_rigid", "rigid", "super_rigid"])
def test_every_stability_that_changes_lists_the_laws(site, stability):
    text = old_constitution("default", "pt_br", "rigid").replace("stability: rigid", f"stability: {stability}")
    if stability == "super_rigid":
        text = old_constitution("default", "pt_br", stability)
    old = Old(site, constitution=text)
    assert old.adopt().ok and "defines: laws" in site.files()["CONSTITUTION.md"]


def test_an_immutable_constitution_does_not_change(site):
    old = Old(site, constitution=old_constitution("default", "pt_br", "rigid").replace("stability: rigid", "stability: immutable"))
    before = site.files()["CONSTITUTION.md"]
    assert old.shown()["listed"] is False and old.shown()["text"] == ""
    made = old.adopt()
    assert made.ok and made.data["listed"] is False and site.files()["CONSTITUTION.md"] == before
    assert "laws/memory.md" in site.files()


@pytest.mark.parametrize("text", [HAND, ""])
def test_a_constitution_written_by_hand_or_missing(site, text):
    old = Old(site, constitution=text)
    assert old.shown()["listed"] is bool(text) and old.shown()["already"] == {}
    assert old.adopt().ok
    if text:
        assert site.files()["CONSTITUTION.md"].startswith(HAND) and "constitution.art-1" in site.files()["CONSTITUTION.md"]


def test_numbers_continue_after_articles_without_metadata():
    with open_template(locate_templates_dir() / "minimal") as (_root, package):
        text, _ = law.with_laws("# R\n\n### Art. 7º\n\nx\n", package.constitution, lang="pt_br", today="2026-12-31")
    assert "section: constitution.art-8\n" in text


def old_ids(files):
    files[".mdb/memory.yaml"] = files[".mdb/memory.yaml"].replace(b"B-{year}-{month}-{n:03d}", b"B-{n:03d}")


def test_a_law_that_disagrees_with_the_ids_in_use_has_no_code(site):
    old = Old(site, layout=old_ids)
    shown = old.shown()
    assert shown["code"] is None and shown["id_formats"]["B"] == "B-NNN" and "B-YYYY-MM-NNN" in shown["problems"][0]
    old.refused("invalid_request", "laws.adopt", code="x", approved_by="Marta")
    naming = next(w for w in shown["laws"] if w["id"] == "naming")["articles"]
    naming[0]["items"][0] = "item do backlog: B-NNN, como B-001"
    fixed = {"laws": {"naming": naming}}
    assert old.shown(**fixed)["problems"] == [] and old.adopt(**fixed).ok
    assert "B-NNN" in site.files()["laws/naming.md"]


def test_only_what_was_shown_is_written(site):
    old = Old(site)
    code = old.shown()["code"]
    old.refused("preview_required", "laws.adopt", code="x", approved_by="Marta")
    old.refused("preview_required", "laws.adopt", code=code, approved_by="Marta", without=["done"])
    old.refused("invalid_request", "laws.adopt", code=code)
    old.refused("invalid_request", "laws.adopt", code=code, approved_by=" ")
    edit = [{"action": "edit", "path": "CONSTITUTION.md", "old_text": "Regra de done.", "new_text": "Outra."}]
    changed = old.service.execute(CommandRequest("file.change", {"project": "horta", "changes": edit, "approved_by": "Ana"}, author=WHO))
    assert changed.ok, changed.to_dict()
    old.refused("preview_required", "laws.adopt", code=code, approved_by="Marta")  # the constitution is another one now
    old.service.clock = lambda: 4_000_000_000.0
    old.refused("preview_required", "laws.adopt", code=old.shown()["code"][::-1], approved_by="Marta")


def test_a_repeated_adoption_writes_once(site):
    old = Old(site)
    code = old.shown()["code"]
    first = old.adopt(code, request_id="request-1")
    again = old.adopt(code, request_id="request-1")
    assert again.ok and again.new_commit == first.new_commit == old.head()
    assert again.data == {**first.data, "replayed": True}
    assert "already has laws" in old.refused("invalid_request")


@pytest.mark.parametrize("params, reason", [
    ({"without": ["nada"]}, "unknown law: nada"), ({"laws": {"nada": [{"text": "x"}]}}, "unknown law: nada"),
    ({"laws": {"done": []}}, "list of all its articles"), ({"laws": {"done": [{"text": "[@include: x](/etc/passwd)"}]}}, "must not contain"),
    ({"laws": {"done": [{"text": "x", "change": "never"}]}}, "change"), ({"template": "nada"}, "unknown template"),
    ({"template": "../x"}, "template"), ({"language": "fr"}, "language"),
    ({"without": ["memory", "sessions", "naming", "planning", "done", "closing"]}, "no law is left"),
])
def test_wrong_answers_are_refused(site, params, reason):
    assert reason in Old(site).refused("invalid_request", **params)


def test_the_language_is_never_assumed(site):
    old = Old(site)
    result = old.service.execute(CommandRequest("laws.preview", {"project": "horta"}, author=WHO))
    assert result.error.type == "invalid_request" and "language" in result.error.detail


def test_a_file_in_the_place_of_a_law_is_not_replaced(site):
    old = Old(site, layout=lambda files: files.update({"laws/done.md": b"# Notes\n"}))
    assert "laws/done.md already exists" in old.refused("invalid_request")
    assert old.adopt(without=["done"]).ok and site.files()["laws/done.md"] == "# Notes\n"


def test_the_template_of_an_imported_project(site):
    old = Old(site, trailer=False)  # its dashboard says it
    assert old.shown()["template"] == "default"


def test_without_a_known_template_the_caller_says_it(site):
    old = Old(site, "minimal", trailer=False)
    assert "give 'template'" in old.refused("invalid_request")
    assert old.shown(template="minimal")["code"]


def test_who_may_only_read_does_not_adopt():
    from mdbind.platform.schema import COMMANDS

    assert COMMANDS["laws.adopt"]["mutating"] and not COMMANDS["laws.preview"]["mutating"]


# -- mdb laws ------------------------------------------------------------------------------------------


def mdb(*args, **more):
    return CliRunner().invoke(app, ["laws", *args], **more)


@pytest.fixture()
def folder(tmp_path):
    """A local memory of 1.6.0, whose configuration says the template."""

    made = CliRunner().invoke(app, ["init", "-r", str(tmp_path / "p"), "--lang", "pt_br", "--hook-placement", "none", "-t", str(packed(tmp_path))])
    assert made.exit_code == 0, made.output
    root = tmp_path / "p" / "engineering"
    for path in (root / "laws").iterdir():
        path.unlink()
    (root / "CONSTITUTION.md").write_text(old_constitution("engineering", "pt_br", "rigid"), encoding="utf-8")
    return root


def packed(tmp_path):
    from mdbind.template_packages import pack_template_package

    pack_template_package(locate_templates_dir() / "engineering", tmp_path / "t.zip")
    return tmp_path / "t.zip"


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in root.rglob("*") if p.is_file()}


def test_a_local_memory_receives_the_laws(folder, tmp_path):
    before, local = tree(folder), ["--root", str(folder), "--language", "pt_br"]
    shown = mdb(*local)
    assert shown.exit_code == 0 and "Das leis complementares" in shown.output and "engineering" in shown.output, shown.output
    assert tree(folder) == before
    assert mdb(*local, "--code", "x", "--approved-by", "Ana").exit_code == 1 and mdb(*local, "--code", "x").exit_code == 1
    assert tree(folder) == before
    (tmp_path / "laws.yaml").write_text("done:\n  - text: Davi confere.\n", encoding="utf-8")
    local += ["--from", str(tmp_path / "laws.yaml"), "--without", "sessions"]
    data = json.loads(mdb(*local, "--json").output)
    made = mdb(*local, "--code", data["code"], "--approved-by", "Ana")
    after = tree(folder)
    assert made.exit_code == 0 and sorted(p for p in after if after[p] != before.get(p)) == data["files"], made.output
    assert "Davi confere." in after["laws/done.md"] and "laws/sessions.md" not in after
    checked = CliRunner().invoke(app, ["validate", "--root", str(folder)])
    assert checked.exit_code == 0, checked.output
    assert "already has laws" in mdb(*local).output


def test_local_mistakes_have_a_short_message(tmp_path, folder):
    for args in (["--root", str(tmp_path)], ["--root", str(folder), "--template", "nada"], ["--root", str(folder), "--from", str(tmp_path / "x")]):
        result = mdb("--language", "pt_br", *args)
        assert result.exit_code == 1 and "Error:" in result.output, result.output
    assert mdb("--root", str(folder), "--language", "fr").exit_code == 1


def test_mdb_and_mcp_on_a_running_server(site, tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    from mdbind.platform.server import MemoryServer, ServerConfig

    from tests.test_platform_mcp import Running, mcp_session

    Old(site)
    before = site.files()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    (tmp_path / "code" / ".mdb").mkdir(parents=True)
    monkeypatch.chdir(tmp_path / "code")
    with Running(MemoryServer(ServerConfig(data_dir=site.data))) as running:
        (tmp_path / "code" / ".mdb" / "remote.yaml").write_text(yaml.safe_dump({"url": running.base, "project": "horta"}))

        async def preview(client):
            return (await client.call_tool("laws_preview", {"project": "horta", "language": "pt_br"})).structured_content

        told = mcp_session(running)(preview)
        shown = mdb("--language", "pt_br", "--json")
        assert shown.exit_code == 0 and json.loads(shown.output) == told["data"], shown.output
        assert site.files() == before
        refused = mdb("--language", "pt_br", "--code", "x", "--approved-by", "Marta")
        assert refused.exit_code == 1 and "not the laws that were shown" in refused.output
        made = mdb("--language", "pt_br", "--code", told["data"]["code"], "--approved-by", "Marta")
        assert made.exit_code == 0 and "laws/done.md" in made.output and "in commit" in made.output, made.output
        assert "already has laws" in mdb("--language", "pt_br").output
