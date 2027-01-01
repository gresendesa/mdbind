"""Dulwich-backed implementation of the :class:`GitRepository` port.

Works on bare repositories: no working tree is ever read or written. Ref
updates use dulwich's lock-file compare-and-swap (``set_if_equals``), which is
atomic across processes. Lock contention raises ``FileLocked`` in dulwich; this
adapter retries until a deadline and then raises :class:`RefLockedError`.
"""

from __future__ import annotations

import hashlib
import re
import stat
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Callable, Sequence

from dulwich.errors import NotTreeError
from dulwich.file import FileLocked
from dulwich.objects import Blob as DulwichBlob
from dulwich.objects import Commit, ShaFile, Tree
from dulwich.object_store import commit_tree_changes, iter_tree_contents, tree_lookup_path
from dulwich.repo import Repo

from .git import (
    Blob,
    CommitMutation,
    HistoryEntry,
    NotFoundError,
    Ref,
    RefConflictError,
    RefLockedError,
    RefUpdate,
    Signature,
    TreeEntry,
    format_message,
    parse_trailers,
)

_FILE_MODE = 0o100644
_TREE_MODE = 0o040000
_KEPT_FOLDERS = 16
_REVISION = re.compile(r"([A-Za-z0-9_][A-Za-z0-9._/-]{0,199})((?:~\d{0,9}){0,20})")


def _parse_identity(raw: bytes) -> Signature:
    text = raw.decode("utf-8", "replace")
    name, _, rest = text.partition(" <")
    return Signature(name.strip() or "unknown", rest.rstrip(">").strip())


class _SafeObjectStore:
    """Object store proxy whose ``add_object`` tolerates concurrent identical writes.

    Git objects are content-addressed: when two writers store the same object at
    the same time, dulwich raises ``FileLocked`` for the loser. The object is
    then either already present or about to be, so waiting is always correct.
    """

    def __init__(self, store, timeout: float) -> None:
        self._store = store
        self._timeout = timeout

    def add_object(self, obj) -> None:
        deadline = time.monotonic() + self._timeout
        delay = 0.001
        while True:
            if obj.id in self._store:
                return
            try:
                self._store.add_object(obj)
                return
            except FileLocked as exc:
                if time.monotonic() >= deadline:
                    raise RefLockedError(f"object {obj.id.decode()} stayed locked") from exc
                time.sleep(delay)
                delay = min(delay * 2, 0.05)

    def __getitem__(self, key):
        return self._store[key]

    def __contains__(self, key) -> bool:
        return key in self._store

    def __getattr__(self, name):
        return getattr(self._store, name)


class DulwichGitRepository:
    """Bare Git repository accessed only through dulwich APIs."""

    def __init__(
        self,
        path: str | Path,
        *,
        lock_timeout: float = 10.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._path = Path(path)
        try:
            self._repo = Repo(str(self._path))
        except Exception as exc:  # dulwich raises NotGitRepository
            raise NotFoundError(f"not a git repository: {self._path}") from exc
        if not self._repo.bare:
            raise NotFoundError(f"memory repositories must be bare: {self._path}")
        self._lock_timeout = lock_timeout
        self._folders: OrderedDict[bytes, dict[bytes, tuple[int, bytes]]] = OrderedDict()
        self._folders_lock = threading.Lock()
        self._clock = clock

    @classmethod
    def init_bare(cls, path: str | Path, **kwargs) -> "DulwichGitRepository":
        target = Path(path)
        target.mkdir(parents=True, exist_ok=False)
        Repo.init_bare(str(target), default_branch=b"main")
        return cls(target, **kwargs)

    @property
    def root(self) -> Path:
        return self._path

    # -- reads ---------------------------------------------------------------

    def list_refs(self) -> Sequence[Ref]:
        refs = []
        for name, sha in sorted(self._repo.refs.as_dict().items()):
            if name == b"HEAD":
                continue
            refs.append(Ref(name.decode(), sha.decode()))
        return refs

    def resolve_commit(self, ref: str) -> str:
        key = ref.encode()
        candidates = [key] if key.startswith(b"refs/") else [b"refs/heads/" + key, key]
        for candidate in candidates:
            try:
                return self._repo.refs[candidate].decode()
            except KeyError:
                continue
        if len(ref) == 40:
            try:
                obj = self._repo.object_store[key]
            except KeyError:
                obj = None
            if isinstance(obj, Commit):
                return ref
        raise NotFoundError(f"unknown ref or commit: {ref}")

    def resolve_revision(self, revision: str) -> str:
        """``resolve_commit`` for reads: also ``REF~N`` (N parents back) and short commits, as Git."""

        match = _REVISION.fullmatch(revision)
        if not match:
            raise NotFoundError(f"not a valid commit or ref: {revision[:100]!r}")
        base, steps = match[1], sum(int(n or 1) for n in re.findall(r"~(\d*)", match[2]))
        try:
            commit = self.resolve_commit(base)
        except NotFoundError:
            commit = self._short_commit(base)
        for back in range(steps):
            parents = self._commit(commit).parents
            if not parents:
                raise NotFoundError(f"unknown commit: {revision}: {base} has only {back} earlier commit(s)")
            commit = parents[0].decode()
        return self._commit(commit).id.decode()

    def _short_commit(self, prefix: str) -> str:
        if not re.fullmatch(r"[0-9a-fA-F]{4,39}", prefix):
            raise NotFoundError(f"unknown ref or commit: {prefix}")
        store = self._repo.object_store
        found = [sha for sha in store.iter_prefix(prefix.lower().encode()) if isinstance(store[sha], Commit)]
        if len(found) != 1:
            raise NotFoundError(f"{'ambiguous' if found else 'unknown'} short commit: {prefix}")
        return found[0].decode()

    def head(self, ref_name: str) -> str | None:
        """Current commit of ``ref_name`` or ``None`` when the ref is absent."""

        try:
            return self._repo.refs[ref_name.encode()].decode()
        except KeyError:
            return None

    def _commit(self, commit_sha: str) -> Commit:
        try:
            obj = self._repo.object_store[commit_sha.encode()]
        except KeyError as exc:
            raise NotFoundError(f"unknown commit: {commit_sha}") from exc
        if not isinstance(obj, Commit):
            raise NotFoundError(f"not a commit: {commit_sha}")
        return obj

    def list_tree(self, commit_sha: str, path: str = "") -> Sequence[TreeEntry]:
        """All files below ``path`` (recursive), sorted by path."""

        tree_id = self._commit(commit_sha).tree
        prefix = path.strip("/")
        if prefix:
            try:
                mode, tree_id = tree_lookup_path(
                    self._repo.object_store.__getitem__, tree_id, prefix.encode()
                )
            except (KeyError, NotTreeError):
                return []
            if mode != _TREE_MODE:
                return []
        entries = []
        for entry in iter_tree_contents(self._repo.object_store, tree_id):
            rel = entry.path.decode()
            full = f"{prefix}/{rel}" if prefix else rel
            entries.append(TreeEntry(full, entry.sha.decode(), "blob"))
        return sorted(entries, key=lambda e: e.path)

    def read_blob(self, commit_sha: str, path: str) -> Blob:
        tree_id = self._commit(commit_sha).tree
        sha = tree_id
        try:
            for name in filter(None, path.split("/")):
                _mode, sha = self._entries(sha)[name.encode()]
        except (KeyError, NotTreeError) as exc:
            raise NotFoundError(f"path not found at {commit_sha[:12]}: {path}") from exc
        obj = self._repo.object_store[sha]
        if not isinstance(obj, DulwichBlob):
            raise NotFoundError(f"not a file at {commit_sha[:12]}: {path}")
        return Blob(sha.decode(), obj.data)

    def read_files(self, commit_sha: str) -> dict[str, bytes]:
        """Content of every file, reading each tree and blob only once."""

        store = self._repo.object_store
        entries = iter_tree_contents(store, self._commit(commit_sha).tree)
        found = {e.path.decode(): store[e.sha] for e in entries}
        for path, obj in found.items():
            if not isinstance(obj, DulwichBlob):
                raise NotFoundError(f"not a file at {commit_sha[:12]}: {path}")
        return {path: found[path].data for path in sorted(found)}

    def file_reader(self, commit_sha: str) -> Callable[[str], bytes]:
        """Function that reads files of one commit; the tree is read only once."""

        store = self._repo.object_store
        entries = {e.path.decode(): e.sha for e in iter_tree_contents(store, self._commit(commit_sha).tree)}

        def read(path: str) -> bytes:
            obj = store[entries[path]] if path in entries else None
            if not isinstance(obj, DulwichBlob):
                raise NotFoundError(f"not a file at {commit_sha[:12]}: {path}")
            return obj.data

        return read

    def history(
        self, ref_or_commit: str, path: str | None = None, limit: int | None = None
    ) -> Sequence[HistoryEntry]:
        start = self.resolve_commit(ref_or_commit)
        paths = [path.strip("/").encode()] if path else None
        walker = self._repo.get_walker(include=[start.encode()], paths=paths, max_entries=limit)
        return [self._history_entry(item.commit) for item in walker]

    @staticmethod
    def _history_entry(commit: Commit) -> HistoryEntry:
        message = commit.message.decode("utf-8", "replace")
        return HistoryEntry(
            commit_sha=commit.id.decode(),
            parents=tuple(p.decode() for p in commit.parents),
            author=_parse_identity(commit.author),
            timestamp=commit.author_time,
            message=message,
            trailers=parse_trailers(message),
        )

    def commits_since(self, commit_sha: str, known: str | None) -> Sequence[HistoryEntry]:
        """Commits reachable from ``commit_sha``, walking parents and stopping at ``known``.

        Follows parent links instead of dates, so commits with equal or skewed
        timestamps are never skipped.
        """

        entries, seen, stack = [], {known}, [commit_sha]
        while stack:
            sha = stack.pop()
            if sha in seen:
                continue
            seen.add(sha)
            entry = self._history_entry(self._commit(sha))
            entries.append(entry)
            stack.extend(entry.parents)
        return entries

    def is_ancestor(self, commit_sha: str, descendant: str) -> bool:
        """True when ``commit_sha`` is ``descendant`` or part of its history."""

        if commit_sha.encode() not in self._repo.object_store:
            return False
        seen, stack = set(), [descendant]
        while stack:
            sha = stack.pop()
            if sha == commit_sha:
                return True
            if sha not in seen:
                seen.add(sha)
                stack.extend(p.decode() for p in self._commit(sha).parents)
        return False

    def check_history(self, commit_sha: str) -> int:
        """Read every object of the history of a commit; return the number of commits.

        ``ValueError`` when one is missing, damaged, or is not what its name says.
        """

        commits, seen, stack = 0, set(), [(commit_sha.encode(), Commit)]
        while stack:
            sha, kind = stack.pop()
            if sha in seen:
                continue
            seen.add(sha)
            try:
                number, raw = self._repo.object_store.get_raw(sha)
                header = b"%s %d\0" % (kind.type_name, len(raw))
                if number != kind.type_num or hashlib.sha1(header + raw).hexdigest().encode() != sha:
                    raise ValueError("its content is another")
                obj = ShaFile.from_raw_string(number, raw)
                if isinstance(obj, Commit):
                    commits += 1
                    stack.append((obj.tree, Tree))
                    stack.extend((parent, Commit) for parent in obj.parents)
                elif isinstance(obj, Tree):
                    for item in obj.iteritems():
                        if item.mode != 0o160000:  # a submodule is in another repository
                            stack.append((item.sha, Tree if stat.S_ISDIR(item.mode) else DulwichBlob))
            except KeyError as exc:
                raise ValueError(f"object {sha.decode()} is missing") from exc
            except Exception as exc:  # zlib, format, and disk errors: all mean that it cannot be read
                raise ValueError(f"object {sha.decode()} is damaged: {exc}") from exc
        return commits

    # -- transport (used by mdbind.platform.remote) ---------------------------

    @property
    def pack_data(self):
        """Pack generator in the form dulwich clients expect."""

        return self._repo.generate_pack_data

    def fetch_from(self, client, path: str, determine_wants) -> None:
        """Store the objects chosen by ``determine_wants``; moves no ref."""

        client.fetch(path.encode(), self._repo, determine_wants=determine_wants)

    def check_portable(self, commit_sha: str) -> int:
        """Refuse history whose files cannot be stored safely; return the number of commits.

        For content received from a remote: a tree entry such as ``..`` would
        let a checkout write outside its directory.
        """

        commits, seen = self.commits_since(commit_sha, None), set()
        for entry in commits:
            self._check_portable_tree(entry.commit_sha, seen)
        return len(commits)

    def check_portable_tree(self, commit_sha: str) -> None:
        """Refuse a single commit whose files cannot be stored safely (``ValueError``)."""

        self._check_portable_tree(commit_sha, set())

    def _check_portable_tree(self, commit_sha: str, seen: set[bytes]) -> None:
        stack = [self._commit(commit_sha).tree]
        while stack:
            tree_id = stack.pop()
            if tree_id in seen:
                continue
            seen.add(tree_id)
            for item in self._repo.object_store[tree_id].iteritems():
                try:
                    name = item.path.decode("utf-8")
                except UnicodeDecodeError:
                    name = ""
                if name.lower() in ("", ".", "..", ".git") or "/" in name or "\0" in name:
                    raise ValueError(f"commit {commit_sha[:12]} has an unsafe file name: {item.path!r}")
                if item.mode == _TREE_MODE:
                    stack.append(item.sha)
                elif item.mode == 0o160000:
                    raise ValueError(f"'{name}' is a Git submodule; a memory holds only files")

    # -- writes --------------------------------------------------------------

    def create_commit(self, mutation: CommitMutation) -> str:
        """Store blobs, trees, and the commit; never moves any ref."""

        store = _SafeObjectStore(self._repo.object_store, self._lock_timeout)
        if mutation.parent_commit is None:
            base_tree: Tree | bytes = Tree()
            parents: list[bytes] = []
        else:
            base_tree = self._commit(mutation.parent_commit).tree
            parents = [mutation.parent_commit.encode()]
        changes = []
        for path, data in sorted(mutation.files.items()):
            clean = path.strip("/")
            if not clean or clean.startswith("../") or "/../" in clean:
                raise ValueError(f"invalid repository path: {path!r}")
            if data is None:
                changes.append((clean.encode(), None, None))
                continue
            blob = DulwichBlob.from_string(data)
            store.add_object(blob)
            changes.append((clean.encode(), _FILE_MODE, blob.id))
        if isinstance(base_tree, Tree):
            store.add_object(base_tree)
        tree_id = commit_tree_changes(store, base_tree, changes)
        commit = Commit()
        commit.tree = tree_id
        commit.parents = parents
        identity = mutation.author.git_identity.encode()
        commit.author = commit.committer = identity
        when = int(mutation.timestamp if mutation.timestamp is not None else self._clock())
        commit.author_time = commit.commit_time = when
        commit.author_timezone = commit.commit_timezone = 0
        commit.encoding = b"UTF-8"
        commit.message = format_message(mutation.message, mutation.trailers).encode()
        store.add_object(commit)
        return commit.id.decode()

    def compare_and_swap_ref(
        self, ref_name: str, expected: str | None, new_commit: str
    ) -> RefUpdate:
        """Move ``ref_name`` to ``new_commit`` only if it still points at ``expected``.

        ``expected=None`` means the ref must not exist yet.
        """

        new_obj = self._commit(new_commit)
        name = ref_name.encode()
        deadline = time.monotonic() + self._lock_timeout
        delay = 0.001
        while True:
            try:
                if expected is None:
                    ok = self._repo.refs.add_if_new(name, new_commit.encode())
                else:
                    ok = self._repo.refs.set_if_equals(name, expected.encode(), new_commit.encode())
                break
            except FileLocked as exc:
                if time.monotonic() >= deadline:
                    raise RefLockedError(
                        f"ref '{ref_name}' stayed locked for {self._lock_timeout}s"
                    ) from exc
                time.sleep(delay)
                delay = min(delay * 2, 0.05)
        if not ok:
            raise RefConflictError(ref_name, expected, self.head(ref_name))
        return RefUpdate(
            ref_name=ref_name,
            previous_commit=expected,
            new_commit=new_commit,
            changed_paths=self._changed_paths(expected, new_obj),
        )

    def changed_paths(self, previous: str | None, commit_sha: str) -> tuple[str, ...]:
        """Sorted paths that differ between two commits."""

        return self._changed_paths(previous, self._commit(commit_sha))

    def _changed_paths(self, previous: str | None, new: Commit) -> tuple[str, ...]:
        paths: set[str] = set()
        self._compare(self._commit(previous).tree if previous else None, new.tree, b"", paths)
        return tuple(sorted(paths))

    def _entries(self, tree_id: bytes) -> dict[bytes, tuple[int, bytes]]:
        """``name -> (mode, id)`` of one folder. The last ones are kept: neighbor commits share most of them."""

        with self._folders_lock:
            found = self._folders.get(tree_id)
            if found is not None:
                self._folders.move_to_end(tree_id)
                return found
        tree = self._repo.object_store[tree_id]
        if not isinstance(tree, Tree):
            raise NotTreeError(tree_id)
        found = {e.path: (e.mode, e.sha) for e in tree.iteritems()}
        with self._folders_lock:
            self._folders[tree_id] = found
            while len(self._folders) > _KEPT_FOLDERS:
                self._folders.popitem(last=False)
        return found

    def _compare(self, old: bytes | None, new: bytes | None, prefix: bytes, paths: set[str]) -> None:
        """Add to ``paths`` the files that differ between two folders."""

        if old == new:
            return
        before = self._entries(old) if old else {}
        after = self._entries(new) if new else {}
        for name in {name for name, _ in before.items() ^ after.items()}:
            sides = before.get(name), after.get(name)
            folders = [side[1] if side and stat.S_ISDIR(side[0]) else None for side in sides]
            if any(side and not folder for side, folder in zip(sides, folders)):
                paths.add((prefix + name).decode())
            if any(folders):
                self._compare(folders[0], folders[1], prefix + name + b"/", paths)
