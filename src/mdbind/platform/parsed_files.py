"""Reuse of parsed Markdown files between temporary checkouts (B-073).

Validation and graph reads place every commit in a new directory with a random
name, and parsed sections hold absolute paths. The sections of a file depend
only on its content, on its path inside the checkout, and on the directory that
holds the checkout (links such as ``../../x.md`` can leave it). Those three form
the key; the checkout path is replaced when an entry is reused.

Entries are stored serialized: every caller receives new objects, so changing a
result never changes the cache, and the size of the cache is known exactly.
Parse errors are never stored; the file is parsed again and fails again.
"""

from __future__ import annotations

import hashlib
import pickle
import threading
from collections import OrderedDict
from pathlib import Path

from mdbind.models import ParsedSection
from mdbind.parser import parse_file

DEFAULT_MAX_BYTES = 64 * 1024 * 1024
_ENTRY_OVERHEAD = 512  # approximate cost of the key and of the bookkeeping


def _move(value: str, old: str, new: str) -> str:
    """Replace the checkout path at the start of ``value``."""

    if value == old or value.startswith((old + "/", old + "#")):
        return new + value[len(old):]
    return value


class ParsedFileCache:
    """Thread-safe LRU of parsed files, limited by its size in bytes."""

    def __init__(self, max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        self.max_bytes = max_bytes
        self.size = 0
        self.parses = 0  # files really parsed (tests and measurements)
        self._entries: OrderedDict[bytes, tuple[str, bytes]] = OrderedDict()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._entries)

    @staticmethod
    def _key(base: str, relative: str, content_hash: str) -> bytes:
        return hashlib.sha256("\0".join((base, relative, content_hash)).encode("utf-8", "surrogateescape")).digest()

    def parse(self, root: Path, path: Path, content_hash: str) -> list[ParsedSection]:
        """Sections of ``path``, as ``parse_file`` returns them.

        ``root`` is the resolved checkout directory and ``content_hash`` the
        SHA-256 of the file.
        """

        here = str(root)
        key = self._key(str(root.parent), path.relative_to(root).as_posix(), content_hash)
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None:
                self._entries.move_to_end(key)
        if entry is not None:
            stored_root, data = entry
            sections = pickle.loads(data)  # only bytes written by this object
            for section in sections:
                section.uri = _move(section.uri, stored_root, here)
                section.file_path = _move(section.file_path, stored_root, here)
                for directive in section.directives:
                    directive.target_uri = _move(directive.target_uri, stored_root, here)
            return sections

        sections = parse_file(path)
        data = pickle.dumps(sections, pickle.HIGHEST_PROTOCOL)
        with self._lock:
            self.parses += 1
            if key not in self._entries and len(data) + _ENTRY_OVERHEAD <= self.max_bytes:
                self._entries[key] = (here, data)
                self.size += len(data) + _ENTRY_OVERHEAD
                while self.size > self.max_bytes:
                    _, (_, dropped) = self._entries.popitem(last=False)
                    self.size -= len(dropped) + _ENTRY_OVERHEAD
        return sections
