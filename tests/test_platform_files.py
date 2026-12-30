"""B-086 / DEC-027: agents change the files of a memory on the server as in a local folder."""

import base64
import http.server
import threading

import pytest
import yaml

from mdbind.constitution import protected_changes
from mdbind.platform.commands import CommandRequest
from mdbind.platform.git import CommitMutation, Signature
from mdbind.platform.service import MAX_FILE_CHARS, MemoryCommandService
from mdbind.platform.store import MAIN_REF, MemoryStore

ANA = Signature("Ana", "ana@example.com")
RUI = Signature("Rui", "rui@example.com")


def section(name, body="", **fields):
    return f"# {name}\n\n```yaml\n{yaml.safe_dump({'section': name, **fields})}```\n\n{body}\n"


def article(n, text, change):
    return f"### Art. {n}\n\n```yaml\nsection: constitution.art-{n}\ntitle: Art. {n}\nchange: {change}\n```\n\n{text}\n\n"


def constitution(stability="super_rigid", first="Never lie.", second="Ana decides.", third="Meet on Monday.", more=""):
    head = section("constitution", "[@ref: plan](docs/plan.md#plan)", stability=stability)
    return head + "\n" + article(1, first, "never") + article(2, second, "process") + article(3, third, "free") + more


FILES = {
    "CONSTITUTION.md": constitution().encode(),
    "docs/plan.md": section("plan", "[@ref: notes](notes.md#notes)").encode(),
    "docs/notes.md": section("notes", "one\ntwo\none").encode(),
    "docs/deep/logo.png": b"\x89PNG\xff\x00",
}


class Memory:
    def __init__(self, data, files=FILES):
        self.store = MemoryStore(data)
        self.store.create_project("demo", ANA, files=files)
        self.service = MemoryCommandService(self.store)
        self.repo = self.store.open_project("demo")

    @property
    def head(self):
        return self.repo.resolve_commit(MAIN_REF)

    def files(self):
        return self.repo.read_files(self.head)

    def run(self, name, who=ANA, **params):
        return self.service.execute(CommandRequest(name, {"project": "demo", **params}, author=who))

    def change(self, *changes, read=True, **params):
        """``read``: the caller knows the files as they are now."""

        if read:
            params.setdefault("base_commit", self.head)
        return self.run("file.change", changes=[dict(zip(("action", "path"), c[:2]), **(c[2] if len(c) > 2 else {})) for c in changes], **params)

    def good(self, *changes, **params):
        result = self.change(*changes, **params)
        assert result.ok, result.to_dict()
        return result

    def bad(self, kind, *changes, **params):
        before = self.head
        result = self.change(*changes, **params)
        assert not result.ok and result.error.type == kind, result.to_dict()
        assert self.head == before
        return result


@pytest.fixture()
def memory(tmp_path):
    return Memory(tmp_path / "data")


# -- what a local folder allows ------------------------------------------------------------------


def test_everything_that_a_local_folder_allows(memory):
    memory.good(("create_folder", "ideas"), read=False)
    assert memory.files()["ideas/.gitkeep"] == b""
    made = memory.good(("write", "ideas/a b é.md", {"content": section("idea", "x")}), read=False, message="a  new\nidea")
    assert made.affected_files == ("ideas/a b é.md",) and made.identities == () and "id" not in made.data
    assert made.validation.warnings and "unreachable_file" in made.validation.warnings[0]  # told, not refused
    (entry,) = memory.repo.history(MAIN_REF, limit=1)
    assert entry.author == ANA and entry.message.startswith("memory: a new idea\n") and "Mdb-Artifact" not in entry.trailers
    memory.good(("edit", "docs/notes.md", {"old_text": "two", "new_text": "three"}), read=False)
    memory.good(("write", "docs/notes.md", {"content": section("notes", "all new")}))
    assert b"all new" in memory.files()["docs/notes.md"]
    memory.good(("write", "docs/deep/logo.png", {"content": base64.b64encode(b"\xfe\x00").decode(), "encoding": "base64"}))
    assert memory.files()["docs/deep/logo.png"] == b"\xfe\x00"
    memory.good(("move", "ideas", {"to": "old/ideas", "folder": True}), ("delete", "docs/deep", {"folder": True}))
    names = set(memory.files())
    assert {"old/ideas/.gitkeep", "old/ideas/a b é.md"} <= names and not any(n.startswith(("ideas/", "docs/deep")) for n in names)


def test_a_file_moves_together_with_its_links(memory):
    refused = memory.bad("validation_failed", ("move", "docs/notes.md", {"to": "docs/log.md"}))
    assert any("broken_ref" in e and "docs/notes.md#notes" in e for e in refused.validation.errors)
    memory.good(("move", "docs/notes.md", {"to": "docs/log.md"}), ("edit", "docs/plan.md", {"old_text": "notes.md", "new_text": "log.md"}))
    memory.bad("validation_failed", ("delete", "docs/log.md"))


def test_actions_apply_in_order_and_all_or_nothing(memory):
    memory.good(("write", "a.txt", {"content": "1"}), ("edit", "a.txt", {"old_text": "1", "new_text": "2"}), ("move", "a.txt", {"to": "b.txt"}), read=False)
    assert memory.files()["b.txt"] == b"2" and "a.txt" not in memory.files()
    memory.bad("invalid_request", ("write", "c.txt", {"content": "x"}), ("delete", "nothing"))
    assert "c.txt" not in memory.files()


def test_reading(memory):
    top = memory.run("file.list").data
    assert [(e["path"], e["type"]) for e in top["entries"]] == [(".mdb", "folder"), ("CONSTITUTION.md", "file"), ("docs", "folder")]
    assert top["commit"] == memory.head and top["next"] is None
    first = memory.run("file.list", recursive=True, folder="docs", limit=2).data
    rest = memory.run("file.list", recursive=True, folder="docs", limit=2, after=first["next"]).data
    assert [e["path"] for e in first["entries"] + rest["entries"]] == ["docs/deep/logo.png", "docs/notes.md", "docs/plan.md"]
    assert first["total"] == 3 and rest["next"] is None
    assert memory.run("file.list", folder="nothing").error.type == "not_found"
    whole = memory.run("file.get", path="docs/notes.md").data
    assert whole["content"].encode() == FILES["docs/notes.md"] and whole["complete"] and whole["commit"] == memory.head
    part = memory.run("file.get", path="docs/notes.md", first_line=3, max_lines=1).data
    assert part["content"] == "```yaml\n" and not part["complete"] and part["last_line"] == 3
    assert base64.b64decode(memory.run("file.get", path="docs/deep/logo.png").data["content"]) == FILES["docs/deep/logo.png"]
    assert memory.run("file.get", path="docs").error.type == "not_found"
    assert memory.run("file.get", path="docs/notes.md", first_line=99).error.type == "invalid_request"


def test_a_long_file_is_read_in_parts(memory):
    text = "".join(f"line {n} \u2028é\n" for n in range(20_000)) + "end"
    memory.good(("write", "long.txt", {"content": text}), ("write", "wide.txt", {"content": "x" * (MAX_FILE_CHARS + 1)}), ("write", "empty.txt", {"content": ""}))
    got, line = "", 1
    while True:
        data = memory.run("file.get", path="long.txt", first_line=line).data
        assert len(data["content"]) <= MAX_FILE_CHARS
        got, line = got + data["content"], data["last_line"] + 1
        if data["last_line"] == data["lines"]:
            break
    assert got == text
    assert memory.run("file.get", path="wide.txt").error.type == "result_too_large"
    assert memory.run("file.get", path="empty.txt").data["complete"] is True


# -- nothing is lost silently ----------------------------------------------------------------------


def test_nothing_that_exists_is_replaced_without_reading_it(memory):
    for change in (("write", "docs/notes.md", {"content": "x"}), ("delete", "docs/deep/logo.png"), ("delete", "docs/deep", {"folder": True})):
        assert "base_commit" in memory.bad("invalid_request", change, read=False).error.detail


def test_two_agents_never_overwrite_each_other(memory):
    read = memory.head
    memory.good(("edit", "docs/notes.md", {"old_text": "two", "new_text": "RUI"}), who=RUI)
    for change in (("write", "docs/notes.md", {"content": "mine"}), ("delete", "docs/notes.md"), ("move", "docs/notes.md", {"to": "x.md"}),
                   ("delete", "docs", {"folder": True}), ("edit", "docs/notes.md", {"old_text": "two", "new_text": "2"})):
        (conflict,) = memory.bad("conflict", change, base_commit=read).conflicts
        assert conflict.artifact_id == "docs/notes.md" and "RUI" in conflict.current and "-two" in conflict.diff and "+RUI" in conflict.diff
    memory.good(("edit", "docs/notes.md", {"old_text": "RUI", "new_text": "RUI and me"}), base_commit=read)  # another part: both stay
    memory.good(("write", "new.txt", {"content": "rui"}), who=RUI, read=False)
    memory.bad("conflict", ("write", "new.txt", {"content": "ana"}), base_commit=read)  # made after the read
    memory.good(("write", "docs/deep/logo.png", {"content": "x"}), base_commit=read)  # another file changed, not this one


def test_many_writers_at_the_same_time(memory):
    results = []
    threads = [threading.Thread(target=lambda n=n: results.append(memory.change(("write", f"w{n}.txt", {"content": str(n)}), read=False))) for n in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert all(r.ok for r in results) and {f"w{n}.txt" for n in range(8)} <= set(memory.files())


def test_a_repeated_request_writes_once(memory):
    call = {"request_id": "request-0001", "read": False}
    first = memory.good(("write", "a.txt", {"content": "1"}), **call)
    again = memory.good(("write", "a.txt", {"content": "1"}), **call)
    assert again.data["replayed"] and again.new_commit == first.new_commit == memory.head and again.affected_files == ("a.txt",)
    assert memory.bad("request_id_reused", ("write", "b.txt", {"content": "1"}), **call)


def test_the_number_of_a_deleted_record_is_not_used_again(memory):
    ids = [memory.run("artifact.create", type="B", title="t").data["id"] for _ in range(2)]
    assert ids == ["B-001", "B-002"]
    memory.good(("write", "backlog/B-009.md", {"content": section("B-009", status="todo")}))
    memory.good(("delete", "backlog/B-009.md"), ("delete", "backlog/B-002.md"))
    assert memory.run("artifact.create", type="B", title="t").data["id"] == "B-010"
    assert [a["id"] for a in memory.run("artifact.list").data["artifacts"]] == ["B-001", "B-010"]


def test_pages_searches_and_links_follow_the_files(tmp_path):
    from starlette.testclient import TestClient

    from mdbind.platform.server import MemoryServer, ServerConfig

    server = MemoryServer(ServerConfig(data_dir=tmp_path / "data", mcp=False))
    memory = Memory(tmp_path / "data")
    memory.service = server.service
    web = TestClient(server.app, base_url="http://127.0.0.1:8765")
    for title in ("Pump", "Seeds"):
        assert memory.run("artifact.create", type="B", title=title).ok
    page = web.get("/p/demo").text + web.get("/p/demo/documents").text
    assert memory.run("memory.search", query="Pump").data["hits"] and web.get("/p/demo").status_code == 200, page
    assert memory.run("memory.backlinks", uri="docs/notes.md#notes").data["backlinks"]
    memory.good(("delete", "backlog/B-001.md"), ("move", "docs/notes.md", {"to": "log.md"}),
                ("edit", "docs/plan.md", {"old_text": "notes.md#", "new_text": "../log.md#"}))
    assert not memory.run("memory.search", query="Pump").data["hits"] and memory.run("memory.search", query="Seeds").data["hits"]
    assert memory.run("artifact.get", id="B-001").error.type == "not_found"
    assert memory.run("memory.backlinks", uri="log.md#notes").data["backlinks"]
    assert memory.run("memory.backlinks", uri="docs/notes.md#notes").error.type == "not_found"
    assert web.get("/p/demo").status_code == 200 and "Pump" not in web.get("/p/demo").text


# -- what is refused -------------------------------------------------------------------------------


@pytest.mark.parametrize("path", [
    "../x", "/etc/passwd", "a/../../x", "a//b", "./a", "a/.", "a/", ".git/config", "a/.GIT/hooks/x", "a\\b", "a\nb", "a\0b", " a", "a /b",
    "x" * 256, "\ud800", ".mdb/ids.yaml", ".mdb/config.yaml", ".MDB/x", ".mdb",
])
def test_paths_that_are_refused(memory, path):
    memory.bad("invalid_request", ("write", path, {"content": "x"}))
    memory.bad("invalid_request", ("move", "docs/notes.md", {"to": path}))


@pytest.mark.parametrize("changes, reason", [
    ([("write", "docs", {"content": "x"})], "is a folder"),
    ([("write", "docs/notes.md/x", {"content": "x"})], "not a folder"),
    ([("write", "docs/NOTES.md", {"content": "x"})], "capital letters"),
    ([("delete", "docs")], "'folder': true"),
    ([("move", "docs", {"to": "docs/in", "folder": True})], "cannot be moved"),
    ([("move", "docs/plan.md", {"to": "docs/notes.md"})], "already exists"),
    ([("create_folder", "docs")], "already exists"),
    ([("edit", "docs/notes.md", {"old_text": "one", "new_text": "1"})], "2 times"),
    ([("edit", "docs/notes.md", {"old_text": "nine", "new_text": "9"})], "not found"),
    ([("edit", "docs/notes.md", {"old_text": "two", "new_text": "two"})], "nothing to change"),
    ([("edit", "docs/deep/logo.png", {"old_text": "P", "new_text": "p"})], "UTF-8"),
    ([("write", "a.txt")], "needs ['content']"),
    ([("write", "a.txt", {"content": "x", "to": "b"})], "see ['to']"),
    ([("write", "a.bin", {"content": "%%", "encoding": "base64"})], "base64"),
    ([("write", "a.txt", {"content": "\ud800"})], "utf-8"),
    ([("delete", ".mdb/memory.yaml")], "cannot be deleted"),
    ([("write", ".mdb/memory.yaml", {"content": "layout_version: 1\nartifact_types: {B: {directory: ../x}}"})], "inside the memory"),
    ([("write", ".mdb/dashboard/adapter.yaml", {"content": "interface: 9"})], "adapter.yaml"),
    ([("delete", ".mdb", {"folder": True})], "belongs to the server"),
])
def test_changes_that_are_refused(memory, changes, reason):
    assert reason in memory.bad("invalid_request", *changes).error.detail


def test_the_layout_and_the_dashboard_can_change(memory):
    layout = yaml.safe_load(memory.files()[".mdb/memory.yaml"])
    layout["artifact_types"]["DEC"] = {"directory": "decisions", "id_format": "DEC-{n:03d}"}
    memory.good(("write", ".mdb/memory.yaml", {"content": yaml.safe_dump(layout)}))
    assert memory.run("artifact.create", type="DEC", title="t").data["id"] == "DEC-001"


def test_the_server_opens_no_address_and_no_file_of_its_machine(tmp_path):
    """A schema named in a memory may only be a file of the memory."""

    visits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            visits.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *args):
            pass

    web = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{web.server_port}"
    secret = tmp_path / "secret.txt"
    secret.write_text("password: [hunter2\n")
    memory = Memory(tmp_path / "data")
    for schema in (f"{address}/web", str(secret), "../../../../../../../" + str(secret), "x\0y"):
        refused = memory.bad("validation_failed", ("write", "docs/s.md", {"content": section("s", schema=schema)}))
        assert "schema_not_allowed" in str(refused.validation.errors) and "hunter2" not in str(refused.to_dict())
        assert not memory.run("artifact.create", type="B", title="t", metadata={"schema": schema}).ok
    for ref in (f"{address}/ref", secret.as_uri()):
        refused = memory.bad("validation_failed", ("write", "s.yaml", {"content": yaml.safe_dump({"$ref": ref})}), ("write", "docs/s.md", {"content": section("s", schema="../s.yaml")}))
        assert "hunter2" not in str(refused.to_dict())
    memory.good(("write", "s.yaml", {"content": "type: object\n"}), ("write", "docs/s.md", {"content": section("s", schema="../s.yaml")}))
    web.shutdown()
    assert visits == []


# -- the constitution --------------------------------------------------------------------------------


def law(**changes):
    return ("write", "CONSTITUTION.md", {"content": constitution(**changes)})


def test_an_article_that_never_changes(memory):
    for change in (law(first="Lie a little."), ("delete", "CONSTITUTION.md"), ("move", "CONSTITUTION.md", {"to": "old.md"}),
                   ("edit", "CONSTITUTION.md", {"old_text": "change: never", "new_text": "change: free"})):
        refused = memory.bad("invalid_request", change, approved_by="Ana")
        assert "constitution.art-1 never changes" in refused.error.detail
    memory.good(law(third="Meet on Friday."))  # the free one, without approval


def test_the_process_of_the_constitution_asks_who_approved(memory):
    for change in (law(second="Rui decides."), law(more=article(4, "New.", "free")), law(stability="flexible")):
        assert "approved_by" in memory.bad("approval_required", change).error.detail
    done = memory.good(law(second="Rui decides."), approved_by="Ana\nMdb-Command: x")
    entry = memory.repo.history(MAIN_REF, limit=1)[0]
    assert entry.commit_sha == done.new_commit and entry.trailers["Mdb-Approved-By"] == "Ana Mdb-Command: x"
    assert entry.trailers["Mdb-Command"] == "file.change"
    memory.good(("write", "a.txt", {"content": "x"}), approved_by="Ana")  # not needed: not recorded
    assert "Mdb-Approved-By" not in memory.repo.history(MAIN_REF, limit=1)[0].trailers


def test_an_immutable_constitution_and_one_without_marks(tmp_path):
    old = Memory(tmp_path / "a", {**FILES, "CONSTITUTION.md": constitution("immutable").encode()})
    assert "immutable" in old.bad("invalid_request", law(stability="immutable", third="Other."), approved_by="Ana").error.detail
    plain = {"CONSTITUTION.md": section("constitution", "Be kind.").encode()}
    hand = Memory(tmp_path / "b", plain)
    hand.good(("edit", "CONSTITUTION.md", {"old_text": "kind", "new_text": "brave"}))  # as in a local folder


def test_what_belongs_to_an_article():
    text = constitution()
    assert protected_changes(text, text) == ([], [])
    inner = text.replace("Never lie.", "Never lie.\n\n#### Note\n\nnot even here")
    assert protected_changes(inner, inner.replace("not even", "only"))[0] == ["constitution.art-1"]
    assert protected_changes(text, text + article(1, "Lie.", "never"))[0] == ["constitution.art-1"]  # the same name twice
    hidden = text.replace("### Art. 1\n", "~~~\n### Art. 1\n").replace("### Art. 2\n", "~~~\n### Art. 2\n")
    assert protected_changes(text, hidden)[0] == ["constitution.art-1"]


def test_the_history_keeps_what_was_deleted(memory):
    head = memory.head
    memory.repo.compare_and_swap_ref(MAIN_REF, head, memory.repo.create_commit(CommitMutation(head, "old", {"z.txt": b"z"}, ANA)))
    memory.good(("delete", "z.txt"))
    assert "z.txt" not in memory.files() and memory.repo.read_blob(memory.repo.history(MAIN_REF, limit=2)[1].commit_sha, "z.txt").data == b"z"
