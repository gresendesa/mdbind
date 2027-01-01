"""Pages of the dashboard: a project, at one commit, as HTML (B-070).

The dashboard only shows. It receives a :class:`ReadOnlyMemory`, which has no
way to write. Projects, Constitution (DEC-023), Item, and the documents exist
for every project; the other pages come from its adapter.
"""

from __future__ import annotations

import functools
import json
import logging
import re
import threading
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import quote

import jinja2
from markupsafe import Markup

from .dashboard_adapter import (
    ADAPTER_PATH,
    CONSTITUTION_PATH,
    INTERFACE_VERSION,
    MEANINGS,
    Adapter,
    AdapterError,
    Page,
    load_adapter,
    words,
)
from .dashboard_data import BlockReader, History, HistoryCache, MetadataCache, Record, Snapshot, as_date
from .dashboard_finished import MAX_SEARCH, choose, ended, plain
from .dashboard_map import FileLinks, matching, shapes
from .dashboard_overview import overview, work_type
from .dashboard_pointers import FIELD, LINK, Pointers, entries_of
from .dashboard_text import Language, Markdown, guess_language
from .git import GitRepository, NotFoundError
from .identity import artifact_type
from .store import MAIN_REF, MemoryStore

_log = logging.getLogger("mdbind.dashboard")

MAX_SNAPSHOTS = 16
MAX_POINTERS = 300  # shown in one page; the filter reaches the others
MAX_ENTRY_POINTERS = 30  # of each record in a page that shows many of them
DOCUMENTS_PAGE = "documents"
FINISHED_PAGE = "finished"
OVERVIEW_PAGE = "overview"
MAP_PAGE = "map"
_LAW_FILE = re.compile(r"laws/([^/]+)\.md")
_LAW_LINK = re.compile(r"\]\((laws/[^()#\s]{1,300})")
_PIECES = re.compile(r"(\{[a-z][a-z0-9_-]*\})")
_NO_ADAPTER = Adapter(INTERFACE_VERSION, {}, {}, {}, {}, ())
_BAND_BLOCKS = ("text", "progress")  # at the start of a page, they belong to its header
_SHOWN = {"changes": 8, "list": 100, "timeline": 200, "closed": 5, "pointers": 10}  # the rest opens on demand


class ReadOnlyMemory:
    """What the dashboard may do with the memories: list and read."""

    def __init__(self, store: MemoryStore) -> None:
        self.projects = store.list_projects

        def open_project(project: str) -> "ReadOnlyRepository":
            return ReadOnlyRepository(store.open_project(project))

        self.open = open_project


class ReadOnlyRepository:
    """The reading half of a Git repository."""

    _READS = ("resolve_commit", "list_tree", "read_blob", "file_reader", "history", "changed_paths")

    def __init__(self, repo: GitRepository) -> None:
        self.root = repo.root
        for name in self._READS:
            setattr(self, name, getattr(repo, name))


def item_address(project: str, artifact_id: str) -> str:
    return f"/p/{quote(project)}/item/{quote(artifact_id)}"


class ProjectView:
    """One project, at one commit, in one language."""

    def __init__(self, project: str, snapshot: Snapshot, history: History, language: Language) -> None:
        self.id = project
        self.snapshot = snapshot
        self.history = history
        self.t = language
        self.adapter = _NO_ADAPTER
        self.adapter_error: str | None = None
        raw = snapshot.raw(ADAPTER_PATH)
        if raw is not None:
            try:
                self.adapter = load_adapter(raw)
            except AdapterError as exc:
                self.adapter_error = str(exc)
        self.reader = BlockReader(self.adapter, snapshot, history, language.now.date())
        self._by_path = {r.path: r.id for r in snapshot.artifacts.values()}
        self.markdown = Markdown(self.address_of, language)
        self._shown_sources: dict[str, dict[str, Any]] = {}

    @functools.cached_property
    def name(self) -> str:
        text = self.snapshot.text(CONSTITUTION_PATH)
        found = Snapshot.metadata_of(text, "constitution").get("project_name") if text else None
        return str(found)[:80] if found else self.id

    @property
    def changed_at(self) -> int:
        return self.snapshot.committed_at

    # -- addresses ----------------------------------------------------------------------------

    def address_of(self, path: str) -> str | None:
        """Address of the page that shows a file, or ``None`` if there is none."""

        if path == CONSTITUTION_PATH and path in self.snapshot.paths:
            return self.page_address("constitution")
        if path in self._by_path:
            return item_address(self.id, self._by_path[path])
        if path.endswith(".md") and not path.startswith(".mdb/") and path in self.snapshot.paths:
            return f"/p/{quote(self.id)}/doc/{quote(path)}"
        return None

    def page_address(self, page: str) -> str:
        return f"/p/{quote(self.id)}/{quote(page)}"

    @property
    def has_finished(self) -> bool:
        """Whether the common page of what ended exists. A page of the adapter with the same name takes its place."""

        return (any(s["meaning"] == "done" for s in self.adapter.statuses.values())
                and not any(p.id == FINISHED_PAGE for p in self.adapter.pages))

    @property
    def has_overview(self) -> bool:
        return bool(self.adapter.statuses) and not any(p.id == OVERVIEW_PAGE for p in self.adapter.pages)

    @property
    def has_map(self) -> bool:
        return not any(p.id == MAP_PAGE for p in self.adapter.pages)

    def map_address(self, key: str) -> str | None:
        """The map with one record or document chosen."""

        return f"{self.page_address(MAP_PAGE)}?at={quote(key, safe='')}" if self.has_map else None

    @property
    def tabs(self) -> list[dict[str, str]]:
        own = [{"id": p.id, "title": words(p.title, self.t.code)} for p in self.adapter.pages]
        common = {"id": "constitution", "title": self.t("constitution")}
        documents = [] if any(p.id == DOCUMENTS_PAGE for p in self.adapter.pages) else [
            {"id": DOCUMENTS_PAGE, "title": self.t("documents")}
        ]
        whole = [{"id": OVERVIEW_PAGE, "title": self.t("overview")}] if self.has_overview else []
        finished = [{"id": FINISHED_PAGE, "title": self.t("finished")}] if self.has_finished else []
        files = [{"id": MAP_PAGE, "title": self.t("map")}] if self.has_map else []
        found = [*own[:1], *whole, common, *own[1:2], *finished, *files, *own[2:], *documents] if own else [*documents, common, *files]
        return [{**tab, "href": self.page_address(tab["id"])} for tab in found]

    # -- words --------------------------------------------------------------------------------

    def words(self, value: Any, number: int | None = None) -> str:
        return words(value, self.t.code, number)

    def status(self, record_or_status: Any) -> str:
        status = record_or_status.status if isinstance(record_or_status, Record) else record_or_status
        if status is None:
            return self.t("no_status")
        entry = self.adapter.statuses.get(status) if isinstance(status, str) else None
        if entry:
            return self.words(entry["label"])
        return str(status)[:60] if not self.adapter.statuses else self.t("unknown_status", status=str(status)[:60])

    def field_label(self, name: str) -> str:
        entry = self.adapter.fields.get(name)
        return self.words(entry["label"]) if entry else name

    def field_value(self, name: str, value: Any) -> Markup:
        """A value in words; the ID of an artifact becomes a link with its title."""

        if isinstance(value, (list, dict)):
            return Markup(", ").join(self.field_value(name, v) for v in value) or Markup(self.t("no_value"))
        if value is None or value == "":
            return Markup(self.t("no_value"))
        entry = self.adapter.fields.get(name)
        values = (entry or {}).get("values") or {}
        known = values.get(str(value))
        if known is None and name == "status":  # a note may follow it: "approved (item 1 replaced)"
            known = values.get(str(value).partition(" (")[0])
        if known is not None:
            return Markup(self.markdown.inline(self.words(known)))
        if name == "status":
            return self.markdown.inline(self.status(value))
        if isinstance(value, str) and value in self.snapshot.artifacts:
            return self.link(self.best(self.snapshot.artifacts[value]))
        day = as_date(value) if isinstance(value, str) and len(value) >= 10 else None
        return self.t.ago(day) if day else self.markdown.inline(value)

    def best(self, record: Record) -> Record:
        """The record with the title that its type uses, such as the goal of a sprint."""

        for spec in self.adapter.sources.values():
            if "title" in spec and spec.get("artifacts") == record.id.split("-", 1)[0]:
                return self.reader.named(record, spec)
        return record

    def facts(self, record: Record, names: Iterable[str]) -> list[tuple[str, Markup]]:
        """Fields that a record has, among ``names``."""

        found = [(n, record.fields.get(n)) for n in names]
        return [(self.field_label(n), self.field_value(n, v)) for n, v in found if v not in (None, "", [], {})]

    def title(self, record: Record) -> Markup:
        return self.markdown.inline(record.title or record.id)

    def link(self, record: Record) -> Markup:
        return Markup('<a href="{}">{}</a>').format(item_address(self.id, record.id), self.title(record))

    # -- what points here ----------------------------------------------------------------------

    @functools.cached_property
    def _together(self) -> dict[str, tuple[str, Record]]:
        """Records without a page of their own: they live together in one file."""

        found = entries_of(self.adapter.sources, self.reader.records)
        return {k: v for k, v in found.items() if k not in self.snapshot.artifacts}

    @property
    def pointers(self) -> Pointers:
        """Read once for each commit; the snapshot keeps it."""

        with self.snapshot.lock:
            if self.snapshot.pointers is None:
                self.snapshot.pointers = Pointers(self.snapshot, {k: r for k, (_, r) in self._together.items()})
            return self.snapshot.pointers

    def _pointing(self, key: str) -> dict[str, Any]:
        """How a record or document is shown in the lists of what points to another one."""

        if key not in self._shown_sources:  # a page of decisions shows the same ones many times
            self._shown_sources[key] = self._source(key)
        return self._shown_sources[key]

    def _source(self, key: str) -> dict[str, Any]:
        if key in self.snapshot.artifacts:
            record = self.best(self.reader.artifact(key))
            return {"status": self.status(record), "kind": artifact_type(key), "record": record, "title": self.title(record), "href": item_address(self.id, key)}
        if key in self._together:
            source, record = self._together[key]
            page = next((p.id for p in self.adapter.pages for b in p.spec.get("blocks") or ()
                         if b["block"] == "timeline" and b.get("source") == source), None)
            href = f"{self.page_address(page)}#{quote(key)}" if page else self.address_of(record.path)
            status = self.field_value("status", record.status) if record.status else None  # such as "approved"
            return {"status": status, "kind": artifact_type(key), "record": record, "title": self.title(record), "href": href}
        return {"status": None, "kind": "", "record": None, "title": self.document_title(key), "href": self.address_of(key)}

    def kind_name(self, kind: str) -> str:
        """Name of a type of record: by the layout of the memory, by its source in the adapter, or its prefix."""

        if not kind:
            return self.t("documents")
        source = next((s for k, (s, _) in self._together.items() if artifact_type(k) == kind), None)
        for name in (self.snapshot.record_types.get(kind), source):
            if name and self.t.knows(f"kind_{name}"):
                return self.t(f"kind_{name}")
        return kind

    def kind_count(self, kind: str, number: int) -> str:
        key = f"n_{self.snapshot.record_types.get(kind)}"
        return self.t(key, number) if self.t.knows(key) else f"{number} {kind}"

    def pointing_to(self, key: str, only: str | None = None, limit: int = MAX_POINTERS) -> dict[str, Any]:
        """What points to a record or document. ``only``: one type of source."""

        found, lists = [], []
        for pointer in self.pointers.to.get(key, ()):
            source = self._pointing(pointer.source)
            if source["href"] is None:
                continue
            (lists if pointer.source in self.pointers.lists else found).append({**source, "pointer": pointer})
        kinds: dict[str, int] = {}
        for item in found:
            kinds[item["kind"]] = kinds.get(item["kind"], 0) + 1
        only = only if only in kinds else None
        shown = [i for i in found if only is None or i["kind"] == only]
        return {"key": key, "total": len(found), "count": len(shown), "items": shown[:limit], "lists": lists, "only": only,
                "kinds": [(k, self.kind_name(k), n) for k, n in sorted(kinds.items(), key=lambda x: (x[0] == "", x[0]))]}

    # -- map of the files ----------------------------------------------------------------------

    @functools.cached_property
    def file_links(self) -> FileLinks:
        """Read once for each commit, as the index that it comes from."""

        pointers = self.pointers
        with self.snapshot.lock:
            if self.snapshot.file_links is None:
                documents = [p for p in self.snapshot.paths if p not in self._by_path and self.address_of(p)]
                self.snapshot.file_links = FileLinks(
                    pointers, [*self.snapshot.artifacts, *documents],
                    {k: self._by_path.get(r.path, r.path) for k, (_, r) in self._together.items()})
            return self.snapshot.file_links

    def file_of(self, name: str) -> str | None:
        """The file that a person names by its ID, by its path, or by a record that lives in it."""

        name = name.strip()
        for key in (name, name.upper()):
            if key in self._together:
                path = self._together[key][1].path
                return self._by_path.get(path, path)
            if key in self.file_links.to:
                return key
        return None

    def point(self, key: str) -> dict[str, Any]:
        """A file in the map and in its lists: only text, without HTML."""

        found = self._pointing(key)
        record = found["record"]
        meaning = (record.meaning or "unknown") if record else "doc"
        return {"id": key, "title": str(found["title"].striptags())[:200] or key, "kind": found["kind"], "meaning": meaning,
                "status": found["status"] or self.t("document"), "href": found["href"], "record": record,
                "count": self.file_links.count[key], "map": self.map_address(key)}

    def how(self, pointer: Any) -> Markup:
        """How a source points, in words."""

        if pointer.how == FIELD:
            return Markup("{}").format(self.t("points_field", field=self.field_label(pointer.field)))
        if pointer.how == LINK:
            return Markup("{}").format(self.t("points_link"))
        return Markup("{}").format(self.t("points_text", text=pointer.excerpt))

    def rows_word(self, artifact_id: str, number: int) -> str:
        """What the rows inside an artifact are called."""

        for spec in self.adapter.sources.values():
            parent = self.adapter.sources.get(spec.get("rows_of", ""))
            if parent and artifact_id.startswith(parent["artifacts"] + "-") and "label" in spec:
                return self.words(spec["label"], number)
        return self.t("part", number)

    def sentence(self, value: Any, values: Mapping[str, Any], number: int | None) -> Markup | None:
        """A sentence of the adapter with its values; ``None`` when one of them is not known."""

        text = self.words(value, number)
        filled = {}
        for name, found in values.items():
            if f"{{{name}}}" in text and found is None:
                return None
            filled[name] = self.markdown.inline(found)
        out = Markup("")
        for piece in _PIECES.split(text):
            out += filled[piece[1:-1]] if piece[1:-1] in filled and piece.startswith("{") else piece
        return out

    # -- facts to tell ------------------------------------------------------------------------

    def tell(self, told: Mapping[str, Any]) -> list[Markup]:
        """One change, in plain words."""

        change, t = told["change"], self.t
        if change.kind == "removed":
            return [Markup.escape(t("c_removed"))]
        if change.kind == "created":
            status = change.status[1] if change.status else None
            return [Markup.escape(t("c_created") if status is None else t("c_created_as", status=self.status(status)))]
        out = []
        if change.status:
            out.append(Markup.escape(t("c_status", old=self.status(change.status[0]), new=self.status(change.status[1]))))
        if n := told["rows_finished"]:
            out.append(Markup.escape(t("c_rows", n, what=self.rows_word(change.id, n))))
        for name, (old, new) in told["fields"].items():
            pattern = Markup.escape(t("c_field", field="{field}", old="{old}", new="{new}"))
            out.append(pattern.format(field=self.field_label(name), old=self.field_value(name, old), new=self.field_value(name, new)))
        return out or [Markup.escape(t("c_text"))]

    # -- blocks -------------------------------------------------------------------------------

    def blocks(self, page: Page) -> list[dict[str, Any]]:
        return [self._block(spec) for spec in page.spec["blocks"]]

    def _block(self, spec: Mapping[str, Any]) -> dict[str, Any]:
        found = {
            "kind": spec["block"], "spec": spec, "side": bool(spec.get("side")),
            "title": self.words(spec["title"]) if "title" in spec else None,
            "empty_text": self.words(spec["empty"]) if "empty" in spec else None,
        }
        data = self.reader.block(spec)
        if spec["block"] in ("text", "document") and not data["empty"]:
            path = data["record"].path if spec["block"] == "text" else spec["file"]
            data["html"], _ = self.markdown.render(data["text"], path, title=spec["block"] == "text")
        return {**data, **found}

    def headline(self, page: Page, blocks: list[dict[str, Any]] | None = None) -> tuple[Markup, Markup | None]:
        """The main message of a page and the sentence below it."""

        spec, t = page.spec, self.t
        values = self.reader.values(spec)
        number = values.get(spec.get("plural"))
        head = self.sentence(spec["headline"], values, number) if "headline" in spec else None
        lead = self.sentence(spec["lead"], values, number) if "lead" in spec and head is not None else None
        if number == 0:  # "0 decisions" says less than the name of the page
            head, lead = None, lead if any(values.values()) else None
        for spec_block in spec["blocks"]:
            if spec_block["block"] != "board":
                continue
            # what asks for attention on a board is more important than its counts
            board = next((b for b in blocks or () if b["spec"] is spec_block), None) or self.reader.block(spec_block)
            stale = Markup.escape(t("stale_lead", board["stale"], days=spec_block["stale_days"])) if board["stale"] else None
            over = next((c for c in board["columns"] if c["over"]), None)
            if over:
                head = Markup.escape(t("over_title", len(over["items"]), column=self.status(over["status"]), limit=over["limit"]))
                lead = Markup(" ").join(filter(None, (stale, Markup.escape(t("over_lead")))))
            elif stale:
                lead = Markup(" ").join(filter(None, (lead, stale)))
        return head or Markup.escape(self.words(page.title)), lead

    def mix(self) -> dict[str, Any] | None:
        """Counts of the first page, for the list of projects."""

        page = self.adapter.pages[0] if self.adapter.pages else None
        for spec in (page.spec.get("blocks", ()) if page else ()):
            if spec["block"] in ("progress", "board"):
                records = self.reader.records(spec["source"])
                if records:
                    return {"counts": self.reader.counts(records), "total": len(records)}
        return None

    @functools.cached_property
    def laws(self) -> list[dict[str, Any]]:
        """The laws below the constitution (DEC-028), in its order; those that it does not list come last.

        Without a constitution there is none, and such files are documents like any other.
        """

        constitution = self.snapshot.text(CONSTITUTION_PATH) or ""
        if not constitution.strip():
            return []
        found = []
        for path in self.snapshot.paths:
            name = _LAW_FILE.fullmatch(path)
            if name and path not in self._by_path and self.snapshot.metadata(path, f"law.{name[1]}"):
                found.append({"path": path, "href": self.address_of(path), "title": self.document_title(path)})
        place = {path: n for n, path in enumerate(dict.fromkeys(_LAW_LINK.findall(constitution)))}
        return sorted(found, key=lambda w: (place.get(w["path"], len(place)), w["path"]))

    def documents(self) -> list[dict[str, Any]]:
        """Every text of the memory that is not an artifact, the constitution, or a law."""

        rules = {CONSTITUTION_PATH, *(w["path"] for w in self.laws)}

        found = []
        for path in self.snapshot.paths:
            address = self.address_of(path)
            if address and path not in self._by_path and path not in rules:
                found.append({"path": path, "href": address, "title": self.document_title(path), "at": self.history.touched.get(path)})
        return sorted(found, key=lambda d: (d["path"].count("/"), d["path"]))

    def document_title(self, path: str) -> Markup:
        return self.markdown.inline(Snapshot.title_of(self.snapshot.text(path) or "") or path)


class Dashboard:
    """Makes the pages. Every method returns ``(status, HTML)``."""

    def __init__(self, memory: ReadOnlyMemory, version: str, *,
                 backup: Callable[[Language], Mapping[str, Any] | None] = lambda language: None) -> None:
        self.memory = memory
        self._backup = backup
        self.version = version
        self._metadata = MetadataCache()
        self._histories = HistoryCache(self._metadata)
        self._snapshots: OrderedDict[tuple[str, str], Snapshot] = OrderedDict()
        self._lock = threading.Lock()
        self._reading: dict[str, threading.Lock] = {}  # one for each project
        self._jinja = jinja2.Environment(
            loader=jinja2.PackageLoader("mdbind.platform", "dashboard/templates"), autoescape=True,
            undefined=jinja2.StrictUndefined, trim_blocks=True, lstrip_blocks=True,
        )
        self._jinja.filters["moment"] = lambda text: int(datetime.fromisoformat(text).timestamp())
        self._jinja.globals.update(MEANINGS=MEANINGS, SHOWN=_SHOWN, MAX_ENTRY_POINTERS=MAX_ENTRY_POINTERS, version=version, item_address=item_address)

    # -- reading ------------------------------------------------------------------------------

    def head(self, project: str) -> str:
        """Commit that the pages of a project show now. Raises :class:`NotFoundError`."""

        try:
            return self.memory.open(project).resolve_commit(MAIN_REF)
        except ValueError as exc:  # not a possible name of a project
            raise NotFoundError(str(exc)) from exc

    def view(self, project: str, language: Language) -> ProjectView:
        try:
            repo = self.memory.open(project)
        except ValueError as exc:
            raise NotFoundError(str(exc)) from exc
        with self._lock:
            turn = self._reading.setdefault(str(repo.root), threading.Lock())
        with turn:  # many people may open the same project at once: it is read once
            snapshot, history = self._read(project, repo, repo.resolve_commit(MAIN_REF))
        return ProjectView(project, snapshot, history, language)

    def _read(self, project: str, repo: "ReadOnlyRepository", commit: str) -> tuple[Snapshot, History]:
        key = (project, commit)
        with self._lock:
            snapshot = self._snapshots.get(key)
            if snapshot is not None:
                self._snapshots.move_to_end(key)
        if snapshot is None:
            snapshot = Snapshot(repo, commit, self._metadata)
            with self._lock:
                self._snapshots[key] = snapshot
                for old in [k for k in self._snapshots if k[0] == project and k != key]:
                    del self._snapshots[old]
                while len(self._snapshots) > MAX_SNAPSHOTS:
                    self._snapshots.popitem(last=False)
        return snapshot, self._histories.get(repo, commit)

    # -- pages --------------------------------------------------------------------------------

    def _render(self, template: str, language: Language, **values: Any) -> str:
        defaults = {"view": None, "tab": None, "lead": None, "signing_in": template == "signin.html"}
        defaults["backup"] = None if defaults["signing_in"] else self._backup(language)
        return self._jinja.get_template(template).render(t=language, **{**defaults, **values})

    def projects(self, language: Language) -> tuple[int, str]:
        found = []
        for project in self.memory.projects():
            entry: dict[str, Any] = {"id": project, "name": project, "href": f"/p/{quote(project)}", "text": None,
                                     "at": None, "mix": None, "tab": None}
            try:
                view = self.view(project, language)
                entry.update(name=view.name, at=view.changed_at)
                if view.adapter_error:
                    entry["text"] = language("bad_adapter")
                elif not view.adapter.pages:
                    entry["text"] = language("no_adapter")
                else:
                    first = view.adapter.pages[0]
                    entry["tab"] = view.words(first.title)
                    entry["text"] = view.headline(first)[0] if not first.error else language("bad_page")
                    if entry["text"] == entry["tab"]:  # no main message yet
                        entry["tab"], entry["text"] = None, language("nothing")
                    entry["mix"] = view.mix()
            except Exception:  # noqa: BLE001 - one broken project must not hide the others
                _log.exception("dashboard: project %s cannot be read", project)
                entry["text"] = language("failed")
            found.append(entry)
        found.sort(key=lambda e: (-(e["at"] or 0), e["name"].casefold()))
        now = language.now.timestamp()
        recent = sum(1 for e in found if e["at"] and now - e["at"] < 2 * 86400)
        if not found:
            return 200, self._render("projects.html", language, title=language("no_projects"), lead=language("no_projects_help"), projects=[])
        lead = language("projects_recent", recent=recent) if recent else None
        return 200, self._render("projects.html", language, title=language("projects_n", len(found)), lead=lead, projects=found)

    def first_page(self, project: str, language: Language) -> str:
        """Address of the first page of a project."""

        view = self.view(project, language)
        return view.tabs[0]["href"]

    def page(self, project: str, page_id: str, language: Language, only: str | None = None,
             asked: Mapping[str, str] | None = None) -> tuple[int, str]:
        view = self.view(project, language)
        if page_id == "constitution":
            return self._constitution(view, only)
        page = next((p for p in view.adapter.pages if p.id == page_id), None)
        if page is None:
            if page_id == DOCUMENTS_PAGE:
                return self._documents(view)
            if page_id == FINISHED_PAGE and view.has_finished:
                return self._finished(view, asked or {})
            if page_id == OVERVIEW_PAGE and view.has_overview:
                return self._overview(view, asked or {})
            if page_id == MAP_PAGE:
                return self._map(view, asked or {})
            raise NotFoundError(page_id)
        if page.error:
            return 200, self._render("message.html", language, view=view, tab=page.id, title=language("bad_page"),
                                     lead=language("bad_page_lead"), detail=page.error)
        blocks = view.blocks(page)
        title, lead = view.headline(page, blocks)
        band = []
        while blocks and blocks[0]["kind"] in _BAND_BLOCKS and not blocks[0]["side"]:
            band.append(blocks.pop(0))
        about = next(iter(view.reader.records(page.spec["about"])), None) if "about" in page.spec else None
        return 200, self._render(
            "page.html", language, view=view, tab=page.id, title=title, lead=lead,
            band=[b for b in band if not b["empty"]], blocks=blocks, about=about,
            facts=view.facts(about, page.spec.get("show") or ()) if about else [],
        )

    def _constitution(self, view: ProjectView, only: str | None) -> tuple[int, str]:
        t = view.t
        text = view.snapshot.text(CONSTITUTION_PATH)
        if not text or not text.strip():
            return 200, self._render("message.html", t, view=view, tab="constitution", title=t("constitution_none"),
                                     lead=t("constitution_help"), detail=None)
        html, parts = view.markdown.render(text, CONSTITUTION_PATH, title=True, law=True)
        return 200, self._render("constitution.html", t, view=view, tab="constitution", title=t("constitution"),
                                 lead=t("constitution_laws", len(view.laws)) if view.laws else t("constitution_lead"),
                                 at=None, path=CONSTITUTION_PATH, pointing=view.pointing_to(CONSTITUTION_PATH, only), html=html, parts=parts, text_language=guess_language(text))

    def _overview(self, view: ProjectView, asked: Mapping[str, str]) -> tuple[int, str]:
        t = view.t
        data = overview(view.reader, view.pointers, ended(view.reader, view.best), view.words, asked.get("at"))
        if data is None:
            return 200, self._render("message.html", t, view=view, tab=OVERVIEW_PAGE, title=t("overview_none"),
                                     lead=t("overview_none_lead"), detail=None)
        done, live = data["counts"]["done"], len(data["live"])
        ready, held = len(data["ready"]), len(data["held"])
        said = []
        if data["fields"].waits_for and (ready or held):
            said.append(t.join(t(key, n) for key, n in (("can_start_n", ready), ("held_n", held)) if n) + ".")
        if data["dropped"]:
            said.append(t("dropped_n", data["dropped"]))
        numbers = [(done, t("finished"), view.page_address(FINISHED_PAGE))] if view.has_finished else []
        for page in view.adapter.pages:
            source = next((b["source"] for b in page.spec.get("blocks") or () if b["block"] == "timeline"), None) if not page.error else None
            if source:
                numbers.append((len(view.reader.records(source)), view.words(page.title), view.page_address(page.id)))
        numbers.append((len(view.documents()), t("documents"), view.page_address(DOCUMENTS_PAGE)))
        return 200, self._render(
            "overview.html", t, view=view, tab=OVERVIEW_PAGE, lead=" ".join(said) or None, o=data, numbers=numbers,
            title=t("overview_title", done, what=view.kind_count(data["kind"], live)) if done else t("finished_none"),
            central=[(view._pointing(key), n) for key, n in data["central"]],
        )

    def _map(self, view: ProjectView, asked: Mapping[str, str]) -> tuple[int, str]:
        """The map, and the same links in lists. ``at`` is a file, and ``q`` is a search."""

        t, links = view.t, view.file_links
        search = " ".join(asked.get("q", "")[:MAX_SEARCH].split())
        wanted = view.file_of(search or asked.get("at", ""))
        matches = [] if wanted else matching(((f, plain(f"{f} {view.point(f)['title']}")) for f in links.files), plain(search).split())
        if len(matches) == 1:
            wanted = matches[0]
        chosen = links.choose([wanted] if wanted else matches)
        points = [view.point(f) for f in chosen]
        lines, left_out = links.lines(chosen)
        work = work_type(view.reader)
        kinds = sorted({p["kind"] for p in points}, key=lambda k: (k == "", k != work, k))
        shape = shapes(kinds, work)
        meanings = [m for m in (*MEANINGS, "unknown") if any(p["meaning"] == m for p in points)]
        drawn = {
            "points": [[p["id"], p["title"], kinds.index(p["kind"]), p["meaning"], p["status"], p["href"], p["count"], int(p["id"] in links.lists)] for p in points],
            "lines": lines, "shapes": [shape[k] for k in kinds], "at": wanted, "found": len(matches), "part": len(chosen) < len(links.files),
            "words": {k: t(f"map_{k}") for k in ("in_view", "in_view_help", "to", "of", "open", "clear", "around", "more", "none", "tip", "matches", "hidden", "links")},
        }
        about = None
        if wanted:
            about = {**view.point(wanted), "to": links.to[wanted], "of": links.of[wanted]}
        return 200, self._render(
            "map.html", t, view=view, tab=MAP_PAGE, title=t("map_title"), lead=t("map_lead"), total=len(links.files), points=points,
            kinds=[(n, view.kind_name(k), shape[k]) for n, k in enumerate(kinds)], meanings=meanings, shape=shape, search=search,
            about=about, matches=matches, drawn_part=drawn["part"], wrong=bool(search and not wanted and not matches), left_out=left_out,
            most=sorted(points, key=lambda p: -p["count"]), drawn=json.dumps(drawn, ensure_ascii=False, separators=(",", ":")),
        )

    def _finished(self, view: ProjectView, asked: Mapping[str, str]) -> tuple[int, str]:
        t = view.t
        found = ended(view.reader, view.best)
        chosen = choose(found, asked)
        done = [(kind, n) for _, kind, meaning, n in chosen["kinds"] if meaning == "done"]
        title = t("finished_title", sum(n for _, n in done), what=t.join(view.kind_count(k, n) for k, n in done[:3])) if done else t("finished_none")
        return 200, self._render("finished.html", t, view=view, tab=FINISHED_PAGE, title=title,
                                 lead=t("finished_lead") if found else t("finished_none_lead"), chosen=chosen)

    def _documents(self, view: ProjectView) -> tuple[int, str]:
        t = view.t
        missing = not view.adapter.pages
        return 200, self._render(
            "documents.html", t, view=view, tab=DOCUMENTS_PAGE, documents=view.documents(), missing=missing,
            title=t("bad_adapter") if view.adapter_error else t("no_adapter") if missing else t("documents"),
            lead=t("no_adapter_lead") if missing else t("documents_lead"), detail=view.adapter_error,
        )

    def document(self, project: str, path: str, language: Language, only: str | None = None) -> tuple[int, str]:
        view = self.view(project, language)
        address = view.address_of(path)
        if address is None:
            raise NotFoundError(path)
        text = view.snapshot.text(path) or ""
        law = any(w["path"] == path for w in view.laws)
        html, _ = view.markdown.render(text, path, law=law)
        if law:
            return 200, self._render("constitution.html", language, view=view, tab="constitution", title=view.document_title(path),
                                     lead=language("law_lead"), at=view.history.touched.get(path), path=path, parts=[], html=html,
                                     pointing=view.pointing_to(path, only), text_language=guess_language(text))
        return 200, self._render("document.html", language, view=view, tab=DOCUMENTS_PAGE, title=view.document_title(path),
                                 pointing=view.pointing_to(path, only), html=html, at=view.history.touched.get(path), text_language=guess_language(text))

    def item(self, project: str, artifact_id: str, language: Language, only: str | None = None) -> tuple[int, str]:
        view = self.view(project, language)
        record = view.reader.artifact(artifact_id)
        if record is None:
            raise NotFoundError(artifact_id)
        record = view.best(record)
        html, _ = view.markdown.render(record.body, record.path)
        rows = view.reader.rows_inside(record)
        progress = None
        if rows:
            progress = {"kind": "progress", "records": rows, "total": len(rows), "counts": view.reader.counts(rows), "empty": False}
        told = view.reader.changes(reversed(view.history.by_artifact.get(artifact_id, [])))
        return 200, self._render(
            "item.html", language, view=view, tab=None, pointing=view.pointing_to(artifact_id, only), title=view.title(record), record=record, html=html,
            progress=progress, rows=rows, facts=view.facts(record, [n for n in view.adapter.fields if n != "status"]),
            path=list(reversed(view.reader.path_of(artifact_id))), told=told, text_language=guess_language(record.body),
        )

    def sign_in(self, language: Language, *, account: str | None, next_page: str, error: str | None = None,
                notice: str | None = None) -> str:
        """The page to enter. ``account`` is the address that starts the sign-in with an account."""

        return self._render("signin.html", language, title=language("signin"), lead=language("signin_lead"),
                            account=account, next_page=next_page, error=error and language(f"e_{error}"),
                            notice=notice and language(notice))

    def message(self, key: str, language: Language, status: int) -> tuple[int, str]:
        return status, self._render("message.html", language, title=language(key), lead=language(f"{key}_lead"), detail=None)


def now() -> datetime:
    return datetime.now(timezone.utc)
