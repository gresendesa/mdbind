"""Free changes to the files of a memory (B-086, DEC-027).

What an agent can do in the folder of a local memory, it can do here: create folders, and create,
edit, move, and delete files. The changes of one command apply in order over the files at head, and
enter in one commit or not at all.

Nothing is overwritten silently: replacing or deleting content needs ``base_commit``, the version that
the caller read, and fails with a conflict when the file is another one now. An edit names the text
that it replaces, which is the same protection.

Three things are not free. ``.mdb/`` belongs to the server, except the layout and the description of the
dashboard, which must be valid. The articles of the constitution that never change stay as they are. Its
other rules that need a process, and the laws, ask who approved the change. A law and what programs read, such as the
format of the IDs in the layout, change together.
"""

from __future__ import annotations

import base64
import binascii
import difflib
from typing import Any, Callable, Mapping, Sequence

import yaml

from mdbind.constitution import hidden, is_law, protected_changes
from mdbind.law_agreement import LAWS_FOLDER, disagreements

from .commands import SectionConflict
from .dashboard_adapter import ADAPTER_PATH, CONSTITUTION_PATH, check_adapter
from .identity import artifact_file_pattern
from .schema import FILE_ACTIONS, InvalidRequest
from .store import ID_COUNTERS_PATH, LAYOUT_PATH, check_layout

FOLDER_FILE = ".gitkeep"  # Git keeps no empty folder; the templates use the same name
WHOLE_FILE = "(file)"
MAX_CONFLICT_CHARS = 20_000
MAX_EDITED_CHARS = 4 * 1024 * 1024  # an edit repeated many times cannot make a file larger than this


class ApprovalRequired(Exception):
    """The constitution says that this change needs the approval of a person."""


class FilesChanged(Exception):
    def __init__(self, conflicts: list[SectionConflict]) -> None:
        super().__init__("conflict")
        self.conflicts = conflicts


def _is_git_name(name: str) -> bool:
    """A name that Git, in some system, takes as ``.git`` or as a file that commands it."""

    name = name.lower().split(":")[0].rstrip(". ")
    return name in (".git", "git~1", ".gitmodules")


def check_path(path: str) -> str:
    """A path inside the memory, in the only form that is accepted."""

    parts = path.split("/")
    if not path.isprintable() or "\\" in path or any(
        p in ("", ".", "..") or _is_git_name(p) or p != p.strip() or len(p.encode()) > 255 for p in parts
    ):
        raise InvalidRequest(f"invalid path {path[:200]!r}: use a path inside the memory, such as 'docs/plan.md'")
    if parts[0].lower() == ".mdb" and path not in (LAYOUT_PATH, ADAPTER_PATH):
        raise InvalidRequest(f"'{path[:200]}' belongs to the server; in .mdb/ only {LAYOUT_PATH} and {ADAPTER_PATH} can be changed")
    return path


def _content(change: Mapping[str, Any]) -> bytes:
    try:
        if change.get("encoding") == "base64":
            return base64.b64decode(change["content"], validate=True)
        return change["content"].encode("utf-8")
    except (binascii.Error, ValueError) as exc:
        raise InvalidRequest(f"{change['path']}: the content cannot be read as {change.get('encoding', 'utf-8')}") from exc


def _text(data: bytes | None) -> str:
    if data is None:
        return ""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return f"(binary file, {len(data)} bytes)"
    return text if len(text) <= MAX_CONFLICT_CHARS else text[:MAX_CONFLICT_CHARS] + "\n(cut: read the file again)"


class _Changes:
    def __init__(self, head: Mapping[str, bytes], read_base: Callable[[str], bytes | None] | None) -> None:
        self.head = head
        self.now = dict(head)
        self.read_base = read_base
        self.conflicts: dict[str, SectionConflict] = {}

    # -- protection of what others wrote ------------------------------------------------------------

    def _same_as_read(self, path: str) -> bool:
        """Record a conflict when ``path`` is not what the caller read. Files made by this command are free."""

        if self.read_base is None or path not in self.head or self.now.get(path) is not self.head[path]:
            return True
        base, current = self.read_base(path), self.head[path]
        if base == current:
            return True
        old, new = _text(base), _text(current)
        diff = "".join(difflib.unified_diff(old.splitlines(True)[:4000], new.splitlines(True)[:4000], f"base/{path}", f"current/{path}"))
        self.conflicts[path] = SectionConflict(path, WHOLE_FILE, old, new, diff[:MAX_CONFLICT_CHARS])
        return False

    def _must_have_read(self, path: str, what: str) -> None:
        if self.read_base is None and path in self.head and self.now.get(path) is self.head[path]:
            raise InvalidRequest(f"{path}: to {what} a file that exists, read it and pass 'base_commit' (data.commit of file.get)")

    def _found(self, change: Mapping[str, Any]) -> list[str]:
        """The files of a change that may name a file or a folder."""

        path = change["path"]
        if path in self.now:
            return [path]
        inside = [p for p in self.now if p.startswith(path + "/")]
        if not inside:
            raise InvalidRequest(f"{path}: there is no such file or folder")
        if not change.get("folder"):
            raise InvalidRequest(f"{path} is a folder with {len(inside)} file(s); pass 'folder': true to change all of them")
        for item in inside:
            check_path(item)
        return inside

    # -- actions ----------------------------------------------------------------------------------------

    def write(self, change: Mapping[str, Any]) -> None:
        path = change["path"]
        self._must_have_read(path, "replace")
        if self._same_as_read(path):
            self.now[path] = _content(change)

    def edit(self, change: Mapping[str, Any]) -> None:
        path, old, new = change["path"], change["old_text"], change["new_text"]
        if path not in self.now:
            raise InvalidRequest(f"{path}: there is no such file")
        try:
            text = self.now[path].decode("utf-8")
            new.encode("utf-8")
        except UnicodeError as exc:
            raise InvalidRequest(f"{path}: only UTF-8 text can be edited; write the whole file instead") from exc
        times = text.count(old)
        if times == 0 and not self._same_as_read(path):
            return
        if times == 0:
            raise InvalidRequest(f"{path}: 'old_text' was not found; it must be exactly as in the file, with spaces and line breaks")
        if times > 1 and not change.get("replace_all"):
            raise InvalidRequest(f"{path}: 'old_text' was found {times} times; give more text around it, or pass 'replace_all': true")
        size = len(text) + times * (len(new) - len(old))
        if size > MAX_EDITED_CHARS and size > len(text):
            raise InvalidRequest(f"{path}: the file would have {size:,} characters; the limit of an edit is {MAX_EDITED_CHARS:,}")
        self.now[path] = text.replace(old, new).encode("utf-8")

    def move(self, change: Mapping[str, Any]) -> None:
        source, target = change["path"], check_path(change["to"])
        if target == source or target.startswith(source + "/"):
            raise InvalidRequest(f"{source}: cannot be moved to {target}")
        for path in self._found(change):
            new = target + path[len(source):]
            if new in self.now:
                raise InvalidRequest(f"{new} already exists; delete it first, or choose another name")
            if self._same_as_read(path):
                self.now[new] = self.now.pop(path)

    def delete(self, change: Mapping[str, Any]) -> None:
        for path in self._found(change):
            self._must_have_read(path, "delete")
            if self._same_as_read(path):
                del self.now[path]

    def create_folder(self, change: Mapping[str, Any]) -> None:
        path = change["path"]
        if path in self.now or any(p.startswith(path + "/") for p in self.now):
            raise InvalidRequest(f"{path} already exists")
        self.now[f"{path}/{FOLDER_FILE}"] = b""


def _check_names(now: Mapping[str, bytes], added: set[str]) -> None:
    """A name is a file or a folder, not both; and two names that differ only in case collide in some systems."""

    files, folded = set(now), {}
    for path in now:
        folded.setdefault(path.casefold(), []).append(path)
    for path in added:
        parts = path.split("/")
        for n in range(1, len(parts)):
            if (parent := "/".join(parts[:n])) in files:
                raise InvalidRequest(f"{path}: {parent} is a file, not a folder")
        if any(p.startswith(path + "/") for p in files):
            raise InvalidRequest(f"{path} is a folder")
        if len(folded[path.casefold()]) > 1:
            raise InvalidRequest(f"{path}: there is another file whose name differs only in capital letters")


def _check_server_files(now: Mapping[str, bytes], changed: set[str]) -> None:
    if LAYOUT_PATH in changed:
        if LAYOUT_PATH not in now:
            raise InvalidRequest(f"{LAYOUT_PATH} cannot be deleted: without it the server does not find the records")
        try:
            problems = check_layout(yaml.safe_load(now[LAYOUT_PATH]))
        except (yaml.YAMLError, ValueError, RecursionError) as exc:
            problems = [f"it is not valid YAML: {exc}"]
        if problems:
            raise InvalidRequest(f"{LAYOUT_PATH}: {'; '.join(problems)[:1000]}")
    if ADAPTER_PATH in changed and ADAPTER_PATH in now and (problems := check_adapter(now[ADAPTER_PATH])):
        raise InvalidRequest(f"{ADAPTER_PATH}: {'; '.join(problems)[:1000]}")


def _check_hidden(path: str, before: str, after: str) -> None:
    """A person approves what they see: a rule has no character that only an agent reads."""

    if hidden(after) and not hidden(before):
        raise InvalidRequest(f"{path}: the new text has characters that nobody can see; write it without them")


def _check_constitution(head: Mapping[str, bytes], now: Mapping[str, bytes], approved_by: str | None) -> bool:
    """Whether the change needed an approval. Refuses what never changes."""

    before, after = head.get(CONSTITUTION_PATH), now.get(CONSTITUTION_PATH)
    if before is None or before == after:
        return False
    old, new = before.decode("utf-8", "replace"), (after or b"").decode("utf-8", "replace")
    _check_hidden(CONSTITUTION_PATH, old, new)
    never, process = protected_changes(old, new)
    if never:
        raise InvalidRequest(
            f"{CONSTITUTION_PATH}: {', '.join(never)[:500]} never changes, by the rule of the constitution itself; nothing was written")
    if process and not approved_by:
        raise ApprovalRequired(
            f"{CONSTITUTION_PATH}: {', '.join(process)[:500]} changes only by the process of the constitution. Follow it, show the new text "
            "to the person who may approve it, and after an explicit yes pass the name in 'approved_by'")
    return bool(process)


def _check_laws(head: Mapping[str, bytes], now: Mapping[str, bytes], changed: set[str], approved_by: str | None) -> bool:
    """Whether the change of the laws needed an approval. A law always does, with any constitution (DEC-028)."""

    touched = []
    for path in sorted(p for p in changed if p.startswith(LAWS_FOLDER)):
        before, after = (files.get(path, b"").decode("utf-8", "replace") for files in (head, now))
        if is_law(before) or is_law(after):
            _check_hidden(path, before, after)
        if not is_law(before):
            touched += [f"{path} (new law)"] if is_law(after) else []
            continue
        never, process = protected_changes(before, after)
        if never:
            raise InvalidRequest(f"{path}: {', '.join(never)[:500]} never changes, by the rule of the law itself; nothing was written")
        touched += [f"{path}: {', '.join(process)}"] if process else []
    if touched and not approved_by:
        raise ApprovalRequired(
            f"{'; '.join(touched)[:500]}: a law changes only with the approval of the person who decides. Show the new text to that person, "
            "and after an explicit yes pass the name in 'approved_by'")
    if any(p == LAYOUT_PATH or p.startswith(LAWS_FOLDER) for p in changed) and (wrong := disagreements(now) - disagreements(head)):
        raise InvalidRequest(f"{'; '.join(sorted(wrong))[:1000]}. Change both in the same call, so that the law and the practice agree")
    return bool(touched)


def _keep_numbers(head: Mapping[str, bytes], now: dict[str, bytes], removed: set[str]) -> None:
    """The number of a deleted record is never given to another one."""

    try:
        types = yaml.safe_load(head.get(LAYOUT_PATH, b"")).get("artifact_types").items()
        counters = yaml.safe_load(head.get(ID_COUNTERS_PATH, b"")) or {}
        rules = [(cfg["directory"].strip("/"), artifact_file_pattern(prefix)) for prefix, cfg in types]
    except Exception:  # noqa: BLE001 - a memory without a valid layout has no records
        return
    before = dict(counters)
    for path in removed:
        folder, _, name = path.rpartition("/")
        if any(folder == directory and pattern.fullmatch(name) for directory, pattern in rules):
            series, _, number = name.removesuffix(".md").rpartition("-")
            counters[series] = max(int(counters.get(series, 0)), int(number))
    if counters != before:
        now[ID_COUNTERS_PATH] = yaml.safe_dump(counters, sort_keys=True).encode()


def apply_changes(
    head: Mapping[str, bytes],
    changes: Sequence[Mapping[str, Any]],
    *,
    read_base: Callable[[str], bytes | None] | None = None,
    approved_by: str | None = None,
) -> tuple[dict[str, bytes | None], bool]:
    """The files to write (``None`` deletes), and whether the constitution, or a law, asked for the approval.

    ``read_base`` reads a file at the version that the caller knew; without it, nothing that exists can be
    replaced or deleted.
    """

    work = _Changes(head, read_base)
    for change in changes:
        check_path(change["path"])
        needed, accepted = FILE_ACTIONS[change["action"]]
        given = set(change) - {"action", "path"}
        if wrong := sorted((set(needed) - given) | (given - set(needed) - set(accepted))):
            raise InvalidRequest(f"{change['path']}: the action '{change['action']}' needs {list(needed) or 'only the path'}"
                                 f"{f' and accepts {list(accepted)}' if accepted else ''}; see {wrong}")
        getattr(work, change["action"])(change)
    if work.conflicts:
        raise FilesChanged([work.conflicts[path] for path in sorted(work.conflicts)])
    now = work.now
    removed, added = set(head) - set(now), set(now) - set(head)
    changed = removed | added | {p for p in head if p in now and head[p] != now[p]}
    if not changed:
        raise InvalidRequest("the files would stay as they are; there is nothing to change")
    _check_names(now, added)
    _check_server_files(now, changed)
    constitution_approved = _check_constitution(head, now, approved_by)
    approved = _check_laws(head, now, changed, approved_by) or constitution_approved
    _keep_numbers(head, now, removed)
    return {p: now.get(p) for p in {*changed, *({ID_COUNTERS_PATH} if now.get(ID_COUNTERS_PATH) != head.get(ID_COUNTERS_PATH) else ())}}, approved
