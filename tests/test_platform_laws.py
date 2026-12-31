"""The laws of a project on the server: description, preview, creation, and approval of a change (B-099, DEC-028)."""

import copy

import pytest
import yaml
from typer.testing import CliRunner

from mdbind import constitution as law
from mdbind.cli import app, locate_templates_dir
from mdbind.law_agreement import disagreements, in_words, layout_for_laws
from mdbind.platform.commands import CommandRequest
from mdbind.platform.git import Signature
from mdbind.platform.service import MemoryCommandService
from mdbind.platform.store import MAIN_REF
from mdbind.template_packages import pack_template_package

from tests.test_platform_projects import ANA, BUILT_IN, LAW, Site, but

WHO = Signature("Ana", "ana@example.com")
ANSWERS = {**copy.deepcopy(LAW), "articles": {k: v for k, v in LAW["articles"].items() if k != "done"}}


@pytest.fixture()
def site(tmp_path):
    return Site(tmp_path / "data")


def body(laws=None, **changes):
    return but(constitution={**copy.deepcopy(ANSWERS), **({"laws": laws} if laws is not None else {})}, **changes)


def told(site, template="default", language="pt_br"):
    return {w["id"]: w for w in site.client.get(f"/v1/templates/{template}?language={language}").json()["data"]["laws"]}


def naming(site, old="B-AAAA-MM-NNN, como B-2027-01-001", new="B-NNN, como B-001"):
    articles = told(site)["naming"]["articles"]
    assert old in articles[0]["items"][0]
    articles[0]["items"][0] = articles[0]["items"][0].replace(old, new)
    return {"naming": articles}


class Work:
    """The project after its creation, changed by an agent."""

    def __init__(self, site, **changes):
        made = site.create(body(**changes))
        assert made["ok"], made
        self.site, self.service, self.repo = site, MemoryCommandService(site.store), site.store.open_project("horta")

    def files(self):
        return self.site.files()

    def change(self, *changes, **params):
        rows = [{"action": action, "path": path, **more} for action, path, more in changes]
        params = {"project": "horta", "changes": rows, "base_commit": self.repo.resolve_commit(MAIN_REF), **params}
        return self.service.execute(CommandRequest("file.change", params, author=WHO))

    def refused(self, kind, *changes, **params):
        head = self.repo.resolve_commit(MAIN_REF)
        result = self.change(*changes, **params)
        assert not result.ok and result.error.type == kind, result.to_dict()
        assert self.repo.resolve_commit(MAIN_REF) == head
        return result.error.detail


def edit(path, old, new):
    return ("edit", path, {"old_text": old, "new_text": new})


# -- description, preview, and creation ------------------------------------------------------------


@pytest.mark.parametrize("language", law.LANGUAGES)
@pytest.mark.parametrize("template", BUILT_IN)
def test_the_description_has_the_laws_that_enter(site, template, language):
    laws = told(site, template, language)
    assert {"memory", "sessions", "done"} <= set(laws)
    everything = {k: w["articles"] for k, w in laws.items()}  # sent back as they came, nothing is different
    plain = site.preview(body(template=template, language=language))
    same = site.preview(body(everything, template=template, language=language))
    assert plain["ok"] and plain["data"] == same["data"]
    assert plain["data"]["laws"] == [{**{k: w[k] for k in ("id", "title", "about")}, "changed": False} for w in laws.values()]


def test_only_the_changed_law_is_different_and_it_is_shown(site):
    site.create(body(project="igual"))
    done = told(site)["done"]["articles"][:-1] + [{"text": "Davi confere no celular."}]
    shown = site.preview(body({"done": done}))["data"]
    assert [w["id"] for w in shown["laws"] if w["changed"]] == ["done"]
    assert "Davi confere no celular." in shown["text"] and "# Lei nº 5 - Do trabalho pronto" in shown["text"]
    assert "Lei nº 1 - Da memória" not in shown["text"]
    assert site.create(body({"done": done}), shown["code"])["ok"]
    old, new = site.files("igual"), site.files()
    assert [name for name in old if old[name] != new[name]] == ["laws/done.md"]


def test_a_changed_law_needs_its_own_preview(site):
    code = site.preview(body())["data"]["code"]
    assert site.create(body({"done": [{"text": "Outra regra."}]}), code)["error"]["type"] == "preview_required"


@pytest.mark.parametrize("laws, reason", [
    ({"other": [{"text": "x"}]}, "unknown law: other"), ({"done": []}, "list of all its articles"), ({"done": "x"}, "done"),
    ({"done": [{"text": "x", "change": "never"}]}, "change"), ({"done": [{"text": "{{ x }}"}]}, "must not contain"),
    ({"done": [{"text": "[@include: x](/etc/passwd)"}]}, "must not contain"), ("x", "laws"), ({"../x": [{"text": "x"}]}, "unknown law"),
])
def test_wrong_laws_are_refused(site, laws, reason):
    refused = site.preview(body(laws))
    assert refused["error"]["type"] == "invalid_request" and reason in refused["error"]["detail"], refused


def test_the_conversation_asks_about_the_laws(site):
    text = site.client.get("/v1/templates/default").json()["data"]["conversation"]
    for part in ("one line for each law", "keep them or to change something", "constitution.laws", "data.laws"):
        assert part in " ".join(text.split()), part


# -- the format of the IDs, and the language ---------------------------------------------------------


def test_the_ids_follow_the_law(site):
    shown = site.preview(body(naming(site)))["data"]
    assert shown["id_formats"] == {"B": "B-NNN", "SPR": "SPR-YYYY-MM-NNN", "DEC": "DEC-YYYY-MM-NNN", "EXP": "EXP-YYYY-MM-NNN"}
    assert site.create(body(naming(site)))["ok"]
    made = site.client.post("/v1/projects/horta/commands/artifact.create", json={"type": "B", "title": "Regar"}, headers=ANA).json()
    assert made["data"]["id"] == "B-001"


@pytest.mark.parametrize("new, reason", [
    ("B-NNN ou B-AAAA-NNN", "more than one format"), ("B-MM-NNN", "YYYY comes before MM"), ("ITEM-NNN", "but not the letters"),
])
def test_a_format_that_the_server_cannot_use_is_refused(site, new, reason):
    refused = site.preview(body(naming(site, new=new)))
    assert refused["error"]["type"] == "invalid_request" and reason in refused["error"]["detail"], refused


def test_a_law_that_does_not_speak_of_ids_keeps_the_formats(site):
    shown = site.preview(body({"naming": [{"text": "Cada registro tem um ID."}]}))
    assert shown["ok"] and shown["data"]["id_formats"]["B"] == "B-YYYY-MM-NNN"


def test_the_rule_and_the_field_of_the_language_agree(site):
    memory = told(site)["memory"]["articles"]
    memory[0]["text"] = "O idioma oficial desta memória é o inglês."
    assert "official language" in site.preview(body({"memory": memory}))["error"]["detail"]
    memory[0]["text"] = "O idioma oficial é o português do Brasil, e o código fica em inglês."
    assert site.preview(body({"memory": memory}))["ok"]


@pytest.mark.parametrize("words, id_format", [("B-YYYY-MM-NNN", "B-{year}-{month}-{n:03d}"), ("B-2027-NN", "B-2027-{n:02d}"), ("B-N", "B-{n}")])
def test_a_format_in_words_and_in_the_layout(words, id_format):
    assert in_words(id_format) == words
    raw = yaml.safe_dump({"layout_version": 1, "artifact_types": {"B": {"directory": "b", "id_format": "B-{n:09d}"}}}).encode()
    made, problems = layout_for_laws(raw, [f"item: {words.replace('YYYY', 'AAAA')}, sub-B-NNN"], [])
    assert not problems and yaml.safe_load(made)["artifact_types"]["B"]["id_format"] == id_format
    assert layout_for_laws(raw, ["nothing"], ["B-NNN"]) == (raw, [])


@pytest.mark.parametrize("layout", [b"", b"[", b"- a", b"artifact_types: 1", b"artifact_types: {B: 2}"])
def test_a_broken_layout_does_not_stop_the_check(layout):
    assert disagreements({"laws/a.md": b"```yaml\n[\n```\nB-NNN", ".mdb/memory.yaml": layout}) == set()


def test_init_follows_the_law_too(site, tmp_path):
    pack_template_package(locate_templates_dir() / "default", tmp_path / "t.zip")
    for name, new, code in (("ok", "B-NNN", 0), ("bad", "B-MM-NNN", 1)):
        (tmp_path / "v.yaml").write_text(yaml.safe_dump({**ANSWERS, "laws": naming(site, new=new)}))
        made = CliRunner().invoke(app, ["init", "-t", str(tmp_path / "t.zip"), "-r", str(tmp_path / name), "--lang", "pt_br", "--constitution",
                                        str(tmp_path / "v.yaml"), "--var", "project_name=Horta", "--var", "owner=Ana", "--hook-placement", "none"])
        assert made.exit_code == code, made.output
    layout = yaml.safe_load((tmp_path / "ok/scrum/.mdb/memory.yaml").read_text())
    assert layout["artifact_types"]["B"]["id_format"] == "B-{n:03d}" and not (tmp_path / "bad/scrum").exists()


# -- the approval of a change ------------------------------------------------------------------------


@pytest.mark.parametrize("stability", ["flexible", "immutable"])
def test_a_law_changes_only_with_an_approval(site, stability):
    answers = {**copy.deepcopy(ANSWERS), "choices": {**LAW["choices"], "stability": stability}, "immutable_confirmed": True}
    assert site.create(but(constitution=answers))["ok"]
    work = Work.__new__(Work)
    work.site, work.service, work.repo = site, MemoryCommandService(site.store), site.store.open_project("horta")
    change = edit("laws/done.md", "nunca declara pronto", "não declara pronto")
    assert "approval of the person" in work.refused("approval_required", change)
    assert work.change(change, approved_by="Ana").ok
    entry = work.repo.history(MAIN_REF, limit=1)[0]
    assert entry.trailers["Mdb-Approved-By"] == "Ana" and "não declara pronto" in work.files()["laws/done.md"]


def test_no_law_leaves_or_enters_in_silence(site):
    work = Work(site)
    text = work.files()["laws/done.md"]
    listed = next(line for line in work.files()["CONSTITUTION.md"].splitlines() if "laws/done.md" in line)
    new = text.replace("law.done", "law.extra")
    for change in (
        ("delete", "laws", {"folder": True}), ("move", "laws/done.md", {"to": "docs/done.md"}), ("write", "laws/done.md", {"content": "# Nada\n"}),
        ("write", "laws/extra.md", {"content": new}), edit("laws/done.md", "change: process\n```\n\nO agente", "change: free\n```\n\nO agente"),
        edit("laws/memory.md", "status: active", "status: obsolete"), edit("CONSTITUTION.md", listed + "\n\n", ""),
        edit("CONSTITUTION.md", "defines: laws", "defines: other"),
    ):
        work.refused("approval_required", change)
    assert work.change(("write", "laws/notes.md", {"content": "# Notas\n"})).ok  # not a law: only a file in the folder
    work.refused("approval_required", ("write", "laws/notes.md", {"content": new}))
    assert work.change(edit("CONSTITUTION.md", "Regra de agents.", "Outra regra.")).ok  # flexible: the rest is free


def test_a_new_article_of_a_flexible_constitution_is_not_a_change_of_the_laws(site):
    work = Work(site)
    text = work.files()["CONSTITUTION.md"]
    more = text.replace("### Art. 4º", "### Art. 9º").replace("constitution.art-4\ntitle: Art. 4º", "constitution.art-9\ntitle: Art. 9º")
    assert more != text and work.change(("write", "CONSTITUTION.md", {"content": more})).ok


def test_a_law_and_the_layout_change_together(site):
    work = Work(site)
    law_change = edit("laws/naming.md", "B-AAAA-MM-NNN, como B-2027-01-001", "B-NNN, como B-001")
    layout = edit(".mdb/memory.yaml", "B-{year}-{month}-{n:03d}", "B-{n:03d}")
    for change in (law_change, layout):
        assert "in the same call" in work.refused("invalid_request", change, approved_by="Ana")
    work.refused("approval_required", law_change, layout)
    assert work.change(law_change, layout, approved_by="Ana").ok
    made = work.service.execute(CommandRequest("artifact.create", {"project": "horta", "type": "B", "title": "x"}, author=WHO))
    assert made.data["id"] == "B-001"


def test_the_language_and_its_rule_change_together(site):
    work = Work(site)
    field = edit("laws/memory.md", "language: pt_br", "language: en")
    rule = edit("laws/memory.md", "O idioma oficial desta memória é o português do Brasil.", "The official language of this memory is English.")
    for change in (field, rule):
        assert "official language" in work.refused("invalid_request", change, approved_by="Ana")
    assert work.change(field, rule, approved_by="Ana").ok


def test_an_old_disagreement_does_not_stop_other_changes(site):
    work = Work(site)
    head = {k: v.encode() for k, v in work.files().items()}
    head[".mdb/memory.yaml"] = head[".mdb/memory.yaml"].replace(b"B-{year}-{month}-{n:03d}", b"B-{n:04d}")
    from mdbind.platform.file_changes import apply_changes

    done, approved = apply_changes(head, [{"action": "edit", "path": "laws/done.md", "old_text": "nunca declara", "new_text": "não declara"}], approved_by="Ana")
    assert approved and list(done) == ["laws/done.md"] and len(disagreements(head)) == 1
