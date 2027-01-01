"""The laws of a template, for a project that exists (B-099, DEC-028, item 9).

A project made before the laws, or imported, receives them in two steps. The preview builds the files and returns the
text for the person, with a code, and writes nothing. The adoption builds them again and writes only what was shown,
with the name of who approved it. The code is a digest of what would be written, so it is useless when the constitution,
the answers, or the day changed.

Nothing that exists is removed or rewritten: the constitution gains one title at its end, with new numbers, so that the
citations of its articles stay right. An immutable constitution does not change, and then the laws enter without the list.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

from mdbind import constitution as law
from mdbind.law_agreement import LAWS_FOLDER, in_words
from mdbind.template_packages import TemplatePackage, open_template

from .dashboard_adapter import ADAPTER_PATH, CONSTITUTION_PATH
from .file_changes import apply_changes
from .schema import InvalidRequest
from .store import LAYOUT_PATH

BUILT_IN = Path(__file__).resolve().parents[1] / "templates"
CONVERSATION = """\
This project exists, and its person decides whether it receives laws. Talk in their language and in plain words.
1. Read the constitution, the manual, and some recent records, to know how the project works today.
2. Say what the laws are: the rules of the method, which the template brings written. The constitution prevails over
   them, and no rule of today is removed. Ask for the official language, and suggest that of the records that exist.
3. Compare each law with the practice and with the constitution. 'already' has what the constitution says about the subject
   of a law; a constitution written by hand must be read. 'id_formats' has the IDs that the memory uses: a law
   must say the same formats, with an example, and must not promise a type of record, a file, or a status that the
   project does not have. For each difference, suggest the article that describes the practice, and let the person choose.
4. Show one line for each law (title and about), and ask whether to keep it, change it, leave it out, or read it in full.
   Send in 'laws' only those that change, each with all its articles, and in 'without' those that the person does not want.
5. Preview again until 'problems' is empty. Then show 'text' complete and unchanged, say which laws enter as the template
   brings them, and offer to show them. If 'listed' is false, say that the constitution cannot list the laws, and why.
6. Adopt only after an explicit yes to that text, with the 'code' and the name of the person in 'approved_by'. Never answer
   for the person. If they refuse, stop, and do not insist: the project works as before."""


@dataclass(frozen=True)
class Proposal:
    files: dict[str, bytes]  # what the adoption writes
    data: dict[str, Any]  # for the agent and the person; ``code`` only without problems


def origin_name(files: Mapping[str, bytes]) -> str | None:
    """The name of the package that the description of the dashboard says that it came from."""

    try:
        return str(yaml.safe_load(files[ADAPTER_PATH])["template"]["name"])
    except (KeyError, TypeError, ValueError, yaml.YAMLError, RecursionError):
        return None


def built_in_named(package: str | None) -> str | None:
    """The template of MdBind with this name of package."""

    for source in sorted(BUILT_IN.iterdir()):
        if package and (source / "manifest.yaml").is_file():
            with open_template(source) as (_root, found):
                if found.name == package:
                    return source.name
    return None


def has_laws(files: Mapping[str, bytes]) -> bool:
    return bool(law.defined(_text(files, CONSTITUTION_PATH), {law.LAWS})) or any(
        path.startswith(LAWS_FOLDER) and law.is_law(data.decode("utf-8", "replace")) for path, data in files.items())


def _text(files: Mapping[str, bytes], path: str) -> str:
    try:
        return files.get(path, b"").decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InvalidRequest(f"{path} is not UTF-8 text") from exc


def propose(
    files: Mapping[str, bytes], package: TemplatePackage, *, template: str, language: str, today: str,
    laws: Mapping[str, Any] | None = None, without: Iterable[str] = (),
) -> Proposal:
    """The laws of ``package`` for the memory in ``files``; :class:`InvalidRequest` when it cannot receive them."""

    contract, without = package.constitution, set(without)
    if contract is None or not contract.laws:
        raise InvalidRequest(f"the template {template} brings no laws")
    if has_laws(files):
        raise InvalidRequest("this project already has laws; change them, or add one, with file.change")
    if unknown := sorted(without - {w.id for w in contract.laws}):
        raise InvalidRequest(f"unknown law: {', '.join(unknown)}; there are: {', '.join(w.id for w in contract.laws)}")
    contract = replace(contract, laws=tuple(w for w in contract.laws if w.id not in without))
    if not contract.laws:
        raise InvalidRequest("no law is left to enter")

    before = _text(files, CONSTITUTION_PATH)
    head = law.head_of(before)
    who = next((v for v in (head.get("granted_by"), head.get("owner")) if law.text_problem(v) is None), None)
    values = {"constituent": who, "laws": dict(laws or {})}
    if head.get("language") not in (None, language):
        raise InvalidRequest(f"the constitution says that the official language is {head['language']}, and not {language}")
    try:
        texts = law.render_laws(contract, values, lang=language, today=today)
    except law.ConstitutionError as exc:
        raise InvalidRequest("; ".join(exc.problems[:20])) from exc
    written = {f"{LAWS_FOLDER}{Path(path).name}": text for path, text in texts.items()}
    if taken := sorted(p for p in written if p in files):
        raise InvalidRequest(f"{', '.join(taken)} already exists and is not a law: move it, or leave that law out")
    listed = bool(before) and head.get("stability") != "immutable"
    title = ""
    if listed:
        try:
            after, title = law.with_laws(before, contract, lang=language, today=today)
        except law.ConstitutionError as exc:
            raise InvalidRequest("; ".join(exc.problems)) from exc
        written[CONSTITUTION_PATH] = after

    problems: list[str] = []
    changes = [{"action": "write", "path": path, "content": text} for path, text in sorted(written.items())]
    try:
        apply_changes(files, changes, read_base=files.get, approved_by="-")  # the same rules as any other change
    except InvalidRequest as exc:
        problems.append(str(exc))
    changed = {w.id for w in law.changed_laws(contract, values, language)}
    result = {path: text.encode() for path, text in written.items()}
    shown = [*([title] if title else []), *(written[f"{LAWS_FOLDER}{w.id}.md"] for w in contract.laws if w.id in changed)]
    return Proposal(result, {
        "template": template, "version": package.version, "language": language, "conversation": CONVERSATION,
        "text": law.reading_text(shown, language) if shown else "", "listed": listed,
        "laws": [{"id": w.id, "title": w.title[language], "about": w.about[language], "changed": w.id in changed,
                  "articles": [{k: v for k, v in a.items() if k != "change"} for a in law.law_articles(contract, values, w, language)]}
                 for w in contract.laws],
        "already": {w.id: law.reading_text(found, language) for w in contract.laws if (found := law.defined(before, set(w.receives)))},
        "id_formats": _id_formats(files), "files": sorted(result), "problems": problems,
        "code": None if problems else _digest(template, result),
    })


def _id_formats(files: Mapping[str, bytes]) -> dict[str, str]:
    try:
        types = yaml.safe_load(files[LAYOUT_PATH])["artifact_types"].items()
        return {str(kind): in_words(str(cfg.get("id_format", f"{kind}-{{n:03d}}"))) for kind, cfg in types}
    except (KeyError, TypeError, AttributeError, ValueError, yaml.YAMLError, RecursionError):
        return {}


def _digest(template: str, files: Mapping[str, bytes]) -> str:
    total = hashlib.sha256(template.encode())
    for path, content in sorted(files.items()):
        total.update(repr((path, hashlib.sha256(content).hexdigest())).encode())
    return total.hexdigest()[:40]
