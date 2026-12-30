"""A helper process that reads what people and agents wrote (S43-T09).

A small text can take minutes to parse, and a schema can hold a regular expression or a recursion that
never ends. Python cannot stop such work inside a thread, and the whole server would wait. So this work
runs in a helper process, with limits of time and memory: at the limit the process ends, the file is
refused, and the server goes on.

The helper is not a jail: it runs the code of MdBind, never code of a memory. Both sides speak through
pipes, with ``pickle``, which is safe only because the helper is our own program.
"""

from __future__ import annotations

import atexit
import pickle
import queue
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterable

from mdbind.parser import ParseError

SECONDS = 20.0  # for one file, or for all the schemas of a tree
MEMORY_BYTES = 1024 * 1024 * 1024
HELPERS = 2
MAX_VALUES = 20_000  # of the metadata of one section, counted as they would be written
MAX_DEPTH = 40


class TooExpensive(Exception):
    """The work did not end within the limits."""


def check_size(value: Any) -> None:
    """Refuse metadata that grows when it is written: YAML aliases can repeat a value without end."""

    left = MAX_VALUES
    stack = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        left -= 1
        if left < 0 or depth > MAX_DEPTH:
            raise ValueError(f"the metadata is too large or too deep (up to {MAX_VALUES} values and {MAX_DEPTH} levels)")
        if isinstance(item, dict):
            stack.extend((child, depth + 1) for pair in item.items() for child in pair)
        elif isinstance(item, (list, tuple, set)):
            stack.extend((child, depth + 1) for child in item)


# -- the work, in the helper --------------------------------------------------------------------------


def _parse(path: str) -> bytes:
    from mdbind.parser import parse_file

    sections = parse_file(path)
    for section in sections:
        check_size(section.metadata)
        str(section.metadata)  # a number too long to be written fails here, and not in an answer
    return pickle.dumps(sections, pickle.HIGHEST_PROTOCOL)


def _schemas(sections: list[tuple[str, str, dict]], root: str) -> list[dict[str, Any]]:
    from mdbind.schema_validation import validate_section_schemas

    found = {uri: SimpleNamespace(file_path=path, metadata=metadata) for uri, path, metadata in sections}
    return validate_section_schemas(SimpleNamespace(index=SimpleNamespace(sections=found)), repo_root=Path(root), inside=Path(root))


_WORK: dict[str, Callable[..., Any]] = {"parse": _parse, "schemas": _schemas}


def _serve() -> None:
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))
    except (ImportError, ValueError, OSError):  # not on this system: the limit of time remains
        pass
    source, target = sys.stdin.buffer, sys.stdout.buffer
    sys.stdout = sys.stderr  # nothing else may write in the pipe of the answers
    while True:
        try:
            name, args = pickle.load(source)
        except EOFError:
            return
        try:
            answer = ("ok", _WORK[name](*args))
        except MemoryError:
            answer = ("expensive", "")
        except ParseError as exc:
            answer = ("parse", str(exc))
        except RecursionError:
            answer = ("error", "it has too many levels")
        except Exception as exc:  # noqa: BLE001 - any fault of the content is told to who wrote it
            answer = ("error", str(exc)[:2000])
        pickle.dump(answer, target)
        target.flush()


# -- the side of the server ---------------------------------------------------------------------------


class _Helper:
    def __init__(self) -> None:
        self.process: subprocess.Popen | None = None

    def _send(self, message: bytes) -> None:
        if self.process is None or self.process.poll() is not None:
            self.close()
            self.process = subprocess.Popen(
                [sys.executable, "-c", "from mdbind.platform.sandbox import _serve; _serve()"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            )
        self.process.stdin.write(message)
        self.process.stdin.flush()

    def run(self, name: str, args: tuple, seconds: float) -> Any:
        message = pickle.dumps((name, args), pickle.HIGHEST_PROTOCOL)
        try:
            self._send(message)
        except OSError:  # it ended between two uses
            self.close()
            self._send(message)
        process = self.process
        timer = threading.Timer(seconds, process.kill)
        timer.daemon = True
        timer.start()
        try:
            state, value = pickle.load(process.stdout)
        except (EOFError, OSError, pickle.UnpicklingError) as exc:  # the limit of time or of memory ended it
            self.close()
            raise TooExpensive(name) from exc
        finally:
            timer.cancel()
        if state == "expensive":
            self.close()
            raise TooExpensive(name)
        if state == "parse":
            raise ParseError(value)
        if state == "error":
            raise ValueError(value)
        return value

    def close(self) -> None:
        process, self.process = self.process, None
        if process is not None:
            process.kill()
            for pipe in (process.stdin, process.stdout):
                try:
                    pipe.close()
                except OSError:
                    pass
            process.wait()


_all = [_Helper() for _ in range(HELPERS)]
_free: "queue.LifoQueue[_Helper]" = queue.LifoQueue()
for _helper in _all:
    _free.put(_helper)


@atexit.register
def _close() -> None:
    for helper in _all:
        helper.close()


def _run(name: str, *args: Any) -> Any:
    helper = _free.get()
    try:
        return helper.run(name, args, SECONDS)
    finally:
        _free.put(helper)


def parse(path: Path) -> bytes:
    """The serialized sections of a file. Raises ``ParseError`` for whatever is wrong in it."""

    try:
        return _run("parse", str(path))
    except TooExpensive as exc:
        raise ParseError(f"{path}: the text is too complex to read (limit {SECONDS:g} s); split the file or simplify it") from exc
    except ValueError as exc:  # such as an impossible date, or a file that is not text
        raise ParseError(f"{path}: {exc}") from exc


def check_schemas(sections: Iterable[Any], root: Path) -> list[dict[str, Any]]:
    """Errors of the metadata against the schemas of the memory, never of another place."""

    wanted = [(s.uri, s.file_path, s.metadata) for s in sections if s.metadata.get("schema")]
    if not wanted:
        return []
    try:
        return _run("schemas", wanted, str(root))
    except (TooExpensive, ParseError, ValueError) as exc:
        why = f"they take more than {SECONDS:g} s" if isinstance(exc, TooExpensive) else str(exc)
        return [{"type": "schema_too_complex", "uri": "", "detail": f"the schemas of the memory cannot be checked: {why}"}]
