"""Creation of projects from a template, with a constitution approved by a person (B-084).

Two steps. ``project.preview`` receives the answers, builds every file of the new memory, and
returns the complete constitution with a code; it writes nothing. ``project.create`` receives
the same answers and the code, builds the files again, and writes them in one commit only when
they are the ones that were shown. The server keeps nothing between the two steps: the code is
a signature of the files, made with a key that exists only in this process.

The server cannot know whether a person read the text; the agent is told to show it and wait.

A member needs the role :data:`~mdbind.platform.auth.CREATE_ROLE`, and the administrator may set a limit of projects.
Whoever creates a project may write to it; the store keeps who it was.

Templates are those of MdBind and the signed packages (``*.zip``) that the administrator puts in
``<data>/templates``. A caller names a template and never gives an address.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

import yaml

from mdbind import constitution as law
from mdbind.law_agreement import in_words
from mdbind.template_packages import TemplatePackage, TemplatePackageError, lawful_layout, open_template, render_memory
from mdbind.templates import TemplateRenderError

from .auth import CREATE_ROLE, Caller
from .commands import CommandError, CommandResult, ValidationReport
from .git import Signature
from .laws import BUILT_IN
from .schema import SERVER_COMMANDS, InvalidRequest, validate_parameters
from .store import LAYOUT_PATH, MAIN_REF, MemoryStore, ProjectExistsError

_log = logging.getLogger(__name__)

TEMPLATES_DIR = "templates"  # under the data folder, for the packages of the administrator
CONTENT_TRAILER = "Mdb-Content"
_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")
# Variables that come from other parameters, or from the server; never a question for the person.
_FIXED = ("project_name", "owner", "lang", "language", "memory_root", "template_profile", "created_at", "updated_at", "on_server")
MAX_VALUE = 200
# It goes with the description of the template, so that the agent has it when it needs it, in any client.
CONVERSATION = """\
Talk with the person in their language and in plain words. Only they decide the rules; you help.
1. First use what you already know from the conversation and the code of the project; do not ask it again,
   but confirm it. Suggest a project ID, a name, and the template that fits, and say why. In one of the first
   messages ask for the official language, out of 'languages': suggest that of the conversation, and say that every
   record will be written in it. Never choose it for the person.
2. Ask at most 2 questions in each message, and wait. In each message say how many definitions are left, out of
   'definitions': the language, every item of 'choices', and every required item of 'placeholders'. The stability and
   'changes' count as one: ask who approves a change and how when you ask how hard it must be to change.
   The laws of step 7 are not counted: say that they are one last question.
3. For each choice, explain the options with their meaning, not only the legal name; suggest one and say why.
   Make your own questions for each placeholder, for this project; do not read the description aloud.
4. The rules regulate the agents and the people of the team. Ask about both.
5. Write each rule as a short article, faithful to the answer. Never add a rule, number, or name that the person did
   not give or accept. Offer the optional placeholders once, together; without an answer they disappear.
6. 'historical' needs a project to start from: read its constitution, and ask which rules stay.
   'immutable' needs a warning, that not even an error can be corrected, and a second, separate yes.
7. When nothing is left, show the laws: the rules of the method, which the template brings written, in 'laws'. Read
   them in the official language: describe the template again if this answer is in another. Show one line for each law
   (title and about), and ask whether to keep them or to change something, or to read one in full. Every law stays, and
   later changes only with an approval. For a change, write the new article, show it beside the old one, and wait for
   a yes. Send in constitution.laws only the laws that changed, each with all its articles, also the equal ones. To
   change the format of an ID, change it in the law, with its example (B-NNN, such as B-001): the server follows the
   law. The letters before the numbers do not change. Without changes, send no 'laws'.
8. Classify the constitution by yourself with 'analysis'. Tell the person each class in
   one sentence, say that it is a forecast, and ask whether the project may keep it. It is yours: the person
   allows or refuses it, but does not change it. Without permission, send no 'analysis'.
9. Call project_preview. Show data.text complete and unchanged: the constitution, and each law that changed. Say which laws
   of data.laws enter as they are, offer to show them, and ask whether to create the project.
   A change in anything needs a new preview, shown again.
10. Call project_create only after an explicit yes to that text. Silence, or a yes given before the text was shown,
   is not a yes. Never answer for the person: if nobody can answer now, stop before creating.
11. Then tell the person that the project exists, the address in data.dashboard if there is one, and what the first
   piece of work may be. Neither the questions nor the conversation are kept."""


def template_sources(store: MemoryStore) -> dict[str, Path]:
    """Templates by name. A package never takes the name of a template of MdBind."""

    own = store.data_dir / TEMPLATES_DIR
    found = {p.stem: p for p in sorted(own.glob("*.zip")) if p.is_file() and _NAME.fullmatch(p.stem)} if own.is_dir() else {}
    found.update({p.name: p for p in sorted(BUILT_IN.iterdir()) if (p / "manifest.yaml").is_file()})
    return dict(sorted(found.items()))


class _Refused(Exception):
    def __init__(self, error_type: str, detail: str, data: Mapping[str, Any] | None = None, errors: Iterable[str] = ()) -> None:
        super().__init__(detail)
        self.error_type, self.detail, self.data, self.errors = error_type, detail, data, tuple(errors)


class ProjectCreator:
    """Runs the commands that act on the server, and not on one project."""

    def __init__(
        self, store: MemoryStore, *, clock: Callable[[], float], errors_for_tree: Callable[[Mapping[str, bytes]], Iterable[str]],
        member_projects: int | None = None,
    ) -> None:
        self.store = store
        self.member_projects = member_projects
        self._clock = clock
        self._errors_for_tree = errors_for_tree
        self._key = secrets.token_bytes(32)

    def execute(self, name: str, parameters: Mapping[str, Any], caller: Caller) -> CommandResult:
        params = dict(parameters)
        project = params.get("project") if isinstance(params.get("project"), str) else None
        work = {"template.list": self._list, "template.describe": self._describe,
                "project.preview": self._preview, "project.create": self._create}
        writes, author = name == "project.create", caller.author
        try:
            try:
                validate_parameters(name, params, SERVER_COMMANDS)
            except InvalidRequest as exc:
                raise _Refused("invalid_request" if name in SERVER_COMMANDS else "unknown_command", str(exc)) from exc
            data, commit, files = work[name](params, caller)
        except _Refused as exc:
            return self._result(name, project, author if writes else None, data=exc.data, error=CommandError(exc.error_type, exc.detail),
                                validation=ValidationReport(not exc.errors, exc.errors))
        except (TemplatePackageError, TemplateRenderError, OSError) as exc:
            _log.warning("%s: the template failed", name, exc_info=True)
            return self._result(name, project, None, error=CommandError("validation_failed", f"the template cannot be used: {exc}"))
        return self._result(name, project, author if writes else None, data=data, commit=commit, files=files)

    @staticmethod
    def _result(name, project, author, *, data=None, commit=None, files=(), error=None, validation=None) -> CommandResult:
        return CommandResult(
            command=name, identities=(), affected_files=tuple(files), previous_commit=None, new_commit=commit,
            validation=validation or ValidationReport(True), project=project, author=author,
            attempts=0 if error else 1, error=error, data=data,
        )

    # -- templates ------------------------------------------------------------------------------

    def _sources(self) -> dict[str, Path]:
        return template_sources(self.store)

    def _source(self, name: str) -> Path:
        source = self._sources().get(name)
        if source is None:
            raise _Refused("not_found", f"unknown template: {name}; template.list has the names")
        return source

    def _list(self, params, caller):
        templates = []
        for name, source in self._sources().items():
            try:
                with open_template(source) as (root, package):
                    if package.constitution is None:
                        raise TemplatePackageError("it does not say what the constitution must define")
                    about = yaml.safe_load((root / "manifest.yaml").read_text(encoding="utf-8")).get("description")
                templates.append({"template": name, "version": package.version, "description": str(about or "")})
            except (TemplatePackageError, OSError, ValueError, yaml.YAMLError) as exc:
                _log.warning("template %s cannot be used: %s", name, exc)
        return {"templates": templates, "may_create": caller.may_create() and self._left(caller) != 0}, None, ()

    def _describe(self, params, caller):
        lang = params.get("language", "en")  # only of these words; nobody chose the language of the memory yet
        with open_template(self._source(params["template"])) as (_root, package):
            contract = self._contract(package)
            return {
                "template": params["template"], "version": package.version, "language": lang,
                "conversation": CONVERSATION, "definitions": law.total(contract) + 1,  # the language is one more
                "languages": [{"id": key, "name": name} for key, name in law.LANGUAGE_NAMES.items()], **law.describe(contract, lang),
                "settings": [
                    {"name": v.name, "about": v.prompt, "default": v.default, "required": v.required and v.default is None}
                    for v in package.variables if v.name not in _FIXED
                ],
            }, None, ()

    @staticmethod
    def _contract(package: TemplatePackage) -> law.Contract:
        if package.constitution is None:
            raise _Refused("invalid_request", "this template does not say what the constitution must define")
        return package.constitution

    # -- permission -----------------------------------------------------------------------------

    def _left(self, caller: Caller) -> int | None:
        """How many projects the member may still create; ``None`` without a limit."""

        if self.member_projects is None or caller.roles is None:  # no limit set; local mode, or a bearer token
            return None
        made = sum((self.store.creator(p) or {}).get("id") == caller.token_id for p in self.store.list_projects())
        return max(0, self.member_projects - made)

    @staticmethod
    def _allow(caller: Caller) -> None:
        if not caller.may_create():
            raise _Refused("forbidden", f"your account may not create projects: the role '{CREATE_ROLE}' is missing")

    def _limit(self, caller: Caller) -> None:
        if self._left(caller) == 0:
            raise _Refused("forbidden", f"your account already created {self.member_projects} projects, the limit of this server; "
                                        "ask its administrator")

    # -- preview and creation -------------------------------------------------------------------

    def _build(self, params: Mapping[str, Any]) -> tuple[dict[str, bytes], str, dict[str, Any]]:
        """Every file of the memory, the name of the constitution, and what identifies the template."""

        lang = params.get("language")
        today = datetime.fromtimestamp(self._clock(), tz=timezone.utc).date().isoformat()
        values, analysis = params["constitution"], params.get("analysis")
        with open_template(self._source(params["template"])) as (root, package):
            contract = self._contract(package)
            problems = [] if lang else ["still to be defined: language, the official language of the memory; ask the person"]
            problems += law.check_values(contract, values)
            problems += law.check_analysis(analysis) if analysis is not None else []
            name, owner = params["name"], values.get("constituent")
            for label, value in (("name", name), ("constituent", owner)):
                if value is not None and (problem := _value_problem(value)):
                    problems.append(f"{label} {problem}")
            context, more = self._settings(package, params.get("settings") or {})
            problems += more
            if problems:
                left = ([] if lang else ["language"]) + law.missing(contract, values)
                raise _Refused("invalid_request", "; ".join(problems[:20]), {
                    "problems": problems[:100], "missing": left, "left": len(left), "definitions": law.total(contract) + 1})
            context |= {"project_name": name.strip(), "owner": owner.strip(), "created_at": today, "updated_at": today, "lang": lang,
                        "language": lang, "memory_root": package.memory_root, "template_profile": "standard", "on_server": True}
            files = render_memory(root, package, context, lang=lang)
            target = Path(contract.target)
            try:
                target = target.relative_to(package.memory_root or "scrum")
            except ValueError:
                raise TemplatePackageError(f"'{contract.target}' is outside the folder of the memory") from None
            files[target.as_posix()] = law.render(
                contract, values, project_name=name, lang=lang, today=today, analysis=analysis is not None).encode()
            laws: dict[str, bytes] = {}
            for path, text in law.render_laws(contract, values, lang=lang, today=today).items():
                laws[Path(path).relative_to(package.memory_root or "scrum").as_posix()] = text.encode()
            files |= laws
            if analysis is not None:
                files[(target.parent / law.ANALYSIS_FILE).as_posix()] = law.render_analysis(analysis, lang=lang, today=today).encode()
            layout, problems = lawful_layout(package, files.get(LAYOUT_PATH), {Path(path).name: text.decode() for path, text in laws.items()}, lang)
            files[LAYOUT_PATH] = layout or b"layout_version: 1\nartifact_types: {}\n"
            if problems:
                raise _Refused("invalid_request", "; ".join(problems), {
                    "problems": problems, "missing": [], "left": 0, "definitions": law.total(contract) + 1})
            return files, target.as_posix(), {"template": params["template"], "version": package.version}

    @staticmethod
    def _settings(package: TemplatePackage, given: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
        known = {v.name: v for v in package.variables if v.name not in _FIXED}
        problems = [f"unknown setting: {name}" for name in sorted(set(given) - set(known))]
        context: dict[str, Any] = {}
        for name, variable in known.items():
            value = given.get(name, variable.default)
            if value is None or value == "":
                if variable.required:
                    problems.append(f"the setting {name} is required")
                continue
            if isinstance(value, bool) or not isinstance(value, (str, int)):
                problems.append(f"the setting {name} must be a text or a whole number")
            elif isinstance(value, str) and name in given and (problem := _value_problem(value)):
                problems.append(f"the setting {name} {problem}")
            context[name] = value
        return context, problems

    @staticmethod
    def _digest(project: str, origin: Mapping[str, Any], files: Mapping[str, bytes]) -> str:
        total = hashlib.sha256(repr((project, origin["template"], origin["version"])).encode())
        for path, content in sorted(files.items()):
            total.update(repr((path, hashlib.sha256(content).hexdigest())).encode())
        return total.hexdigest()

    def _code(self, digest: str, author: Signature) -> str:
        return hmac.new(self._key, f"{digest}\n{author.email}".encode(), hashlib.sha256).hexdigest()[:40]

    def _preview(self, params, caller):
        self._allow(caller)
        project, author = params["project"], caller.author
        if project in self.store.list_projects():
            raise _Refused("project_exists", f"project already exists: {project}")
        self._limit(caller)
        files, target, origin = self._build(params)
        self._check(files)
        lang = params["language"]
        with open_template(self._source(params["template"])) as (_root, package):
            contract = self._contract(package)
        changed = {w.id for w in law.changed_laws(contract, params["constitution"], lang)}
        folder = Path(target).parent
        shown = [target, *((folder / law.LAWS / f"{w.id}.md").as_posix() for w in contract.laws if w.id in changed),
                 (folder / law.ANALYSIS_FILE).as_posix()]
        types = yaml.safe_load(files[LAYOUT_PATH])["artifact_types"]
        return {
            **origin, "language": lang,
            "text": law.reading_text((files[p].decode() for p in shown if p in files), lang),
            "laws": [{"id": w.id, "title": w.title[lang], "about": w.about[lang], "changed": w.id in changed} for w in contract.laws],
            "id_formats": {kind: in_words(cfg.get("id_format", f"{kind}-{{n:03d}}")) for kind, cfg in types.items()},
            "files": sorted(files), "code": self._code(self._digest(project, origin, files), author),
        }, None, ()

    def _check(self, files: Mapping[str, bytes]) -> None:
        if errors := sorted(self._errors_for_tree(files)):
            raise _Refused("validation_failed", f"the new memory would have {len(errors)} validation error(s)", errors=errors[:50])

    def _create(self, params, caller):
        self._allow(caller)
        project, author = params["project"], caller.author
        exists = project in self.store.list_projects()
        if exists and (done := self._already(project, params, author)):
            return done
        if exists:
            raise _Refused("project_exists", f"project already exists: {project}")
        self._limit(caller)
        files, _target, origin = self._build(params)
        digest = self._digest(project, origin, files)
        if not hmac.compare_digest(self._code(digest, author).encode(), params["code"].encode()):
            raise _Refused("preview_required", "this is not the text that was shown, or its preview is too old: call project.preview "
                                               "again, show the constitution to the person, and use the new code")
        self._check(files)
        layout = yaml.safe_load(files[LAYOUT_PATH])
        try:
            repo = self.store.create_project(
                project, author, layout=layout, files=files, timestamp=int(self._clock()),
                creator=creator_record(caller, self._clock()),
                trailers={"Mdb-Command": "project.create", "Mdb-Template": f"{origin['template']}@{origin['version']}", CONTENT_TRAILER: digest})
        except ProjectExistsError as exc:
            if done := self._already(project, params, author):
                return done
            raise _Refused("project_exists", str(exc)) from exc
        commit = repo.resolve_commit(MAIN_REF)
        _log.info("project %s created by %s from the template %s", project, caller.token_id or "local", origin["template"])
        return {"project": project, "commit": commit, **origin}, commit, sorted(files)

    def _already(self, project: str, params, author: Signature):
        """The result of the same creation, repeated after a lost answer; ``None`` for any other project."""

        repo = self.store.open_project(project)
        first = repo.history(MAIN_REF, limit=1)[0]
        if first.parents or first.author != author or CONTENT_TRAILER not in first.trailers:
            return None
        try:
            files, _target, origin = self._build(params)
        except _Refused:
            return None
        if first.trailers[CONTENT_TRAILER] != self._digest(project, origin, files):
            return None
        return {"project": project, "commit": first.commit_sha, **origin, "replayed": True}, first.commit_sha, sorted(files)


def creator_record(caller: Caller, now: float) -> dict[str, str] | None:
    """What the server keeps about the creator. In local mode nobody is known."""

    if caller.token_id is None:
        return None
    created = datetime.fromtimestamp(int(now), tz=timezone.utc).isoformat()
    return {"id": caller.token_id, "name": caller.author.name, "created": created}


def _value_problem(value: Any) -> str | None:
    """Why a template cannot hold this value, which it writes in Markdown and in YAML, with or without quotes."""

    if problem := law.text_problem(value):
        return problem
    value = value.strip()
    if len(value) > MAX_VALUE:
        return f"has more than {MAX_VALUE} characters"
    try:
        plain, quoted = yaml.safe_load(f"a: {value}"), yaml.safe_load(f'a: "{value}"')
    except yaml.YAMLError:
        plain = quoted = None
    if plain != {"a": value} or quoted != {"a": value}:
        return "has characters that cannot be used here, such as ': ', ' #', or quotes, or is only a number or a date"
    return None
