"""The constitution that comes from the contract of a template and the values of a person (B-084)."""

import copy
import json
import re
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from mdbind import constitution as law
from mdbind.cli import app, locate_templates_dir
from mdbind.template_packages import TemplatePackageError, TemplatePackagePackError, init_from_template_package, pack_template_package

runner = CliRunner()


def both(en, pt):
    return {"en": en, "pt_br": pt}


CONTRACT = {
    "constitution_version": 1,
    "target": "land/CONSTITUTION.md",
    "manual": "mdb.md#manual",
    "placeholders": [
        {"id": "purpose_of_project", "required": True, "title": both("Of the project", "Do projeto"),
         "description": both("What it solves, and for whom.", "O que ele resolve, e para quem.")},
        {"id": "powers", "required": True, "title": both("Of the powers", "Dos poderes"),
         "description": both("What agents and people may do.", "O que agentes e pessoas podem fazer.")},
        {"id": "rhythm", "required": False, "title": both("Of the rhythm", "Do ritmo"),
         "description": both("Days and deadlines.", "Dias e prazos.")},
    ],
}
VALUES = {
    "constituent": "Rui",
    "choices": {"origin": "dogmatic", "purpose": "guarantee", "extension": "synthetic", "stability": "flexible"},
    "articles": {
        "purpose_of_project": [{"text": "O aplicativo mostra quem rega a horta."}],
        "powers": [{"text": "As decisões cabem:", "items": ["a Rui, sobre o que fazer;", "a Lia, sobre a aparência"],
                    "paragraphs": ["Nenhum altera a parte do outro."]},
                   {"text": "Os agentes alteram o código.", "paragraphs": ["Publicar depende de Rui.", "Apagar também."]}],
        "changes": [{"text": "Muda com o acordo de Rui e de Lia."}],
    },
}


def dump(data):
    return yaml.safe_dump(data, allow_unicode=True).encode()


CHECKED = law.load_contract(dump(CONTRACT))


def write(values=VALUES, lang="pt_br", **options):
    return law.render(CHECKED, values, project_name="Horta", lang=lang, today="2026-12-30", **options)


def changed(**changes):
    values = copy.deepcopy(VALUES)
    for path, value in changes.items():
        where, *rest = path.split("__")
        if rest:
            values[where][rest[0]] = value
        else:
            values[where] = value
    return values


def test_the_text_has_only_what_the_person_gave():
    text = write()
    lines = [line for line in text.splitlines() if line and not line.startswith(("```", "section:", "title:", "change:", "defines:"))]
    body = lines[lines.index("*Rui, constituinte deste projeto, outorga esta constituição.*"):]
    assert body == [
        "*Rui, constituinte deste projeto, outorga esta constituição.*",
        "Como esta memória funciona: [@ref: mdb.md](mdb.md#manual).",
        "## Título I - Do projeto", "### Art. 1º", "O aplicativo mostra quem rega a horta.",
        "## Título II - Dos poderes", "### Art. 2º", "As decisões cabem:",
        "I – a Rui, sobre o que fazer; e", "II – a Lia, sobre a aparência.", "Parágrafo único. Nenhum altera a parte do outro.",
        "### Art. 3º", "Os agentes alteram o código.", "§ 1º Publicar depende de Rui.", "§ 2º Apagar também.",
        "## Título III - Das mudanças", "### Art. 4º", "Muda com o acordo de Rui e de Lia.",
    ]  # the optional rhythm has no answer, so its title does not appear
    head = yaml.safe_load(text.split("```yaml\n")[1].split("```")[0])
    assert head["status"] == "active" and head["granted_by"] == "Rui" and head["stability"] == "flexible"
    assert "draft" not in text and "A definir" not in text


def test_english_and_numbers_after_the_ninth():
    values = changed(articles__rhythm=[{"text": f"Rule {n}."} for n in range(8)])
    assert "### Article 1\n" in write(values, "en") and "Sole paragraph. " in write(values, "en")
    assert "### Art. 9º\n" in write(values) and "### Art. 10\n" in write(values)


def test_what_is_missing_is_counted_and_refused():
    assert law.total(CHECKED) == 6  # two required placeholders and four choices
    assert law.missing(CHECKED, VALUES) == []
    values = changed(choices__origin=None, articles__powers=[], articles__changes=None)
    assert law.missing(CHECKED, values) == ["powers", "origin", "stability"]
    with pytest.raises(law.ConstitutionError, match="still to be defined: powers, origin, stability"):
        write(values)
    draft = write(values, draft=True)
    assert "status: draft" in draft and "*A definir: O que agentes e pessoas podem fazer.*" in draft
    assert "De onde vêm as regras?" in draft


@pytest.mark.parametrize("text", [
    "# Title", "- item", "1. item", "> quote", "| a |", "---", "<div>", "[x]: http://a", "a\nb", "a\u2028b", "a\u202eb", "",
    "   ", 7, None, "x" * 2001, "see [@include: x](y.md#z)", "{{ owner }}", "{% if %}", "a ``` b", "a <!-- b", "~~~",
])
def test_a_value_that_is_not_plain_text_is_refused(text):
    for article in ({"text": text}, {"text": "ok", "items": [text]}, {"text": "ok", "paragraphs": [text]}):
        with pytest.raises(law.ConstitutionError):
            write(changed(articles__powers=[article]))
    with pytest.raises(law.ConstitutionError):
        write(changed(constituent=text))


@pytest.mark.parametrize("values, reason", [
    (changed(choices__origin="other"), "origin must be one of"),
    (changed(choices__color="red"), "unknown choice"),
    (changed(choices__origin="historical"), "based_on"),
    (changed(based_on="X"), "only for the origin"),
    (changed(articles__other=[{"text": "x"}]), "unknown placeholder"),
    (changed(articles__powers="x"), "list of articles"),
    (changed(articles__powers=[{"text": "x", "size": 1}]), "unknown fields"),
    (changed(articles__powers=[{"text": "x", "change": "maybe"}]), "change must be"),
    (changed(articles__powers=[{"text": "x", "items": []}]), "1 to 40"),
    (changed(articles__powers=[{"text": "x"}] * 151), "more than 150"),
    (changed(choices__stability="semi_rigid"), "change 'free'"),
    (changed(choices__stability="super_rigid"), "change 'never'"),
    (changed(choices__stability="immutable"), "immutable_confirmed"),
    (changed(articles__powers=[{"text": "x", "change": "never"}]), "cannot have change"),
    ({**VALUES, "note": 1}, "unknown fields"),
    ([], "mapping"),
])
def test_values_that_are_not_valid_say_why(values, reason):
    assert any(reason in p for p in law.check_values(CHECKED, values)), law.check_values(CHECKED, values)


def test_each_article_says_how_it_changes():
    fixed = [{"text": "O telefone nunca aparece.", "change": "never"}]
    ways = lambda values: [line.split(": ")[1] for line in write(values).splitlines() if line.startswith("change:")]  # noqa: E731
    assert ways(VALUES) == ["free"] * 4
    assert ways(changed(choices__stability="rigid")) == ["process"] * 4
    assert ways(changed(choices__stability="super_rigid", articles__powers=fixed)) == ["process", "never", "process"]
    assert ways(changed(choices__stability="semi_rigid", articles__powers=[{"text": "x", "change": "free"}])) == ["process", "free", "process"]
    assert ways(changed(choices__stability="immutable", immutable_confirmed=True)) == ["never"] * 4


@pytest.mark.parametrize("change, reason", [
    ({"constitution_version": 2}, "constitution_version"), ({"target": "../CONSTITUTION.md"}, "target"), ({"target": "a.md"}, "target"),
    ({"manual": "https://x"}, "manual"), ({"placeholders": []}, "1 to 40"), ({"extra": 1}, "unknown fields"),
    ({"placeholders": [CONTRACT["placeholders"][0]] * 2}, "repeated"),
    ({"placeholders": [{**CONTRACT["placeholders"][0], "id": "changes"}]}, "belongs to MdBind"),
    ({"placeholders": [{**CONTRACT["placeholders"][0], "id": "A b"}]}, "small letters"),
    ({"placeholders": [{**CONTRACT["placeholders"][0], "required": "yes"}]}, "true or false"),
    ({"placeholders": [{**CONTRACT["placeholders"][0], "title": {"en": "x"}}]}, "languages"),
    ({"placeholders": [{**CONTRACT["placeholders"][0], "title": both("a\nb", "x")}]}, "one line"),
])
def test_a_contract_that_is_not_valid_says_why(change, reason):
    with pytest.raises(law.ConstitutionError, match=reason):
        law.load_contract(dump({**CONTRACT, **change}))


@pytest.mark.parametrize("raw", [b"\xff", b"[", b"- a", b"!!python/object/apply:os.system ['x']", b"[" * 5000, b"a: " + b"x" * 100_001])
def test_a_hostile_contract_gives_a_typed_error(raw):
    with pytest.raises(law.ConstitutionError):
        law.load_contract(raw)


def test_the_description_for_an_agent_has_every_choice():
    told = law.describe(CHECKED, "pt_br")
    assert [c["id"] for c in told["choices"]] == ["origin", "purpose", "extension", "stability"]
    assert len(told["choices"][3]["options"]) == 5 and told["choices"][3]["options"][4]["name"] == "imutável"
    assert [p["id"] for p in told["placeholders"]] == ["purpose_of_project", "powers", "rhythm", "changes"]


# -- pack and init ---------------------------------------------------------------------------------


@pytest.fixture()
def template(tmp_path):
    root = tmp_path / "garden"
    (root / "land").mkdir(parents=True)
    (root / "land/mdb.md").write_text("# Manual\n\n```yaml\nsection: manual\n```\n\nWater {{ project_name }}.\n")
    (root / "constitution.yaml").write_bytes(dump(CONTRACT))
    (root / "manifest.yaml").write_bytes(dump({
        "name": "garden", "version": "1", "description": "d", "author": "a", "template_engine": "jinja2", "mdb_version": "1",
        "memory_root": "land", "constitution": "constitution.yaml", "instructions": ["land/mdb.md"],
        "variables": [{"name": "project_name", "default": "Horta"}, {"name": "owner", "default": "Owner"}],
        "files": [{"template": "land/mdb.md", "target": "land/mdb.md"}],
    }))
    return root


@pytest.fixture()
def package(template, tmp_path):
    pack_template_package(template, tmp_path / "garden.zip")
    return tmp_path / "garden.zip"


def test_pack_refuses_a_bad_contract(template, tmp_path):
    (template / "constitution.yaml").write_bytes(dump({**CONTRACT, "target": "x"}))
    with pytest.raises((TemplatePackagePackError, TemplatePackageError), match="target must be"):
        pack_template_package(template, tmp_path / "x.zip")
    (template / "constitution.yaml").write_bytes(dump({**CONTRACT, "target": "land/CONSTITUTION.md"}))
    manifest = yaml.safe_load((template / "manifest.yaml").read_text())
    manifest["files"].append({"template": "land/mdb.md", "target": "land/CONSTITUTION.md"})
    (template / "manifest.yaml").write_bytes(dump(manifest))
    with pytest.raises((TemplatePackagePackError, TemplatePackageError), match="cannot also be in"):
        pack_template_package(template, tmp_path / "x.zip")
    assert not (tmp_path / "x.zip").exists()


def init(package, where, *more, **options):
    return runner.invoke(app, ["init", "-t", str(package), "-r", str(where), *more], **options)


def test_init_with_values_makes_a_valid_memory(package, tmp_path):
    (tmp_path / "law.json").write_text(json.dumps(VALUES))
    made = init(package, tmp_path / "new", "--constitution", str(tmp_path / "law.json"), "--lang", "pt_br")
    assert made.exit_code == 0 and "WARNING" not in made.output, made.output
    assert "### Art. 4º" in (tmp_path / "new/land/CONSTITUTION.md").read_text()
    checked = runner.invoke(app, ["validate", "--root", str(tmp_path / "new")])
    assert checked.exit_code == 0 and "no issues found" in checked.output, checked.output


def test_init_without_values_marks_what_is_missing(package, tmp_path):
    made = init(package, tmp_path / "new", "--var", "owner=Ana")
    assert made.exit_code == 0, made.output
    assert "Still to be defined: purpose_of_project, powers, origin, purpose, extension, stability." in made.output
    text = (tmp_path / "new/land/CONSTITUTION.md").read_text()
    assert "status: draft" in text and "*Ana, constituent of this project" in text and "To be defined: What it solves" in text


def test_refused_values_write_nothing(package, tmp_path):
    (tmp_path / "law.yaml").write_bytes(dump(changed(choices__origin="other")))
    made = init(package, tmp_path / "new", "--constitution", str(tmp_path / "law.yaml"))
    assert made.exit_code == 1 and "origin must be one of" in made.output
    assert not (tmp_path / "new").exists() or not list((tmp_path / "new").iterdir())


def ask(package, tmp_path, monkeypatch, lines):
    from typer.testing import _NamedTextIOWrapper

    monkeypatch.setattr(_NamedTextIOWrapper, "isatty", lambda self: True, raising=False)
    made = init(package, tmp_path / "new", "--lang", "pt_br", "--var", "project_name=Horta", "--var", "owner=Rui",
                "--hook-placement", "none", input="\n".join(lines) + "\n")
    assert made.exit_code == 0, made.output
    return made.output, (tmp_path / "new/land/CONSTITUTION.md").read_text()


def test_a_terminal_asks_for_each_definition(package, tmp_path, monkeypatch):
    out, text = ask(package, tmp_path, monkeypatch, [
        "9", "2", "Fiscal", "Calcula a folha.", "", "# não", "Agentes propõem.", "Davi decide.", "", "", "2", "1", "4",
        "Só Marta muda.", "", "2,3"])
    assert "(faltam 6 de 6 definições)" in out and "(faltam 1 de 6 definições)" in out and "WARNING" not in out
    assert "based_on: Fiscal" in text and "stability: super_rigid" in text
    assert [line for line in text.splitlines() if line.startswith("change:")] == ["change: process", "change: never", "change: never", "change: process"]


def test_immutable_needs_the_word_and_empty_answers_wait(package, tmp_path, monkeypatch):
    out, text = ask(package, tmp_path, monkeypatch, ["1", "A.", "", "B.", "", "", "1", "1", "5", "Nunca.", "", "sim"])
    assert "Still to be defined: stability." in out and "stability: immutable" not in text and "Art. 3º" in text


def test_a_choice_that_does_not_fit_keeps_the_answers(package, tmp_path, monkeypatch):
    out, text = ask(package, tmp_path, monkeypatch, ["1", "A.", "", "B.", "", "", "1", "1", "4", "Ana muda.", "", ""])
    assert "Still to be defined: stability." in out and "Ana muda." in text


def test_a_template_without_contract_works_as_before(template, tmp_path):
    manifest = yaml.safe_load((template / "manifest.yaml").read_text())
    del manifest["constitution"]
    (template / "manifest.yaml").write_bytes(dump(manifest))
    (template / "constitution.yaml").unlink()
    pack_template_package(template, tmp_path / "old.zip")
    assert init_from_template_package(tmp_path / "old.zip", tmp_path / "new", {"project_name": "x"}).undefined == []
    with pytest.raises(TemplatePackageError, match="no contract"):
        init_from_template_package(tmp_path / "old.zip", tmp_path / "other", {"project_name": "x"}, constitution=VALUES)
    assert not (tmp_path / "other").exists()


# -- the templates of MdBind -----------------------------------------------------------------------

WITH_LAWS = ("default",)
TEMPLATES = {"default": "scrum", "kanban": "kanban", "minimal": "minimal", "product": "product", "engineering": "engineering"}
GIVEN = {
    "constituent": "Ana",
    "choices": VALUES["choices"],
    "articles": {name: [{"text": f"Rule of {name}."}] for name in ("project", "people", "agents", "done", "changes")},
}


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """Each template in each language, with only the required answers: ``{(template, lang): folder}``."""

    root = tmp_path_factory.mktemp("templates")
    found = {}
    for name in TEMPLATES:
        pack_template_package(locate_templates_dir() / name, root / f"{name}.zip")
        for lang in law.LANGUAGES:
            where = found[name, lang] = root / f"{name}-{lang}"
            result = init_from_template_package(
                root / f"{name}.zip", where, {"project_name": "Horta", "owner": "Ana"}, hook_placement="none", lang=lang, constitution=GIVEN)
            assert result.undefined == []
    return found


@pytest.mark.parametrize("lang", law.LANGUAGES)
@pytest.mark.parametrize("name", TEMPLATES)
def test_a_template_adds_no_rule_and_no_example(made, name, lang):
    where = made[name, lang]
    checked = runner.invoke(app, ["validate", "--root", str(where)])
    assert checked.exit_code == 0 and "no issues found" in checked.output, checked.output
    text = (where / TEMPLATES[name] / "CONSTITUTION.md").read_text()
    said = re.sub(r"```yaml\n.*?```", "", text, flags=re.S)
    rules = [line for line in said.splitlines() if line.strip() and not line.startswith("#")][2:]  # after the grant and the manual
    if name in WITH_LAWS:  # the answer about finished work is in its law, and the constitution lists the laws
        listed = [line for line in rules if "](laws/" in line]
        assert len(listed) == len(list((where / TEMPLATES[name] / "laws").glob("*.md"))) == 6
        assert [r for r in rules if r.startswith("Rule of")] == [f"Rule of {p}." for p in ("project", "people", "agents", "changes")]
        assert (where / TEMPLATES[name] / "laws/done.md").read_text().endswith("\nRule of done.\n")
    else:
        assert rules == [f"Rule of {p}." for p in ("project", "people", "agents", "done", "changes")]
    everything = "\n".join(p.read_text() for p in Path(where / TEMPLATES[name]).rglob("*.md"))
    for example in ("Pitch-001", "Milestone 1", "prototype", "protótipo", "Guilherme", "container", "contêiner", "{{", "{%"):
        assert example not in everything, example


def test_both_languages_have_the_same_files(made):
    for name in TEMPLATES:
        names = [sorted(p.relative_to(made[name, lang]).as_posix() for p in made[name, lang].rglob("*") if p.is_file()) for lang in law.LANGUAGES]
        assert names[0] == names[1]


def test_the_variables_of_before_still_work(tmp_path):
    pack_template_package(locate_templates_dir() / "default", tmp_path / "t.zip")
    made = init(tmp_path / "t.zip", tmp_path / "new", "--var", "project_name=X", "--var", "owner=Ana", "--var", "purpose=Water the garden.")
    assert made.exit_code == 0 and "people, agents, origin" in made.output, made.output
    assert "\nWater the garden.\n" in (tmp_path / "new/scrum/CONSTITUTION.md").read_text()
    nobody = init(tmp_path / "t.zip", tmp_path / "other")
    assert "Still to be defined: constituent, project" in nobody.output
    assert "granted_by" not in (tmp_path / "other/scrum/CONSTITUTION.md").read_text()
