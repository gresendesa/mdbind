"""Client of the Memory Server for the ``mdb`` read commands (B-067, DEC-015).

Loaded on demand, and only with the standard library: the 1.x installation has
no HTTP library. It never imports :mod:`mdbind.platform`.

- ``.mdb/remote.yaml`` (committed, no secret) names the server and the project.
- ``~/.config/mdbind/credentials.yaml`` (mode 0600) holds one token for each
  server address (scheme, host, and port). A token is sent only to its own
  address, never after a redirect, and never over plain HTTP to another machine,
  so a repository that names another server cannot obtain it.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

CONFIG_PATH = Path(".mdb") / "remote.yaml"
MIN_SCHEMA = (1, 6)
CONNECT_SECONDS = 30  # also the longest silence accepted while reading
TOTAL_SECONDS = 120
MAX_ANSWER_BYTES = 64 * 1024 * 1024

_PROJECT = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
_TOKEN = re.compile(r"[\x21-\x7e]{1,1000}")
_HOST = re.compile(r"[A-Za-z0-9._-]+|[0-9A-Fa-f:.]+")
_URL_PATH = re.compile(r"[A-Za-z0-9._~/-]*")


class RemoteError(Exception):
    """A problem to show to the user. ``kind`` is the error type of the server, if it answered one."""

    def __init__(self, message: str, kind: str | None = None) -> None:
        super().__init__(_printable(message))
        self.kind = kind


def _printable(text: str) -> str:
    """Text that may come from a server: no control characters for the terminal, and not endless."""

    clean = "".join(c if c.isprintable() else " " for c in text)
    return clean if len(clean) <= 1000 else clean[:1000] + "..."


# -- address and project -------------------------------------------------------------------------


@dataclass(frozen=True)
class Address:
    scheme: str
    host: str  # lower case, without brackets
    port: int
    path: str = ""

    @classmethod
    def parse(cls, value: object) -> "Address":
        # The value is not repeated in the errors: it may contain a password.
        if not isinstance(value, str):
            raise RemoteError("the server address must be text: http(s)://host[:port][/path]")
        try:
            parts = urlsplit(value.strip())
            host, port = parts.hostname or "", parts.port
        except ValueError:
            raise RemoteError("invalid server address; use http(s)://host[:port][/path]") from None
        if "@" in parts.netloc:
            raise RemoteError("the server address cannot contain a user name or a password")
        if (
            parts.scheme not in ("http", "https") or not _HOST.fullmatch(host) or port == 0
            or parts.query or parts.fragment or not _URL_PATH.fullmatch(parts.path)
        ):
            raise RemoteError("invalid server address; use http(s)://host[:port][/path]")
        return cls(parts.scheme, host.lower(), port or _DEFAULT_PORT[parts.scheme], parts.path.rstrip("/"))

    @property
    def _netloc(self) -> str:
        return f"[{self.host}]" if ":" in self.host else self.host

    @property
    def origin(self) -> str:
        """Key of the token: scheme, host, and port."""

        return f"{self.scheme}://{self._netloc}:{self.port}"

    @property
    def url(self) -> str:
        port = "" if self.port == _DEFAULT_PORT[self.scheme] else f":{self.port}"
        return f"{self.scheme}://{self._netloc}{port}{self.path}"

    @property
    def is_local(self) -> bool:
        if self.host == "localhost":
            return True
        try:
            return ipaddress.ip_address(self.host).is_loopback
        except ValueError:
            return False

    @property
    def protects_tokens(self) -> bool:
        return self.scheme == "https" or self.is_local


_DEFAULT_PORT = {"http": 80, "https": 443}


@dataclass(frozen=True)
class Remote:
    address: Address
    project: str

    @classmethod
    def create(cls, url: object, project: object) -> "Remote":
        address = Address.parse(url)
        if not isinstance(project, str) or not _PROJECT.fullmatch(project):
            raise RemoteError("invalid project ID: use lowercase letters, digits, and hyphens")
        return cls(address, project)


def find_config(start: Path | None = None) -> Path | None:
    """``.mdb/remote.yaml`` of the current directory or of a parent, up to the root of the Git repository."""

    here = (start or Path.cwd()).resolve()
    top = _git_root(here) or here  # outside Git, only the current directory
    for folder in (here, *here.parents):
        if (folder / CONFIG_PATH).is_file():
            return folder / CONFIG_PATH
        if folder == top:
            return None
    return None  # pragma: no cover


def _git_root(here: Path) -> Path | None:
    return next((folder for folder in (here, *here.parents) if (folder / ".git").exists()), None)


def config_to_write() -> Path:
    here = Path.cwd().resolve()
    return find_config(here) or (_git_root(here) or here) / CONFIG_PATH


def load_config(path: Path) -> Remote:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError):
        raise RemoteError(f"cannot read {path}; run 'mdb remote add' again") from None
    if not isinstance(data, dict):
        raise RemoteError(f"{path} must have 'url' and 'project'; run 'mdb remote add' again")
    try:
        return Remote.create(data.get("url"), data.get("project"))
    except RemoteError as exc:
        raise RemoteError(f"{path}: {exc}") from None


def save_config(path: Path, remote: Remote) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# Memory Server of this repository, written by 'mdb remote add'. It holds no secret: commit it.\n"
        + yaml.safe_dump({"url": remote.address.url, "project": remote.project}, sort_keys=False),
        encoding="utf-8",
    )


# -- tokens ------------------------------------------------------------------------------------------


def credentials_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME", "")
    return (Path(base) if os.path.isabs(base) else Path.home() / ".config") / "mdbind" / "credentials.yaml"


def _read_tokens(path: Path) -> dict[str, str]:
    try:
        if os.name == "posix" and path.stat().st_mode & 0o077:
            raise RemoteError(f"other users can read {path}; run: chmod 600 {path}")
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, yaml.YAMLError):  # the original text could show a token
        raise RemoteError(f"cannot read {path}") from None
    tokens = data.get("tokens", {}) if isinstance(data, dict) else None
    if not isinstance(tokens, dict) or not all(
        isinstance(k, str) and isinstance(v, str) and _TOKEN.fullmatch(v) for k, v in tokens.items()
    ):
        raise RemoteError(f"{path} is not a valid credentials file")
    return tokens


def load_token(address: Address) -> str | None:
    return _read_tokens(credentials_path()).get(address.origin)


def check_token(token: str) -> str:
    if not _TOKEN.fullmatch(token):
        raise RemoteError("the token is empty or has invalid characters")
    return token


def save_token(address: Address, token: str) -> Path:
    path = credentials_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = path.resolve()  # keep a symbolic link, such as one to a dotfiles folder
    tokens = {**_read_tokens(path), address.origin: check_token(token)}
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".credentials-")  # mode 0600
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(yaml.safe_dump({"tokens": tokens}))
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise
    return path


# -- HTTP ------------------------------------------------------------------------------------------------


class Client:
    """Calls one server. ``token`` belongs to ``address`` and is sent only there."""

    def __init__(self, address: Address, token: str | None = None) -> None:
        self.address = address
        self.token = token

    def health(self) -> dict[str, Any]:
        """State of the server, checked: it is a Memory Server that this ``mdb`` can use."""

        data = self._json("/v1/health", with_token=False)
        if data.get("status") != "ok" or data.get("mode") not in ("local", "team"):
            raise self._not_a_server()
        _check_version(data.get("schema_version"))
        return data

    def projects(self) -> list[str]:
        data = self._envelope(self._json("/v1/projects"))
        if not isinstance(data.get("projects"), list):
            raise self._not_a_server()
        return data["projects"]

    def command(self, project: str, name: str, parameters: dict[str, Any]) -> dict[str, Any]:
        return self._envelope(self._json(f"/v1/projects/{project}/commands/{name}", body=parameters))

    def send(self, project: str, name: str, parameters: dict[str, Any]) -> dict[str, Any]:
        """A write. Returns the whole answer, which says the new commit and the files."""

        answer = self._json(f"/v1/projects/{project}/commands/{name}", body=parameters)
        self._envelope(answer)
        return answer

    def _not_a_server(self) -> RemoteError:
        return RemoteError(f"the answer of {self.address.url} is not the one of a Memory Server; check the address")

    def _envelope(self, answer: dict[str, Any]) -> dict[str, Any]:
        error, data = answer.get("error"), answer.get("data")
        if answer.get("ok") is True and isinstance(data, dict):
            return data
        if not isinstance(error, dict) or not isinstance(error.get("type"), str):
            raise self._not_a_server()
        kind, detail = error["type"], str(error.get("detail", ""))
        if kind in ("unknown_command", "invalid_request"):
            _check_version(answer.get("schema_version"))  # an old server refuses what it does not know
        if kind in ("unauthorized", "forbidden"):
            detail = f"{self.address.url} refused the access: {detail}. Run 'mdb remote add' again to give a token"
        checked = answer.get("validation")
        if kind == "validation_failed" and isinstance(checked, dict) and isinstance(checked.get("errors"), list):
            detail += ": " + "; ".join(str(e) for e in checked["errors"][:5])
        raise RemoteError(detail or kind, kind)

    def _json(self, path: str, body: dict[str, Any] | None = None, with_token: bool = True) -> dict[str, Any]:
        try:
            answer = json.loads(self._send(path, body, with_token))
        except (ValueError, RecursionError):
            raise self._not_a_server() from None
        if not isinstance(answer, dict):
            raise self._not_a_server()
        return answer

    def _send(self, path: str, body: dict[str, Any] | None, with_token: bool) -> bytes:
        import http.client
        import urllib.error
        import urllib.request

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None  # urllib then raises HTTPError

        url = self.address.url
        request = urllib.request.Request(url + path, headers={"Accept": "application/json", "User-Agent": "mdb"})
        if body is not None:
            request.data = json.dumps(body).encode()
            request.add_header("Content-Type", "application/json")
        if with_token and self.token:
            if not self.address.protects_tokens:
                raise RemoteError(f"the token is not sent over plain HTTP to another machine; use https:// for {url}")
            request.add_unredirected_header("Authorization", f"Bearer {self.token}")
        handlers: list[Any] = [NoRedirect()]
        if self.address.is_local:
            handlers.append(urllib.request.ProxyHandler({}))
        opener = urllib.request.build_opener(*handlers)
        deadline = time.monotonic() + TOTAL_SECONDS
        try:
            try:
                response = opener.open(request, timeout=CONNECT_SECONDS)
            except urllib.error.HTTPError as exc:
                if 300 <= exc.code < 400:
                    exc.close()
                    raise RemoteError(f"{url} answered with a redirect, which is refused; use the final address") from None
                response = exc  # an error of the server, with its envelope
            with response:
                return self._read(response, deadline)
        except urllib.error.URLError as exc:
            raise RemoteError(f"cannot reach the Memory Server at {url}: {exc.reason}") from None
        except TimeoutError:
            raise RemoteError(f"the Memory Server at {url} did not answer in time") from None
        except (OSError, http.client.HTTPException) as exc:
            raise RemoteError(f"the connection to {url} failed: {exc or type(exc).__name__}") from None

    def _read(self, response, deadline: float) -> bytes:
        content = bytearray()
        while chunk := response.read1(65536):
            content += chunk
            if len(content) > MAX_ANSWER_BYTES:
                raise RemoteError(f"the answer of {self.address.url} is too large")
            if time.monotonic() > deadline:
                raise TimeoutError
        return bytes(content)


def _check_version(value: object) -> None:
    match = re.fullmatch(r"(\d{1,6})\.(\d{1,6})", value) if isinstance(value, str) else None
    if not match:
        raise RemoteError("the server does not tell its command schema version; it is not a supported Memory Server")
    version = int(match[1]), int(match[2])
    if version < MIN_SCHEMA:
        raise RemoteError(f"the server is too old for this mdb (command schema {value}, "
                          f"needs {MIN_SCHEMA[0]}.{MIN_SCHEMA[1]}); update the server")
    if version[0] > MIN_SCHEMA[0]:
        raise RemoteError(f"the server is too new for this mdb (command schema {value}); update mdb")


# -- reads -------------------------------------------------------------------------------------------------


_LISTS = {
    "memory.context": ("outgoing", "incoming"),
    "memory.backlinks": ("backlinks",),
    "memory.impact": ("direct", "indirect"),
    "memory.tree": ("tree",),
    "memory.query": ("results",),
    "memory.neighbors": ("neighbors",),
    "memory.diff": ("added_sections", "removed_sections"),
}
MAX_COMPOSE_DEPTH = 1000  # maximum of the server parameter, far more than the levels that it accepts


class ServerMemory:
    """Payloads of the 1.x ``--json`` contracts, read from the server."""

    def __init__(self, remote: Remote) -> None:
        self.remote = remote
        self.client = Client(remote.address, load_token(remote.address))

    def read(self, name: str, **parameters: Any) -> dict[str, Any]:
        payload = self.client.command(self.remote.project, name, parameters)
        for key in _LISTS.get(name, ()):
            if not all(isinstance(item["uri"], str) for item in payload[key]):
                raise TypeError(key)  # the caller reports an answer that it does not understand
        return payload

    def compose(self, uri: str, depth: int | None, **parameters: Any) -> dict[str, Any]:
        if depth is not None:
            parameters["depth"] = min(max(depth, 0), MAX_COMPOSE_DEPTH)
        payload = self.read("memory.compose", uri=uri, **parameters)
        texts = (payload["uri"], payload["content"], *payload["warnings"])
        if not all(isinstance(text, str) for text in texts) or not isinstance(payload["truncated"], bool):
            raise TypeError("memory.compose")
        return payload

    def neighbors(self, uri: str, depth: int) -> dict[str, Any]:
        payload = self.read("memory.neighbors", uri=uri, depth=min(max(depth, 0), 10**6))
        return {"uri": payload["uri"], "depth": depth, "neighbors": payload["neighbors"]}

    def explain(self, source: str, target: str) -> dict[str, Any]:
        payload = self.read("memory.explain", **{"from": source, "to": target})
        return {key: payload[key] for key in ("from", "to", "paths")}

    def diff(self, since: str) -> dict[str, Any]:
        payload = self.read("memory.diff", since=since)
        keys = ("added_sections", "removed_sections", "added_edges", "removed_edges")
        return {"since": since, **{key: payload[key] for key in keys}}

    def section(self, uri: str, at: str | None = None) -> dict[str, Any]:
        """``memory.get`` with ``metadata`` as Python objects: JSON has no dates."""

        payload = self.read("memory.get", uri=uri, **({"at": at} if at else {}))
        try:
            metadata = yaml.safe_load(payload["metadata_yaml"])
        except yaml.YAMLError:
            metadata = None
        if not isinstance(metadata, dict) or not isinstance(payload["content"], str):
            raise TypeError("memory.get")
        return {**payload, "metadata": metadata}

    def context(self, uri: str) -> dict[str, Any]:
        payload = self.read("memory.context", uri=uri)
        metadata = self.section(payload["uri"], at=payload.pop("commit"))["metadata"]
        section_id = str(metadata.pop("section"))
        return {**payload, "metadata": {**metadata, "id": section_id}}


def open_memory() -> ServerMemory | None:
    """The memory of the configured server; ``None`` when there is none."""

    path = find_config()
    return ServerMemory(load_config(path)) if path else None
