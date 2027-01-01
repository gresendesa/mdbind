"""S45-T08: what a constitution or a law has cannot stop the server, hide a rule, or go around the approval."""

import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from mdbind.constitution import LAWS, defined, head_of, is_law, protected_changes, reading_text, text_problem
from mdbind.platform.laws import has_laws
from mdbind.platform.service import MemoryCommandService

from tests.test_platform_adopt_laws import Old
from tests.test_platform_hostile_content import BOMB
from tests.test_platform_laws import Work, edit
from tests.test_platform_projects import ANA, Site, but

ARTICLE = "# L\n\n## A\n\n```yaml\n{more}section: law.x.art-1\nchange: {change}\n```\n\nx\n"
FENCES = {
    "windows": lambda t: t.replace("\n", "\r\n"), "old mac": lambda t: t.replace("\n", "\r"), "space": lambda t: t.replace("```yaml", "``` yaml "),
    "tilde": lambda t: t.replace("```yaml", "~~~yaml").replace("\n```\n", "\n~~~\n"),
    "longer": lambda t: t.replace("```yaml", "````yaml").replace("\n```\n", "\n````\n"),
    "indented": lambda t: t.replace("```yaml", "  ```yaml"),
}


@pytest.fixture()
def site(tmp_path):
    return Site(tmp_path / "data")


@pytest.mark.parametrize("form", FENCES)
def test_the_protection_does_not_depend_on_how_the_file_was_saved(site, form):
    files = Work(site).files()
    assert is_law(FENCES[form](files["laws/done.md"]))
    listed = FENCES[form](files["CONSTITUTION.md"])
    assert defined(listed, {LAWS}) and "the list of the laws" in protected_changes(listed, "")[1]
    immutable = FENCES[form](files["CONSTITUTION.md"].replace("stability: flexible", "stability: immutable"))
    assert head_of(immutable)["stability"] == "immutable" and protected_changes(immutable, "free")[0]


@pytest.mark.parametrize("more, change", [(BOMB, "*i"), ("", "0x" + "f" * 9000), ("", "9" * 9000), ("t: &t [*t]\n", "*t")], ids=["aliases", "hex", "digits", "itself"])
def test_a_value_that_grows_is_refused_at_once(site, more, change):
    work, started = Work(site), time.monotonic()
    work.refused("validation_failed", ("write", "laws/x.md", {"content": ARTICLE.format(more=more, change=change)}), approved_by="Ana")
    assert time.monotonic() - started < 10 and work.change(("write", "notes.md", {"content": "# Fine\n"})).ok


@pytest.mark.parametrize("where", ["language", "stability", "granted_by", "defines"])
def test_a_preview_over_metadata_that_grows(site, where):
    old = Old(site)
    text = old.repo.read_files(old.head())["CONSTITUTION.md"].decode()
    block = f"{BOMB}{where}: *i\n"
    text = f"{text}\n## X\n\n```yaml\n{block}```\n" if where == "defines" else text.replace("section: constitution\n", f"section: constitution\n{block}", 1)
    from mdbind.platform.laws import propose
    from mdbind.template_packages import open_template
    from tests.test_platform_projects import locate_templates_dir

    started = time.monotonic()
    with open_template(locate_templates_dir() / "default") as (_root, package):
        assert propose({"CONSTITUTION.md": text.encode()}, package, template="default", language="pt_br", today="2026-12-31").data["code"]
    assert time.monotonic() - started < 5


@pytest.mark.parametrize("text", ["nunca\u200b apaga", "apaga\U000e0041\U000e0042", "a\u202eb", "a\u200fb", "a\ud800b", "a\ufeffb"])
def test_nobody_approves_what_nobody_sees(site, text):
    assert "nobody can see" in text_problem(text)
    for body in (but(constitution={**but()["constitution"], "laws": {"done": [{"text": text}]}}),
                 but(constitution={**but()["constitution"], "articles": {**but()["constitution"]["articles"], "people": [{"text": text}]}})):
        answer = site.client.post("/v1/project-previews", content=json.dumps(body), headers={**ANA, "content-type": "application/json"})
        assert answer.status_code == 400 and "nobody can see" in answer.json()["error"]["detail"]


def test_a_change_of_a_rule_has_no_hidden_text(site):
    work = Work(site)
    for path, old in (("laws/done.md", "nunca declara pronto"), ("CONSTITUTION.md", "Regra de agents.")):
        assert "nobody can see" in work.refused("invalid_request", edit(path, old, old + "\U000e0041"), approved_by="Ana")
    assert work.change(("write", "notes.md", {"content": "# a\u200bb\n"})).ok  # only the rules
    assert text_problem("família 👩‍👩‍👧, ação, coração ❤️") is None


@pytest.mark.parametrize("end", ["```\ncode\n", "~~~\n", "<!-- note\n"])
def test_the_list_of_the_laws_does_not_enter_a_block_left_open(site, end):
    text = "# Rules\n\n## 1. Work\n\nEverything is tested.\n\n"
    old = Old(site, constitution=text + end)
    result = old.run("laws.preview")
    assert not result.ok and "was not closed" in result.error.detail


def test_a_constitution_saved_on_windows_receives_the_laws(site):
    old = Old(site, constitution="# Rules\r\n\r\n## 1. Work\r\n\r\nEverything is tested.\r\n")
    assert old.adopt().ok
    files = old.repo.read_files(old.head())
    text = files["CONSTITUTION.md"].decode()
    assert has_laws(files) and "\n" not in text.replace("\r\n", "")


def test_the_text_to_read_survives_a_block_that_is_not_metadata():
    text = "## Done\n\n```yaml\ndefines: done\nsection: x\n```\n\nRule.\n\n```yaml\n- a: [\n```\n\n```yaml\n- list\n```\n"
    told = reading_text([text], "en")
    assert "Rule." in told and "- a: [" in told and "- list" in told and "section: x" not in told


def test_two_people_adopt_at_the_same_time(site):
    old = Old(site)
    code, before = old.shown()["code"], old.head()
    old.service = MemoryCommandService(site.store)
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: old.adopt(code), range(8)))
    assert sum(r.ok for r in results) == 1, [r.error for r in results]
    assert old.repo.history(old.head(), limit=1)[0].parents == (before,)


def test_records_commands_do_not_reach_a_law(site):
    work = Work(site)
    from mdbind.platform.commands import CommandRequest
    from tests.test_platform_adopt_laws import WHO

    base = work.repo.resolve_commit("refs/heads/main")
    for command, more in (("artifact.update", {"metadata": {"change": "free"}}), ("artifact.transition", {"status": "obsolete"}),
                          ("artifact.record_execution", {"entry": "x"})):
        for name in ("law.done", "law.done.art-1", "constitution"):
            made = work.service.execute(CommandRequest(command, {"project": "horta", "id": name, "base_commit": base, **more}, author=WHO))
            assert not made.ok
    assert work.repo.resolve_commit("refs/heads/main") == base
