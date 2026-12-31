"""The complementary laws that a template brings, and the changes of the person (B-099, DEC-028)."""

import copy
import re

import pytest
import yaml
from typer.testing import CliRunner

from mdbind import constitution as law
from mdbind.cli import app, locate_templates_dir
from mdbind.template_packages import TemplatePackageError, TemplatePackagePackError, pack_template_package

from tests.test_constitution import CONTRACT, VALUES, both, dump, init, package, template  # noqa: F401 (fixtures)

runner = CliRunner()
LAWS = {
    "laws_version": 1,
    "title": both("Of the laws", "Das leis"),
    "article": both({"text": "Follow them:", "paragraphs": ["The constitution prevails."]},
                    {"text": "Cumpram:", "paragraphs": ["Vale a constituição."]}),
    "laws": [
        {"id": "water", "title": both("Of the water", "Da água"), "about": both("When to water.", "Quando regar."),
         "articles": [both({"text": "Water:", "items": ["early", "late"]}, {"text": "Regue:", "items": ["cedo", "tarde"]}),
                      both({"text": "Never at noon."}, {"text": "Nunca ao meio-dia."})]},
        {"id": "harvest", "title": both("Of the harvest", "Da colheita"), "about": both("When to pick.", "Quando colher."),
         "receives": ["ripe"], "articles": [both({"text": "Pick what is ripe."}, {"text": "Colha o maduro."})]},
    ],
}
CHECKED = law.load_laws(dump(LAWS), law.load_contract(dump(CONTRACT)))


def with_laws(**more):
    return {**copy.deepcopy(VALUES), **more}


def files(values=VALUES, lang="pt_br"):
    return law.render_laws(CHECKED, values, lang=lang, today="2026-12-31")


def write(values=VALUES, lang="pt_br", **options):
    return law.render(CHECKED, values, project_name="Horta", lang=lang, today="2026-12-31", **options)


def test_the_constitution_lists_the_laws_before_the_rules_of_change():
    text = write()
    title = text.index("## Título III - Das leis")
    assert text.index("## Título II ") < title < text.index("## Título IV - Das mudanças")
    for line in ("defines: laws", "I – [@ref: Lei nº 1](laws/water.md#law.water), da água; e",
                 "II – [@ref: Lei nº 2](laws/harvest.md#law.harvest), da colheita.", "Parágrafo único. Vale a constituição."):
        assert f"\n{line}\n" in text[title:], line
    assert "### Art. 4º" in text[title:] and text.rstrip().endswith("Muda com o acordo de Rui e de Lia.")
    assert "[@ref: Law 1](laws/water.md#law.water), of the water; and" in write(lang="en")
    assert "Lei nº 1, da água; e" in law.reading_text([text], "pt_br")


def test_without_changes_the_laws_enter_as_they_are():
    made = files()
    assert list(made) == ["land/laws/water.md", "land/laws/harvest.md"]
    water = made["land/laws/water.md"]
    assert water.startswith("# Lei nº 1 - Da água\n") and "I – cedo; e\n\nII – tarde." in water
    assert re.findall("section: (.*)", water) == ["law.water", "law.water.art-1", "law.water.art-2"]
    assert water.count("change: process") == 2 and "owner: Rui" in water
    assert law.missing(CHECKED, VALUES) == []  # a law is never something that is missing


def test_only_the_changed_law_is_different():
    before, after = files(), files(with_laws(laws={"water": [{"text": "Regue quando chover pouco."}], "harvest": None}))
    assert before["land/laws/harvest.md"] == after["land/laws/harvest.md"]
    assert after["land/laws/water.md"].endswith("\nRegue quando chover pouco.\n") and "cedo" not in after["land/laws/water.md"]
    assert write(with_laws(laws={"water": [{"text": "x"}]})) == write()


def test_an_answer_in_the_old_format_goes_to_its_law():
    values = with_laws()
    values["articles"]["ripe"] = [{"text": "Maduro é vermelho.", "change": "process"}]
    assert files(values)["land/laws/harvest.md"].index("Colha o maduro.") < files(values)["land/laws/harvest.md"].index("## Art. 2º\n")
    assert files(values)["land/laws/harvest.md"].endswith("\nMaduro é vermelho.\n") and "vermelho" not in write(values)
    values["laws"] = {"harvest": [{"text": "Colha cedo."}]}
    assert "Colha cedo." in files(values)["land/laws/harvest.md"] and "vermelho" in files(values)["land/laws/harvest.md"]
    for change in ("never", "free"):  # nothing is lost in silence
        values["articles"]["ripe"][0]["change"] = change
        assert any("belongs to the constitution" in p for p in law.check_values(CHECKED, values))


def test_the_laws_of_an_immutable_constitution_still_change():
    values = with_laws(immutable_confirmed=True, choices={**VALUES["choices"], "stability": "immutable"})
    assert "change: process" not in write(values) and "change: never" not in "".join(files(values).values())


@pytest.mark.parametrize("given, reason", [
    ("x", "must be a mapping"), ({"other": [{"text": "x"}]}, "unknown law: other"), ({"water": []}, "list of all its articles"),
    ({"water": {"text": "x"}}, "list of all its articles"), ({"water": ["x"]}, "must have a text"),
    ({"water": [{"text": "# x"}]}, "Markdown mark"), ({"water": [{"text": "{{ x }}"}]}, "must not contain"),
    ({"water": [{"text": "x", "items": ["[@include: x](y)"]}]}, "must not contain"),
    ({"water": [{"text": "x", "change": "never"}]}, "belongs to the constitution"), ({"water": [{"text": "x"}] * 151}, "more than 150"),
])
def test_a_change_that_is_not_valid_says_why(given, reason):
    values = with_laws(laws=given)
    assert any(reason in p for p in law.check_values(CHECKED, values)), law.check_values(CHECKED, values)
    for make in (write, files):
        with pytest.raises(law.ConstitutionError):
            make(values)


def test_a_template_without_laws_refuses_them():
    plain = law.load_contract(dump(CONTRACT))
    assert law.check_values(plain, with_laws(laws={"water": [{"text": "x"}]})) == ["unknown fields: laws"]
    assert law.render_laws(plain, VALUES, lang="en", today="2026-12-31") == {}


def one(**change):
    return {"laws": [{**LAWS["laws"][0], **change}]}


@pytest.mark.parametrize("change, reason", [
    ({"laws_version": 2}, "laws_version"), ({"extra": 1}, "unknown fields"), ({"title": "x"}, "languages"), ({"laws": []}, "1 to 20"),
    ({"article": both({"text": "a", "items": ["b"]}, {"text": "a", "items": ["b"]})}, "must not have items"), ({"article": None}, "languages"),
    ({"laws": ["x"]}, "needs an id"), (one(id="../x"), "small letters"), ({"laws": [LAWS["laws"][0]] * 2}, "repeated"),
    (one(about=both("a\nb", "x")), "one line"), (one(extra=1), "unknown fields"), (one(articles=[]), "1 to 150"),
    (one(articles=[{"en": {"text": "x"}}]), "languages"), (one(articles=[both({"text": "x"}, {"text": "- x"})]), "Markdown mark"),
    (one(articles=[both({"text": "x", "items": ["a"]}, {"text": "x", "items": ["a", "b"]})]), "same number"),
    (one(articles=[both({"text": "x", "change": "free"}, {"text": "x"})]), "cannot have change"),
    (one(language="pt_br"), "true or false"), ({"laws": [{**w, "language": True} for w in LAWS["laws"]]}, "another law already"),
    (one(receives=["powers"]), "belongs to the constitution"), (one(receives="powers"), "list of ids"),
])
def test_laws_that_are_not_valid_say_why(change, reason):
    with pytest.raises(law.ConstitutionError, match=reason):
        law.load_laws(dump({**LAWS, **change}), law.load_contract(dump(CONTRACT)))


@pytest.mark.parametrize("raw", [b"\xff", b"[", b"- a", b"!!python/object/apply:os.system ['x']", b"[" * 5000, b"a: " + b"x" * 100_001])
def test_a_hostile_file_of_laws_gives_a_typed_error(raw):
    with pytest.raises(law.ConstitutionError):
        law.load_laws(raw, law.load_contract(dump(CONTRACT)))


# -- pack and init ---------------------------------------------------------------------------------


def manifest(template, **change):
    data = yaml.safe_load((template / "manifest.yaml").read_text())
    data.update(change)
    (template / "manifest.yaml").write_bytes(dump({k: v for k, v in data.items() if v is not None}))


@pytest.fixture()
def lawful(template, tmp_path):
    (template / "laws.yaml").write_bytes(dump(LAWS))
    manifest(template, laws="laws.yaml")
    pack_template_package(template, tmp_path / "lawful.zip")
    return tmp_path / "lawful.zip"


@pytest.mark.parametrize("change, content, reason", [
    ({}, {**LAWS, "laws": []}, "1 to 20"), ({"laws": "other.yaml"}, LAWS, "does not exist"), ({"laws": "../laws.yaml"}, LAWS, "relative"),
    ({"laws": 7}, LAWS, "name of a file"), ({"constitution": None}, LAWS, "needs the field"),
    ({"files": [{"template": "land/mdb.md", "target": "land/laws/water.md"}]}, LAWS, "cannot also be in"),
])
def test_pack_refuses_bad_laws(template, tmp_path, change, content, reason):
    (template / "laws.yaml").write_bytes(dump(content))
    manifest(template, **{"laws": "laws.yaml", **change})
    with pytest.raises((TemplatePackagePackError, TemplatePackageError), match=reason):
        pack_template_package(template, tmp_path / "x.zip")
    assert not (tmp_path / "x.zip").exists()


def test_init_writes_the_laws_and_the_memory_is_valid(lawful, tmp_path):
    (tmp_path / "v.yaml").write_bytes(dump(with_laws(laws={"water": [{"text": "Regue pouco."}]})))
    made = init(lawful, tmp_path / "new", "--constitution", str(tmp_path / "v.yaml"), "--lang", "pt_br")
    assert made.exit_code == 0 and "WARNING" not in made.output, made.output
    assert "Regue pouco." in (tmp_path / "new/land/laws/water.md").read_text()
    checked = runner.invoke(app, ["validate", "--root", str(tmp_path / "new")])
    assert checked.exit_code == 0 and "no issues found" in checked.output, checked.output
    draft = init(lawful, tmp_path / "draft")  # without any answer
    assert draft.exit_code == 0 and "Pick what is ripe." in (tmp_path / "draft/land/laws/harvest.md").read_text()
    (tmp_path / "v.yaml").write_bytes(dump(with_laws(laws={"other": []})))
    assert init(lawful, tmp_path / "bad", "--constitution", str(tmp_path / "v.yaml")).exit_code == 1
    assert not (tmp_path / "bad/land").exists()


def ask(lawful, tmp_path, monkeypatch, lines):
    from typer.testing import _NamedTextIOWrapper

    monkeypatch.setattr(_NamedTextIOWrapper, "isatty", lambda self: True, raising=False)
    constitution = ["1", "A.", "", "B.", "", "", "1", "1", "1", "Rui muda.", ""]
    made = init(lawful, tmp_path / "new", "--lang", "pt_br", "--var", "project_name=Horta", "--var", "owner=Rui",
                "--hook-placement", "none", input="\n".join([*constitution, *lines]) + "\n")
    assert made.exit_code == 0, made.output
    return made.output, {p.stem: p.read_text() for p in (tmp_path / "new/land/laws").glob("*.md")}


def test_a_terminal_shows_the_laws_and_keeps_them(lawful, tmp_path, monkeypatch):
    out, made = ask(lawful, tmp_path, monkeypatch, [""])
    assert "já vem com 2 leis" in out and "[1] Da água: Quando regar." in out and "WARNING" not in out
    assert {name: text.split("```", 2)[2] for name, text in made.items()} == {
        path.split("/")[-1][:-3]: text.split("```", 2)[2] for path, text in files().items()}


def test_a_terminal_changes_adds_and_removes_articles(lawful, tmp_path, monkeypatch):
    out, made = ask(lawful, tmp_path, monkeypatch, ["9", "1", "1", "# não", "1", "Regue cedo.", "3", "Conte a água.", "2", "-", "1", "", "",
                                                    "2", "1", "-", "", ""])
    assert "[1] Da água: Quando regar. (mudada)" in out and "[2] Da colheita: Quando colher.\n" in out
    assert "I – cedo; e" in out and "uma lei precisa de pelo menos um artigo" in out
    assert [line for line in made["water"].split("```")[-1].splitlines() if line] == ["Conte a água."]
    assert "Regue cedo." in made["water"] and "meio-dia" not in made["water"] and "Colha o maduro." in made["harvest"]


# -- the official language -------------------------------------------------------------------------


@pytest.mark.parametrize("lang", law.LANGUAGES)
def test_the_language_is_in_one_place_for_programs(lang):
    marked = law.load_laws(dump({**LAWS, "laws": [LAWS["laws"][0], {**LAWS["laws"][1], "language": True}]}), law.load_contract(dump(CONTRACT)))
    made = law.render_laws(marked, VALUES, lang=lang, today="2026-12-31")
    line = f"\nlanguage: {lang}\n"
    assert line in made["land/laws/harvest.md"] and "language:" not in made["land/laws/water.md"]
    assert "language:" not in law.render(marked, VALUES, project_name="Horta", lang=lang, today="2026-12-31")
    assert line in write(lang=lang) and "language:" not in "".join(files(lang=lang).values())  # no law has the rule: the constitution


@pytest.mark.parametrize("given, found", [
    (["--lang", "pt_br"], "pt_br"), (["--lang", "PT-BR"], "pt_br"), (["--var", "language=pt_br"], "pt_br"),
    (["--var", "language=en", "--lang", "pt_br"], "pt_br"), ([], "en"),
])
def test_init_records_the_language(given, found, tmp_path):
    pack_template_package(locate_templates_dir() / "default", tmp_path / "t.zip")
    made = init(tmp_path / "t.zip", tmp_path / "new", "--var", "project_name=Horta", "--var", "owner=Ana", *given)
    assert made.exit_code == 0 and ("Use --lang to choose another one" in made.output) is (given == []), made.output
    read = runner.invoke(app, ["metadata", "get", str(tmp_path / "new/scrum/laws/memory.md") + "#law.memory", "language"])
    assert read.exit_code == 0 and found in read.output, read.output
    assert yaml.safe_load((tmp_path / "new/.mdb/config.yaml").read_text())["project"]["language"] == found


def test_init_refuses_a_language_that_it_does_not_have(lawful, tmp_path):
    for given in (["--lang", "fr"], ["--var", "language=fr"]):
        made = init(lawful, tmp_path / "new", *given)
        assert made.exit_code == 1 and "Invalid language" in made.output and not (tmp_path / "new/land").exists()


# -- the laws of MdBind ----------------------------------------------------------------------------


TEMPLATES = {
    "default": ["memory", "sessions", "naming", "planning", "done", "closing"],
    "kanban": ["memory", "sessions", "naming", "flow", "done"],
    "minimal": ["memory", "sessions", "done"],
    "engineering": ["memory", "sessions", "naming", "decisions", "done"],
    "product": ["memory", "sessions", "naming", "cycles", "done"],
}


def contract_of(name):
    root = locate_templates_dir() / name
    return law.load_laws((root / "laws.yaml").read_bytes(), law.load_contract((root / "constitution.yaml").read_bytes()))


def words(one, lang):
    return " ".join([one.title[lang], one.about[lang], *(line for a in one.articles[lang] for line in law.article_lines(a, lang))])


@pytest.mark.parametrize("lang", law.LANGUAGES)
def test_the_scrum_laws_are_the_ones_the_po_approved(lang):
    contract = contract_of("default")
    assert sum(len(w.articles[lang]) for w in contract.laws) == 27
    assert (contract.law_of("done").id, contract.law_of("rhythm").id) == ("done", "planning")


@pytest.mark.parametrize("lang", law.LANGUAGES)
@pytest.mark.parametrize("name", TEMPLATES)
def test_every_template_has_its_laws(name, lang):
    contract = contract_of(name)
    assert [w.id for w in contract.laws] == TEMPLATES[name]
    asked = ["project", "people", "agents", *(["rhythm"] if name == "minimal" else []), "limits", "other", "changes"]
    assert [p.id for p in contract.placeholders] == asked
    for old in ("done", "rhythm"):  # an answer in the format of 1.6.0 always has a place
        assert old in asked or contract.law_of(old)
    scrum = {w.id: w for w in contract_of("default").laws}
    assert contract.laws[1] == scrum["sessions"]  # the same words in every template
    assert [w.id for w in contract.laws if w.language] == ["memory"]
    rule = contract.laws[0].articles[lang][0]["text"]
    assert rule == {"en": "The official language of this memory is English.", "pt_br": "O idioma oficial desta memória é o português do Brasil."}[lang]
    for one in contract.laws:
        text = words(one, lang)
        assert not re.search(r"\bLei nº|\bLaw \d|\bArt\. \d|\bArticle \d", text), one.id  # each law is understood alone
        if name != "default":  # the names of Scrum stay in Scrum
            assert not re.search(r"\bPO\b|\bsprints?\b|\bbacklog\b", text), one.id


@pytest.mark.parametrize("name", ["default", "kanban"])
def test_the_ids_of_the_laws_are_the_ones_the_server_gives(name):
    layout = yaml.safe_load((locate_templates_dir() / name / "dashboard/layout.yaml").read_text())["artifact_types"]
    naming = next(w for w in contract_of(name).laws if w.id == "naming")
    for prefix, kind in layout.items():
        assert kind["id_format"] == prefix + "-{year}-{month}-{n:03d}"
        assert f"{prefix}-YYYY-MM-NNN, such as {prefix}-2027-01-001" in words(naming, "en"), prefix
        assert f"{prefix}-AAAA-MM-NNN, como {prefix}-2027-01-001" in words(naming, "pt_br"), prefix


@pytest.mark.parametrize("lang", law.LANGUAGES)
@pytest.mark.parametrize("name", TEMPLATES)
def test_the_instructions_point_only_to_what_exists(name, lang, tmp_path):
    pack_template_package(locate_templates_dir() / name, tmp_path / "t.zip")
    made = init(tmp_path / "t.zip", tmp_path / "new", "--lang", lang, "--var", "project_name=Horta", "--var", "owner=Ana")
    assert made.exit_code == 0, made.output
    root = next(p.parent for p in (tmp_path / "new").rglob("CONSTITUTION.md"))
    for page in ("instructions/LLM.md", "manual.md"):
        text = (root / page).read_text()
        assert "`laws/`" in text
        for path in re.findall(r"`([\w/]+(?:/|\.md))`", text):  # the folders of the records are born with the first one
            assert (root / path).exists() or path in ("backlog/", "sprints/", "cards/", "decisions/", "lessons/", "experience/"), path
    assert not re.search("as the constitution says\\.|como a constituição define\\.", (root / "instructions/LLM.md").read_text())
    named = re.findall(r"mdb get (laws/(\w+)\.md#law\.(\w+))", (root / "mdb.md").read_text())
    assert named and all((root / f"laws/{a}.md").exists() and a == b for _, a, b in named)
