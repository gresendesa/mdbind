"""Remote Git repository of a project memory (B-076, DEC-012, DEC-013).

This module holds the configuration, the credentials and one push. Scheduling
is in :mod:`mdbind.platform.remote_sync`.

- The configuration lives in ``<data>/remotes/<project>.json``, never in the
  memory. It stores a *reference* to the credential (path of an SSH key or of a
  token file, or name of an environment variable), never the secret.
- Only the operator of the server machine changes it (``mdb serve remote``).
- A push only adds commits. Dulwich does not check this itself, so
  :func:`push` refuses unless the remote head is an ancestor of ours; the
  remote rejects the update if its branch moves after that check.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import stat
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit

from .git import NotFoundError
from .git_dulwich import DulwichGitRepository
from .store import MAIN_REF, MemoryStore, validate_project_id

CONNECT_TIMEOUT = 10.0
READ_TIMEOUT = 60.0

_USER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")
_HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]*")
_SCP = re.compile(r"(?:(?P<user>[^@/:]+)@)?(?P<host>[^@/:]+):(?P<path>[^:]+)")
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,100}")
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class RemoteConfigError(ValueError):
    """The remote configuration or its credential cannot be used."""


class RemoteError(Exception):
    """A remote operation failed. ``kind``: ``unavailable`` (try again) or ``refused``."""

    def __init__(self, kind: str, detail: str) -> None:
        super().__init__(detail)
        self.kind = kind


class DivergedError(Exception):
    """The remote branch has commits that this memory does not have."""

    def __init__(self, remote_commit: str) -> None:
        super().__init__(
            f"the remote branch is at {remote_commit}, which is not part of this memory: "
            "someone pushed from outside the server. Nothing is pushed until this is resolved"
        )
        self.remote_commit = remote_commit


# -- configuration -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Address:
    scheme: str  # "https", "http" (loopback only) or "ssh"
    user: str | None
    host: str
    port: int | None
    path: str


def parse_url(url: str) -> Address:
    """Validate a remote URL. Errors never repeat the URL: it may contain a password."""

    if not url or len(url) > 1000 or not url.isprintable() or " " in url:
        raise RemoteConfigError("invalid remote URL")
    if "://" in url:
        try:
            parts = urlsplit(url)
            user, password, host, port = parts.username, parts.password, parts.hostname, parts.port
        except ValueError:
            raise RemoteConfigError("invalid remote URL") from None
        scheme, path = parts.scheme, parts.path
        if password is not None or (scheme != "ssh" and "@" in parts.netloc):
            raise RemoteConfigError(
                "the URL must not contain a user or password; use --token-file, --token-env or --ssh-key"
            )
        if "?" in url or "#" in url:
            raise RemoteConfigError("the URL must not contain a query or fragment")
    else:
        match = _SCP.fullmatch(url)
        if not match:
            raise RemoteConfigError("unsupported remote URL: use https://, ssh:// or user@host:path")
        scheme, port = "ssh", None
        user, host, path = match["user"], match["host"], match["path"]
    if scheme not in ("https", "http", "ssh"):
        raise RemoteConfigError("unsupported remote URL: use https://, ssh:// or user@host:path")
    if scheme == "http" and host not in ("127.0.0.1", "localhost"):
        raise RemoteConfigError("http:// is not encrypted; use https:// or SSH")
    if not host or not _HOST.fullmatch(host) or (user is not None and not _USER.fullmatch(user)):
        raise RemoteConfigError("invalid host or user in the remote URL")
    if not path.strip("/") or path.startswith("-"):
        raise RemoteConfigError("the remote URL has no repository path")
    return Address(scheme, user, host, port, path)


@dataclass(frozen=True, slots=True)
class RemoteConfig:
    url: str
    branch: str = "main"
    ssh_key: str | None = None
    known_hosts: str | None = None
    token_file: str | None = None
    token_env: str | None = None
    username: str | None = None

    @property
    def ref(self) -> bytes:
        return b"refs/heads/" + self.branch.encode()

    def validate(self) -> Address:
        address = parse_url(self.url)
        if (not _BRANCH.fullmatch(self.branch) or ".." in self.branch or "//" in self.branch
                or self.branch.endswith(("/", ".", ".lock"))):
            raise RemoteConfigError("invalid branch name")
        ssh = address.scheme == "ssh"
        if ssh and (self.token_file or self.token_env or self.username):
            raise RemoteConfigError("tokens are for https:// remotes; use --ssh-key with SSH")
        if not ssh and (self.ssh_key or self.known_hosts):
            raise RemoteConfigError("--ssh-key and --known-hosts are for SSH remotes")
        if self.token_file and self.token_env:
            raise RemoteConfigError("use either --token-file or --token-env")
        if self.token_env and not _ENV_NAME.fullmatch(self.token_env):
            raise RemoteConfigError("--token-env takes the name of an environment variable, not the token")
        if self.username is not None and not _USER.fullmatch(self.username):
            raise RemoteConfigError("invalid user name")
        if self.ssh_key and self.ssh_key.endswith(".pub"):
            raise RemoteConfigError("--ssh-key needs the private key file, not the .pub file")
        return address

    def token(self) -> str | None:
        """Read the token now; it is never stored or cached."""

        if self.token_env:
            value = os.environ.get(self.token_env, "").strip()
            if not value:
                raise RemoteConfigError(f"environment variable {self.token_env} is not set")
        elif self.token_file:
            path = Path(self.token_file)
            try:
                if stat.S_IMODE(path.stat().st_mode) & 0o077:
                    raise RemoteConfigError(f"token file {path} is readable by other users; run: chmod 600 {path}")
                value = path.read_text(encoding="utf-8").strip()
            except (OSError, UnicodeDecodeError):
                raise RemoteConfigError(f"cannot read token file {path}") from None
            if not value:
                raise RemoteConfigError(f"token file {path} is empty")
        else:
            return None
        if not value.isprintable() or " " in value:
            raise RemoteConfigError("the token must be a single line without spaces")
        return value


def _write_private(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)  # created with mode 600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class RemoteStore:
    """Configuration and last known state of the remotes, one pair of files per project."""

    def __init__(self, data_dir: str | Path) -> None:
        self.root = Path(data_dir) / "remotes"

    def _path(self, project: str, suffix: str) -> Path:
        return self.root / f"{validate_project_id(project)}{suffix}"

    def projects(self) -> list[str]:
        return sorted(p.name[: -len(".json")] for p in self.root.glob("[a-z0-9]*.json")
                      if not p.name.endswith(".state.json"))

    def get(self, project: str) -> RemoteConfig | None:
        try:
            return RemoteConfig(**json.loads(self._path(project, ".json").read_text(encoding="utf-8")))
        except FileNotFoundError:
            return None
        except (ValueError, TypeError) as exc:
            raise RemoteConfigError(f"unreadable remote configuration of project '{project}'") from exc

    def set(self, project: str, config: RemoteConfig) -> None:
        config.validate()
        _write_private(self._path(project, ".json"), asdict(config))

    def remove(self, project: str) -> bool:
        found = self._path(project, ".json").exists()
        for suffix in (".json", ".state.json"):
            self._path(project, suffix).unlink(missing_ok=True)
        return found

    def read_state(self, project: str, config: RemoteConfig) -> dict[str, Any]:
        """Last known state; empty when it belongs to another URL or branch. Disposable."""

        try:
            state = json.loads(self._path(project, ".state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        same = isinstance(state, dict) and (state.get("url"), state.get("branch")) == (config.url, config.branch)
        return state if same else {}

    def write_state(self, project: str, config: RemoteConfig, **state: Any) -> None:
        _write_private(self._path(project, ".state.json"), {"url": config.url, "branch": config.branch, **state})


def sync_status(store: MemoryStore, project: str) -> dict[str, Any]:
    """Synchronization state of a project, from local data only (no network)."""

    repo = store.open_project(project)
    head = repo.resolve_commit(MAIN_REF)
    remotes = RemoteStore(store.data_dir)
    result: dict[str, Any] = {
        "configured": False, "state": "not_configured", "url": None, "branch": None, "head": head,
        "remote_commit": None, "pending_commits": None, "error": None, "checked_at": None,
    }
    try:
        config = remotes.get(project)
    except RemoteConfigError as exc:
        return {**result, "configured": True, "state": "failed", "error": str(exc)}
    if config is None:
        return result
    known = remotes.read_state(project, config)
    remote_commit, state = known.get("remote_commit"), known.get("state")
    pending = None
    if state != "diverged":
        pending = len(repo.commits_since(head, remote_commit))
        if state != "failed":
            state = "pending" if pending else "up_to_date"
    return {
        **result, "configured": True, "state": state, "url": config.url, "branch": config.branch,
        "remote_commit": remote_commit, "pending_commits": pending,
        "error": known.get("error"), "checked_at": known.get("checked_at"),
    }


# -- network -------------------------------------------------------------------------------------

_TRANSIENT = re.compile(
    r"timed? ?out|could not resolve|name ?resolution|temporary failure|connection (refused|reset|closed|aborted)"
    r"|network is unreachable|no route to host|broken pipe|remote end closed"
    r"|unexpected http resp (429|5\d\d)|failed to establish", re.I)
_RACE = re.compile(r"failed to update ref|fetch first|non-fast-forward|lock|stale info", re.I)


class Remote:
    """One remote branch, reachable over HTTPS or SSH."""

    def __init__(self, config: RemoteConfig) -> None:
        self.config = config
        self.address = config.validate()
        self._token = config.token()

    def _client(self):
        from dulwich.client import SSHGitClient, SubprocessSSHVendor, Urllib3HttpGitClient

        a, c = self.address, self.config
        if a.scheme == "ssh":
            options = ["BatchMode=yes", "StrictHostKeyChecking=yes", f"ConnectTimeout={int(CONNECT_TIMEOUT)}",
                       "ServerAliveInterval=15", "ServerAliveCountMax=3", "ClearAllForwardings=yes"]
            if c.ssh_key:
                options += ["IdentitiesOnly=yes", "IdentityAgent=none"]
            if c.known_hosts:
                options.append(f'UserKnownHostsFile="{c.known_hosts}"')
            command = ["ssh", *(arg for option in options for arg in ("-o", option))]
            return SSHGitClient(
                a.host, port=a.port, username=a.user, key_filename=c.ssh_key,
                ssh_command=shlex.join(command), vendor=SubprocessSSHVendor(), quiet=True,
            )
        import urllib3

        base = f"{a.scheme}://{a.host}" + (f":{a.port}" if a.port else "")
        client = Urllib3HttpGitClient(
            base, username=(c.username or "git") if self._token else None, password=self._token,
            timeout=urllib3.Timeout(connect=CONNECT_TIMEOUT, read=READ_TIMEOUT), quiet=True,
        )
        client.pool_manager.connection_pool_kw["retries"] = urllib3.Retry(total=3, connect=0, read=0, redirect=3)
        return client

    def _error(self, exc: Exception) -> RemoteError:
        from dulwich.client import HTTPUnauthorized
        from dulwich.errors import NotGitRepository

        if isinstance(exc, HTTPUnauthorized):
            return RemoteError("refused", "the remote refused the credential")
        if isinstance(exc, NotGitRepository):
            return RemoteError("refused", "repository not found, or the credential has no access to it")
        text = " ".join(str(exc).split()) or type(exc).__name__
        if self._token:
            text = text.replace(self._token, "***")
        transient = bool(_TRANSIENT.search(text)) or isinstance(exc, (OSError, TimeoutError))
        if "certificate" in text.lower():
            transient = False
        return RemoteError("unavailable" if transient else "refused", text[:300])

    def head(self) -> str | None:
        """Commit of the remote branch, or ``None`` when the branch does not exist."""

        try:
            sha = self._client().get_refs(self.address.path.encode()).refs.get(self.config.ref)
        except Exception as exc:  # noqa: BLE001 - every transport failure becomes a RemoteError
            raise self._error(exc) from None
        return sha.decode() if sha else None

    def push(self, repo: DulwichGitRepository, commit: str) -> None:
        """Add the missing commits up to ``commit``; never replaces commits of the remote."""

        ref, seen = self.config.ref, {}

        def update(refs):
            current = refs.get(ref)
            seen["remote"] = current.decode() if current else None
            if current and not repo.is_ancestor(seen["remote"], commit):
                raise DivergedError(seen["remote"])
            return {ref: commit.encode()}

        try:
            result = self._client().send_pack(self.address.path.encode(), update, repo.pack_data)
        except DivergedError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise self._error(exc) from None
        if seen.get("remote") == commit:
            return
        status = result.ref_status or {}
        if ref not in status:  # the remote sent no report: ask it
            if self.head() != commit:
                raise RemoteError("refused", "the remote did not accept the update")
        elif status[ref]:
            reason = self._error(Exception(status[ref]))
            raise RemoteError("unavailable" if _RACE.search(str(reason)) else "refused",
                              f"the remote refused the update: {reason}")

    def fetch(self, repo: DulwichGitRepository) -> str:
        """Copy the branch into ``repo`` (no ref is changed) and return its commit."""

        def wants(refs, depth=None):
            sha = refs.get(self.config.ref)
            if sha is None:
                raise NotFoundError(f"the remote has no branch '{self.config.branch}'")
            wants.head = sha
            return [sha]

        try:
            repo.fetch_from(self._client(), self.address.path, wants)
        except NotFoundError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise self._error(exc) from None
        return wants.head.decode()


__all__ = [
    "DivergedError", "Remote", "RemoteConfig", "RemoteConfigError", "RemoteError", "RemoteStore",
    "parse_url", "sync_status",
]
