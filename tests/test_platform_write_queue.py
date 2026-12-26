"""B-077: per-project write queue and safe retries (request_id)."""

import threading
import time

import pytest

pytest.importorskip("starlette")
pytest.importorskip("mcp")

import anyio  # noqa: E402
import httpx  # noqa: E402

from mdbind.platform.commands import CommandRequest  # noqa: E402
from mdbind.platform.git import CommitMutation, Signature  # noqa: E402
from mdbind.platform.server import MemoryServer, ServerConfig  # noqa: E402
from mdbind.platform.service import MemoryCommandService  # noqa: E402
from mdbind.platform.store import MAIN_REF, MemoryStore  # noqa: E402
from mdbind.platform.write_queue import WriteQueue, WriteQueueFull  # noqa: E402

from .test_platform_mcp import LAYOUT, SERVER_ID, Running, env as mcp_env, mcp_session  # noqa: E402

ANA = Signature("Ana", "ana@example.com")
BIA = Signature("Bia", "bia@example.com")
RID = "3f0c9a52-6a51-4f0e-9d57-000000000001"


# -- queue -------------------------------------------------------------------------------------


def test_queue_is_fifo_one_at_a_time_and_independent_per_project():
    async def main():
        queue, order, running = WriteQueue(), [], []

        def write(project, n):
            running.append(project)
            assert running.count(project) == 1
            time.sleep(0.02)
            running.remove(project)
            order.append((project, n))

        async with anyio.create_task_group() as tg:
            for n in range(6):
                for project in ("a", "b"):
                    tg.start_soon(queue.run, project, lambda p=project, n=n: write(p, n))
                    await anyio.lowlevel.checkpoint()
        assert [n for p, n in order if p == "a"] == list(range(6))
        assert [n for p, n in order if p == "b"] == list(range(6))
        assert queue.pending("a") == 0 and queue._projects == {}

    anyio.run(main)


def test_a_blocked_project_does_not_delay_another():
    async def main():
        queue, release = WriteQueue(), threading.Event()
        async with anyio.create_task_group() as tg:
            tg.start_soon(queue.run, "slow", lambda: release.wait(10))
            await anyio.sleep(0.05)
            with anyio.fail_after(2):
                assert await queue.run("fast", lambda: "ok") == "ok"
            release.set()

    anyio.run(main)


def test_full_queue_is_refused_and_recovers_also_after_a_failure():
    async def main():
        queue, release = WriteQueue(2), threading.Event()
        async with anyio.create_task_group() as tg:
            for _ in range(2):
                tg.start_soon(queue.run, "p", lambda: release.wait(10))
            await anyio.sleep(0.05)
            with pytest.raises(WriteQueueFull):
                await queue.run("p", lambda: None)
            release.set()

        def crash():
            raise RuntimeError("boom")

        with pytest.raises(RuntimeError):
            await queue.run("p", crash)
        assert await queue.run("p", lambda: 7) == 7

    anyio.run(main)


def test_a_cancelled_waiter_leaves_the_queue_without_writing():
    async def main():
        queue, release, written = WriteQueue(), threading.Event(), []
        async with anyio.create_task_group() as tg:
            tg.start_soon(queue.run, "p", lambda: release.wait(10))
            await anyio.sleep(0.05)
            with anyio.move_on_after(0.05):
                await queue.run("p", lambda: written.append(1))
            assert queue.pending("p") == 1
            release.set()
        assert written == [] and queue.pending("p") == 0

    anyio.run(main)


# -- transports ----------------------------------------------------------------------------------


@pytest.fixture()
def gated(tmp_path):
    """Live server whose writes wait for ``gate``; more writers than server threads."""

    server = MemoryServer(ServerConfig(data_dir=tmp_path / "data", identity=SERVER_ID, write_queue_limit=60))
    server.store.create_project("demo", SERVER_ID, layout=LAYOUT)
    gate, check = threading.Event(), server.service.validator.check

    def slow(*args):
        gate.wait(30)
        return check(*args)

    server.service.validator.check = slow
    with Running(server) as running:
        yield running, gate
        gate.set()


def test_reads_answer_while_60_writes_wait_and_the_61st_is_refused(gated):
    running, gate = gated
    results = []

    def writer(n):
        results.append(httpx.post(f"{running.base}/v1/projects/demo/commands/artifact.create",
                                  json={"type": "B", "title": f"t{n}"}, timeout=60))

    threads = [threading.Thread(target=writer, args=(n,)) for n in range(60)]
    for t in threads:
        t.start()
    deadline = time.time() + 20
    while running.server.writes.pending("demo") < 60:
        assert time.time() < deadline
        time.sleep(0.02)

    start = time.perf_counter()
    listed = httpx.post(f"{running.base}/v1/projects/demo/commands/artifact.list", json={}, timeout=5)
    assert listed.status_code == 200 and time.perf_counter() - start < 3

    # An invalid write fails at once instead of waiting for its turn.
    invalid = httpx.post(f"{running.base}/v1/projects/demo/commands/artifact.create", json={}, timeout=5)
    assert invalid.status_code == 400

    full = httpx.post(f"{running.base}/v1/projects/demo/commands/artifact.create",
                      json={"type": "B", "title": "x"}, timeout=5)
    assert full.status_code == 503 and full.headers["retry-after"]
    assert full.json()["error"]["type"] == "queue_full" and full.json()["new_commit"] is None

    async def over_mcp(client):
        return await client.call_tool("artifact_create", {"project": "demo", "type": "B", "title": "x"})

    assert mcp_env(mcp_session(running)(over_mcp))["error"]["type"] == "queue_full"

    gate.set()
    for t in threads:
        t.join()
    bodies = [r.json() for r in results]
    assert all(b["ok"] and b["attempts"] == 1 for b in bodies)
    assert sorted(b["data"]["id"] for b in bodies) == [f"B-{n:03d}" for n in range(1, 61)]


def test_retry_over_mcp_returns_the_write_made_over_http(tmp_path):
    server = MemoryServer(ServerConfig(data_dir=tmp_path / "data", identity=SERVER_ID))
    server.store.create_project("demo", SERVER_ID, layout=LAYOUT)
    params = {"type": "B", "title": "Once", "request_id": RID}
    with Running(server) as running:
        first = httpx.post(f"{running.base}/v1/projects/demo/commands/artifact.create", json=params).json()

        async def again(client):
            return await client.call_tool("artifact_create", {"project": "demo", **params})

        second = mcp_env(mcp_session(running)(again))
        reused = httpx.post(f"{running.base}/v1/projects/demo/commands/artifact.create",
                            json={**params, "title": "Other"})
    assert second["new_commit"] == first["new_commit"] and second["data"]["replayed"] is True
    assert reused.status_code == 422 and reused.json()["error"]["type"] == "request_id_reused"


# -- safe retries ----------------------------------------------------------------------------------


@pytest.fixture()
def memory(tmp_path):
    store = MemoryStore(tmp_path / "data")
    store.create_project("demo", ANA, layout=LAYOUT)
    return store, MemoryCommandService(store)


def run(service, name, author=ANA, **params):
    return service.execute(CommandRequest(name, {"project": "demo", **params}, author=author))


def commits(store):
    return len(store.open_project("demo").history(MAIN_REF))


def without_retry_marks(result):
    body = result.to_dict()
    body.pop("attempts")
    body["data"] = {k: v for k, v in body["data"].items() if k != "replayed"}
    return body


def test_every_write_command_replays_its_original_result_after_a_restart(memory):
    store, service = memory
    base = run(service, "artifact.create", type="B", title="Base").new_commit
    calls = [
        ("artifact.create", dict(type="B", title="New", sections={"Scope": "x"})),
        ("artifact.update", dict(id="B-001", base_commit=base, metadata={"po_priority": 1})),
        ("artifact.transition", dict(id="B-001", base_commit=base, status="doing", code_ref="app@1234567")),
        ("artifact.record_execution", dict(id="B-001", entry="Did it")),
    ]
    originals = [run(service, n, request_id=f"request-{i}", **p) for i, (n, p) in enumerate(calls)]
    assert all(r.ok and "replayed" not in r.data for r in originals), originals
    run(service, "artifact.transition", id="B-001", base_commit=originals[-1].new_commit, status="done")
    total = commits(store)

    for current in (service, MemoryCommandService(MemoryStore(store.data_dir))):
        for i, (name, params) in enumerate(calls):
            again = run(current, name, request_id=f"request-{i}", **params)
            assert again.ok and again.attempts == 0 and again.data["replayed"] is True
            assert without_retry_marks(again) == without_retry_marks(originals[i])
    assert commits(store) == total


def test_reused_identifier_is_rejected_for_other_parameters_command_or_author(memory):
    store, service = memory
    first = run(service, "artifact.create", type="B", title="One", request_id=RID)
    total = commits(store)
    for result in (
        run(service, "artifact.create", type="B", title="Two", request_id=RID),
        run(service, "artifact.record_execution", id="B-001", entry="x", request_id=RID),
        run(service, "artifact.create", author=BIA, type="B", title="One", request_id=RID),
    ):
        assert result.error.type == "request_id_reused"
        assert first.new_commit in result.error.detail and result.new_commit is None
    assert commits(store) == total


def test_a_failed_write_does_not_consume_the_identifier(memory):
    _, service = memory
    missing = run(service, "artifact.record_execution", id="B-001", entry="x", request_id=RID)
    assert missing.error.type == "not_found"
    run(service, "artifact.create", type="B", title="One")
    assert run(service, "artifact.record_execution", id="B-001", entry="x", request_id=RID).attempts == 1


def test_simultaneous_retries_in_separate_services_write_once(memory):
    store, _ = memory
    services = [MemoryCommandService(MemoryStore(store.data_dir)) for _ in range(5)]
    results = []
    threads = [
        threading.Thread(target=lambda s=s: results.append(
            run(s, "artifact.create", type="B", title="One", request_id=RID)))
        for s in services
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len({r.new_commit for r in results}) == 1 and all(r.ok for r in results)
    assert commits(store) == 2


def test_index_forgets_commits_when_the_history_is_replaced(memory):
    store, service = memory
    repo = store.open_project("demo")
    before = repo.resolve_commit(MAIN_REF)
    made = run(service, "artifact.create", type="B", title="One", request_id=RID).new_commit
    assert run(service, "artifact.create", type="B", title="One", request_id=RID).data["replayed"]
    other = repo.create_commit(CommitMutation(before, "restored", {"note.md": b"x\n"}, ANA))
    repo.compare_and_swap_ref(MAIN_REF, made, other)
    assert "replayed" not in run(service, "artifact.create", type="B", title="One", request_id=RID).data


@pytest.mark.parametrize("field,value", [
    ("request_id", "short"), ("request_id", "x" * 101), ("request_id", "12345678\n"),
    ("request_id", "12345678\nMdb-Command: x"), ("request_id", 12345678), ("code_ref", "app@1234567\n"),
])
def test_invalid_identifiers_are_rejected(memory, field, value):
    _, service = memory
    result = run(service, "artifact.create", type="B", title="One", **{field: value})
    assert result.error.type == "invalid_request"


def test_reads_do_not_accept_a_request_id(memory):
    _, service = memory
    assert run(service, "artifact.list", request_id=RID).error.type == "invalid_request"
