"""B-063: server-side Git storage service (dulwich, bare repositories)."""

import multiprocessing as mp

import pytest

from mdbind.platform.git import (
    CommitMutation,
    GitRepository,
    NotFoundError,
    RefConflictError,
    Signature,
    format_message,
    parse_trailers,
)
from mdbind.platform.git_dulwich import DulwichGitRepository
from mdbind.platform.store import LAYOUT_PATH, MAIN_REF, MemoryStore, ProjectExistsError

ALICE = Signature("Alice", "alice@example.com")
BOB = Signature("Bob", "bob@example.com")


def _commit(repo, parent, files, author=ALICE, message="change", trailers=None):
    return repo.create_commit(
        CommitMutation(parent, message, files, author, trailers or {}, timestamp=1_700_000_000)
    )


@pytest.fixture()
def repo(tmp_path):
    return DulwichGitRepository.init_bare(tmp_path / "p.git")


def test_implements_port(repo):
    assert isinstance(repo, GitRepository)


def test_bare_repository_has_no_working_tree(tmp_path, repo):
    root = _commit(repo, None, {"a.md": b"one"})
    repo.compare_and_swap_ref(MAIN_REF, None, root)
    assert not (tmp_path / "p.git" / "a.md").exists()
    assert (tmp_path / "p.git" / "HEAD").exists()


def test_reads_files_at_several_commits(repo):
    c1 = _commit(repo, None, {"docs/a.md": b"v1", "b.md": b"b"})
    c2 = _commit(repo, c1, {"docs/a.md": b"v2", "docs/sub/c.md": b"c"})
    c3 = _commit(repo, c2, {"b.md": None})
    assert repo.read_blob(c1, "docs/a.md").data == b"v1"
    assert repo.read_blob(c2, "docs/a.md").data == b"v2"
    assert [e.path for e in repo.list_tree(c2)] == ["b.md", "docs/a.md", "docs/sub/c.md"]
    assert [e.path for e in repo.list_tree(c2, "docs")] == ["docs/a.md", "docs/sub/c.md"]
    assert repo.list_tree(c2, "missing") == []
    with pytest.raises(NotFoundError):
        repo.read_blob(c3, "b.md")


def test_cas_moves_ref_and_reports_changed_paths(repo):
    c1 = _commit(repo, None, {"a.md": b"1"})
    first = repo.compare_and_swap_ref(MAIN_REF, None, c1)
    assert first.changed_paths == ("a.md",)
    c2 = _commit(repo, c1, {"b.md": b"2"})
    update = repo.compare_and_swap_ref(MAIN_REF, c1, c2)
    assert (update.previous_commit, update.new_commit) == (c1, c2)
    assert update.changed_paths == ("b.md",)
    assert repo.resolve_commit("main") == c2


def test_stale_expected_head_is_a_typed_conflict(repo):
    c1 = _commit(repo, None, {"a.md": b"1"})
    repo.compare_and_swap_ref(MAIN_REF, None, c1)
    c2 = _commit(repo, c1, {"a.md": b"2"})
    c3 = _commit(repo, c1, {"a.md": b"3"})
    repo.compare_and_swap_ref(MAIN_REF, c1, c2)
    with pytest.raises(RefConflictError) as info:
        repo.compare_and_swap_ref(MAIN_REF, c1, c3)
    assert info.value.actual == c2
    assert repo.resolve_commit(MAIN_REF) == c2
    with pytest.raises(RefConflictError):
        repo.compare_and_swap_ref(MAIN_REF, None, c3)


def test_commit_records_author_and_trailers_and_history(repo):
    c1 = _commit(repo, None, {"a.md": b"1"}, author=ALICE)
    c2 = _commit(
        repo, c1, {"b.md": b"2"}, author=BOB, message="add b",
        trailers={"Code-Ref": "repo@abc123+dirty"},
    )
    repo.compare_and_swap_ref(MAIN_REF, None, c2)
    history = repo.history("main")
    assert [h.commit_sha for h in history] == [c2, c1]
    assert history[0].author == BOB
    assert history[0].trailers == {"Code-Ref": "repo@abc123+dirty"}
    assert [h.commit_sha for h in repo.history("main", path="a.md")] == [c1]


def test_trailer_round_trip_and_rejection():
    msg = format_message("subject\n\nbody", {"Code-Ref": "r@1", "Mdb-Op": "x"})
    assert parse_trailers(msg) == {"Code-Ref": "r@1", "Mdb-Op": "x"}
    assert parse_trailers("subject only\n") == {}
    with pytest.raises(ValueError):
        format_message("s", {"Bad: key": "v"})


def test_rejects_path_escape(repo):
    with pytest.raises(ValueError):
        _commit(repo, None, {"../evil.md": b"x"})


def test_store_creates_lists_and_opens_projects(tmp_path):
    store = MemoryStore(tmp_path / "data")
    store.create_project("alpha", ALICE)
    store.create_project("beta", ALICE)
    assert store.list_projects() == ["alpha", "beta"]
    repo = store.open_project("alpha")
    head = repo.resolve_commit("main")
    assert b"artifact_types" in repo.read_blob(head, LAYOUT_PATH).data
    with pytest.raises(ProjectExistsError):
        store.create_project("alpha", ALICE)
    with pytest.raises(NotFoundError):
        store.open_project("gamma")
    with pytest.raises(ValueError):
        store.create_project("Bad/Id", ALICE)


def _writer(path, index, count, out):
    repo = DulwichGitRepository(path)
    for k in range(count):
        while True:
            head = repo.resolve_commit(MAIN_REF)
            new = _commit(repo, head, {f"w{index}/{k}.md": b"x"})
            try:
                repo.compare_and_swap_ref(MAIN_REF, head, new)
                break
            except RefConflictError:
                continue
    out.put(index)


def test_concurrent_processes_never_lose_a_commit(tmp_path):
    repo = DulwichGitRepository.init_bare(tmp_path / "c.git")
    root = _commit(repo, None, {"README.md": b"r"})
    repo.compare_and_swap_ref(MAIN_REF, None, root)
    out = mp.get_context("spawn").Queue()
    ctx = mp.get_context("spawn")
    procs = [ctx.Process(target=_writer, args=(str(tmp_path / "c.git"), i, 15, out)) for i in range(4)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(timeout=120)
        assert p.exitcode == 0
    head = repo.resolve_commit(MAIN_REF)
    assert len(repo.list_tree(head)) == 1 + 4 * 15
    assert len(repo.history(head)) == 1 + 4 * 15
