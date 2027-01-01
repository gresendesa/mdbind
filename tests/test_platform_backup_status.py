"""B-097: the age of the last copy, in the command and in the dashboard."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from typer.testing import CliRunner

pytest.importorskip("starlette")
from starlette.testclient import TestClient  # noqa: E402

from mdbind.cli import app  # noqa: E402
from mdbind.platform.backup import backup_status  # noqa: E402
from mdbind.platform.git import Signature  # noqa: E402
from mdbind.platform.server import MemoryServer, ServerConfig  # noqa: E402
from mdbind.platform.store import MemoryStore  # noqa: E402
from mdbind.platform.tokens import TokenStore  # noqa: E402

NOW = datetime.now(timezone.utc)
OLD, NONE, TELL = "A última cópia de segurança deste servidor foi feita", "Este servidor não tem cópia de segurança.", "avise essa pessoa"


def mark(data, name="last-success", **ago):
    (data / "backup").mkdir(parents=True, exist_ok=True)
    (data / "backup" / name).write_text((NOW - timedelta(**ago)).strftime("%Y-%m-%dT%H:%M:%SZ\n"))


def test_states(tmp_path):
    assert backup_status(tmp_path)["state"] == "none"
    for ago, state in (({"hours": 5}, "ok"), ({"hours": 7}, "old"), ({"days": 400}, "old"), ({"hours": -2}, "none")):
        mark(tmp_path, **ago)
        assert backup_status(tmp_path)["state"] == state, ago
    mark(tmp_path, hours=7)
    assert backup_status(tmp_path, 8)["state"] == "ok"
    mark(tmp_path, "last-failure", hours=8)
    assert not backup_status(tmp_path)["last_attempt_failed"]
    mark(tmp_path, "last-failure", hours=1)
    assert backup_status(tmp_path)["last_attempt_failed"]


@pytest.mark.parametrize("content", [b"", b"yesterday", b"2026-13-40T00:00:00Z", b"\xff\xfe", b"<script>", b"9" * 1000000])
def test_content_that_is_not_a_moment(tmp_path, content):
    mark(tmp_path)
    (tmp_path / "backup" / "last-success").write_bytes(content)
    assert backup_status(tmp_path)["state"] == "none"


def test_command(tmp_path):
    run = lambda *args: CliRunner().invoke(app, ["serve", "backup", "status", "--data", str(tmp_path), *args])  # noqa: E731
    assert run().exit_code == 1 and "none" in run().output
    mark(tmp_path, hours=7)
    assert run().exit_code == 1 and run("--hours", "8").exit_code == 0
    assert json.loads(run("--json").stdout)["state"] == "old"


class Site:
    def __init__(self, data, **config):
        MemoryStore(data).create_project("demo", Signature("Ana", "ana@example.com"))
        _, self.token = TokenStore(data).create("Ana", "ana@example.com")
        self.client = TestClient(MemoryServer(ServerConfig(data_dir=data, mcp=False, **config)).app,
                                 base_url="http://127.0.0.1:8765", headers={"accept-language": "pt-BR"})

    def enter(self):
        answer = self.client.post("/signin/token", data={"token": self.token}, headers={"origin": "http://127.0.0.1:8765"})
        assert answer.status_code == 200 and "/signout" in answer.text


def test_team_server_warns_who_entered(tmp_path):
    site = Site(tmp_path, team=True)
    for address in ("/signin", "/", "/p/demo", "/p/none"):
        assert TELL not in site.client.get(address).text  # whoever did not enter learns nothing
    site.enter()
    for address in ("/", "/p/demo/docs", "/p/none"):
        assert NONE in site.client.get(address).text, address
    mark(tmp_path, hours=7)
    page = site.client.get("/").text
    assert OLD in page and "há 7 horas" in page and NONE not in page
    assert "The last backup of this server was made" in site.client.get("/", headers={"accept-language": "en"}).text
    mark(tmp_path, hours=1)
    assert TELL not in site.client.get("/").text


def test_warning_can_change_or_be_off(tmp_path):
    for number, (hours, warned) in enumerate(((0, False), (48, False), (2, True))):
        data = tmp_path / str(number)
        site = Site(data, team=True, backup_warning=hours)
        mark(data, hours=7)
        site.enter()
        assert (OLD in site.client.get("/").text) == warned


def test_server_of_one_person_is_told_only_if_it_had_a_backup(tmp_path):
    site = Site(tmp_path)
    assert TELL not in site.client.get("/").text
    mark(tmp_path, days=3)
    assert "há 3 dias" in site.client.get("/").text
