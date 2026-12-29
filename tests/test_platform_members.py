"""B-083: member list of the OAuth sign-in, and `mdb serve member`."""

import json
import stat
import threading

import pytest
import yaml
from typer.testing import CliRunner

from mdbind.cli import app as cli_app
from mdbind.platform.members import MemberError, MemberStore

ISSUER = "https://id.example.com/realms/x"


@pytest.fixture()
def store(tmp_path):
    return MemberStore(tmp_path / "data")


def test_add_list_remove(store):
    ana = store.add(" Ana ", "ana@example.com")
    assert (ana.name, ana.active, ana.sub) == ("Ana", True, None)
    assert store.is_active(ana.id) and store.active_count() == 1
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
    assert not store.remove(ana.id).active
    assert not store.is_active(ana.id) and store.active_count() == 0
    assert [r.id for r in store.list()] == [ana.id]  # the record stays
    with pytest.raises(KeyError):
        store.remove("mem-00000000")


@pytest.mark.parametrize("name,email", [("", "a@example.com"), ("A", "nothing"), ("A <b>", "a@example.com")])
def test_invalid_members_are_refused(store, name, email):
    with pytest.raises(ValueError):
        store.add(name, email)


def test_one_active_member_for_each_email(store):
    first = store.add("Ana", "ana@example.com")
    with pytest.raises(MemberError):
        store.add("Other", "ANA@example.com")
    store.remove(first.id)
    assert store.add("Ana", "ana@example.com").id != first.id


def test_similar_letters_are_not_the_same_email(store):
    store.add("Kas", "kas@example.com")
    assert store.link("ka\u017f@example.com", ISSUER, "s1") is None
    assert store.link("\u212aas@example.com", ISSUER, "s1") is None
    assert store.link("KAS@example.com", ISSUER, "s1") is not None


def test_account_is_linked_once(store):
    ana = store.add("Ana", "Ana@example.com")
    assert store.link("nobody@example.com", ISSUER, "s1") is None
    assert store.link("ana@example.com", ISSUER, "s1").id == ana.id
    assert store.link("ana@example.com", ISSUER, "s1").id == ana.id
    with pytest.raises(MemberError):
        store.link("ana@example.com", ISSUER, "s2")
    assert store.by_account(ISSUER, "s1").id == ana.id
    assert store.by_account("https://other.example.com", "s1") is None
    store.remove(ana.id)
    assert store.by_account(ISSUER, "s1") is None
    assert store.link("ana@example.com", ISSUER, "s1") is None
    again = store.add("Ana", "ana@example.com")
    assert store.link("ana@example.com", ISSUER, "s1").id == again.id


def test_two_writers_do_not_lose_changes(tmp_path):
    """The CLI and the server are two stores on the same file."""

    cli, server = MemberStore(tmp_path), MemberStore(tmp_path)
    members = [cli.add(f"M{i}", f"m{i}@example.com") for i in range(20)]
    server.list()

    def remove():
        for m in members[:10]:
            cli.remove(m.id)

    def link():
        for i in range(10, 20):
            server.link(f"m{i}@example.com", ISSUER, f"s{i}")

    threads = [threading.Thread(target=t) for t in (remove, link)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    final = MemberStore(tmp_path).list()
    assert [r.active for r in final] == [False] * 10 + [True] * 10
    assert [r.sub for r in final[10:]] == [f"s{i}" for i in range(10, 20)]


def test_unknown_status_gives_no_access(store):
    ana = store.add("Ana", "ana@example.com")
    raw = yaml.safe_load(store.path.read_text())
    raw["members"][0]["status"] = "suspended"
    store.path.write_text(yaml.safe_dump(raw))
    assert not store.is_active(ana.id)


def test_cli(tmp_path):
    run = CliRunner().invoke
    data = ["--data", str(tmp_path)]
    assert "No members." in run(cli_app, ["serve", "member", "list", *data]).output
    added = run(cli_app, ["serve", "member", "add", *data, "--name", "Ana", "--email", "ana@example.com", "--json"])
    member = json.loads(added.output)
    assert member["status"] == "active" and member["sub"] is None
    again = run(cli_app, ["serve", "member", "add", *data, "--name", "Ana", "--email", "ana@example.com"])
    assert again.exit_code == 2 and "already has the email" in again.output
    assert "never signed in" in run(cli_app, ["serve", "member", "list", *data]).output
    assert run(cli_app, ["serve", "member", "remove", member["id"], *data]).exit_code == 0
    assert run(cli_app, ["serve", "member", "remove", "mem-0", *data]).exit_code == 1
    listed = json.loads(run(cli_app, ["serve", "member", "list", *data, "--json"]).output)["members"]
    assert [m["status"] for m in listed] == ["removed"]
