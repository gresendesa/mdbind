"""B-073: validation that reuses parsed files gives the results of a full one."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from mdbind import cli, schema_validation
from mdbind.index import index_repository
from mdbind.platform import validation
from mdbind.platform.commands import CommandRequest
from mdbind.platform.git import Signature
from mdbind.platform import sandbox
from mdbind.platform.parsed_files import ParsedFileCache
from mdbind.platform.service import MemoryCommandService
from mdbind.platform.store import MAIN_REF, MemoryStore
from mdbind.platform.validation import _errors_for_tree, _materialize

from .validation_corpus import CORPUS, base_files, random_edits, section

ALICE = Signature("Alice", "alice@example.com")
LAYOUT = {"layout_version": 1, "artifact_types": {"B": {"directory": "backlog", "id_format": "B-{n:03d}"}}}


def _reachable_files_1x(graph, constitution_path: Path, extra_roots=()) -> set[Path]:
    """The conformity traversal as it was before B-073 (reference)."""

    queue = [constitution_path.resolve(), *(root.resolve() for root in extra_roots)]
    reachable = set(queue)
    while queue:
        current = queue.pop(0)
        for sec in [s for s in graph.index.sections.values() if Path(s.file_path).resolve() == current]:
            for directive in sec.directives:
                if directive.type in ("ref", "include"):
                    target = directive.target_uri.split("#", 1)[0]
                    if target:
                        file = Path(target).resolve()
                        if file.exists() and file not in reachable:
                            reachable.add(file)
                            queue.append(file)
    return reachable


def full(files, work_dir) -> frozenset[str]:
    """Reference: nothing reused, 1.x conformity traversal."""

    schema_validation._parse_schema_text.cache_clear()
    schema_validation._schema_problem.cache_clear()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(cli, "_reachable_files", _reachable_files_1x)
        return _errors_for_tree(files, work_dir)


def outcome(function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001 - unexpected errors must be equal too
        return type(exc).__name__


def test_corpus_has_the_expected_errors_and_equal_results(tmp_path):
    cache = ParsedFileCache()
    for _ in range(2):  # second round: everything comes from the cache
        for name, (files, expected) in CORPUS.items():
            reference = full(files, tmp_path)
            types = {error[1:error.index("]")] for error in reference}
            assert expected <= types and (expected or not types), (name, reference)
            assert _errors_for_tree(files, tmp_path, cache) == reference, name
            assert not any("mdb-validate-" in error for error in reference), (name, reference)


def _differences(work_dir, seeds, steps) -> int:
    different = 0
    for seed in seeds:
        cache = ParsedFileCache()
        for files in random_edits(seed, steps):
            different += outcome(full, files, work_dir) != outcome(_errors_for_tree, files, work_dir, cache)
    return different


@pytest.mark.parametrize("seed", range(8))
def test_random_edits_give_the_results_of_a_full_validation(tmp_path, seed):
    assert _differences(tmp_path, [seed], 40) == 0


@pytest.mark.parametrize("ignored", ["relative", "content_hash"])
def test_equivalence_tests_notice_an_incomplete_key(tmp_path, monkeypatch, ignored):
    original = ParsedFileCache._key

    def incomplete(base, relative, content_hash):
        parts = {"relative": relative, "content_hash": content_hash, ignored: ""}
        return original(base, parts["relative"], parts["content_hash"])

    monkeypatch.setattr(ParsedFileCache, "_key", staticmethod(incomplete))
    assert _differences(tmp_path, range(2), 30) > 0


def test_edit_that_breaks_a_reference_of_an_unchanged_file(tmp_path):
    cache = ParsedFileCache()
    files = base_files()
    assert _errors_for_tree(files, tmp_path, cache) == frozenset()
    files["scrum/b.md"] = section("other").encode()
    parses = cache.parses
    errors = _errors_for_tree(files, tmp_path, cache)
    assert cache.parses == parses + 1
    assert "[broken_ref] scrum/a.md#a: target 'scrum/b.md#b' not found in index" in errors


def test_link_to_the_checkout_itself_is_a_stable_error(tmp_path):
    files = {**base_files(), "scrum/b.md": section("b", body="[@ref](..#x)").encode()}
    assert _errors_for_tree(files, tmp_path) == _errors_for_tree(files, tmp_path)


def _checkout(tmp_path, name, files) -> Path:
    root = tmp_path / name
    root.mkdir()
    _materialize(files, root)
    return root


def test_reused_sections_are_equal_and_never_shared(tmp_path):
    files = {**base_files(), "scrum/b.md": CORPUS["outside_links"][0]["scrum/b.md"]}
    first, second = _checkout(tmp_path, "one", files), _checkout(tmp_path, "two", files)
    cache = ParsedFileCache()
    index_repository(first, no_cache=True, parsed_files=cache)
    parses = cache.parses
    for _ in range(2):
        reused = index_repository(second, no_cache=True, parsed_files=cache)
        assert reused == index_repository(second, no_cache=True)
        assert str(first) not in repr(reused)
        for sec in reused.index.sections.values():  # a careless caller
            sec.metadata.clear()
            sec.directives.clear()
            sec.uri = "changed"
    assert cache.parses == parses


def test_parse_errors_are_not_stored(tmp_path):
    cache = ParsedFileCache()
    files = CORPUS["duplicate_id"][0]
    before = _errors_for_tree(files, tmp_path, cache)
    assert before == _errors_for_tree(files, tmp_path, cache) == full(files, tmp_path)
    assert any("scrum/b.md" in error for error in before)


def test_cache_size_is_limited(tmp_path):
    root = _checkout(tmp_path, "one", {f"f{i}.md": section(f"s{i}", body="[@ref](#x)").encode() for i in range(50)})
    cache = ParsedFileCache(max_bytes=8_000)
    graph = index_repository(root, no_cache=True, parsed_files=cache)
    assert graph == index_repository(root, no_cache=True)
    assert 0 < len(cache) < 50 and 0 < cache.size <= 8_000
    # the most recent file is kept, the oldest one was dropped
    parses = cache.parses
    last, first = sorted(root.glob("*.md"))[-1], sorted(root.glob("*.md"))[0]
    from mdbind.cache import file_hash

    cache.parse(root, last, file_hash(last))
    assert cache.parses == parses
    cache.parse(root, first, file_hash(first))
    assert cache.parses == parses + 1

    tiny = ParsedFileCache(max_bytes=10)
    index_repository(root, no_cache=True, parsed_files=tiny)
    assert len(tiny) == tiny.size == 0


def test_schema_document_is_checked_once_per_content(tmp_path, monkeypatch):
    from jsonschema import Draft202012Validator

    schema_validation._schema_problem.cache_clear()
    monkeypatch.setattr(sandbox, "_run", lambda name, *args: sandbox._WORK[name](*args))  # here, to count the calls
    calls = []
    original = Draft202012Validator.check_schema
    monkeypatch.setattr(Draft202012Validator, "check_schema", lambda schema: calls.append(1) or original(schema))
    files = base_files()
    _errors_for_tree(files, tmp_path)
    assert len(calls) == 1  # two sections use it
    files["scrum/schema/s.json"] = b'{"type": "nope"}'
    errors = _errors_for_tree(files, tmp_path)
    assert len(calls) == 2 and sum("schema_invalid" in error for error in errors) == 2


def test_the_server_never_requests_a_web_schema(tmp_path, monkeypatch):
    """The local ``mdb validate`` does; on the server, whoever writes a memory would choose the address."""

    import urllib.request

    asked = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: asked.append(a))
    files = {**base_files(), "scrum/a.md": section("a", "schema: http://example.test/s.json",
                                                  body="[@ref](b.md#b)").encode()}
    cache = ParsedFileCache()
    for _ in range(2):
        assert {e[1:e.index("]")] for e in _errors_for_tree(files, tmp_path, cache)} - {"broken_ref"} == {"schema_not_allowed"}
    assert asked == []


def _item(title: str, body: str = "") -> bytes:
    return section(title, "status: todo", body=body).encode()


def test_first_write_after_a_restart_parses_each_file_once(tmp_path):
    files = {f"backlog/B-{n:03d}.md": _item(f"B-{n:03d}") for n in range(1, 21)}
    MemoryStore(tmp_path / "data").create_project("demo", ALICE, layout=LAYOUT, files=files)
    service = MemoryCommandService(MemoryStore(tmp_path / "data"))  # as after a restart
    repo = service.store.open_project("demo")
    parent = repo.head(MAIN_REF)
    candidate = {**validation.read_tree(repo, parent), "backlog/B-001.md": _item("B-001", "changed")}
    service.validator.check(repo, parent, candidate)
    assert service.parsed_files.parses == 21  # 20 files, and the new content of one

    # a graph read of the same commit parses nothing
    result = service.execute(CommandRequest("memory.context", {"project": "demo", "uri": "B-002"}, author=ALICE))
    assert result.error is None, result.error
    assert service.parsed_files.parses == 21


def test_simultaneous_projects_never_see_each_other(tmp_path):
    """Same paths, different contents and errors, one shared cache."""

    cache, problems = ParsedFileCache(max_bytes=20_000), []

    def work(name: str) -> None:
        try:
            for step in range(25):
                files = base_files()
                files["scrum/b.md"] = section("b", body=f"[@ref](missing-{name}-{step % 3}.md#x)").encode()
                errors = _errors_for_tree(files, tmp_path / "tmp", cache)
                assert errors == {
                    f"[broken_ref] scrum/b.md#b: target 'scrum/missing-{name}-{step % 3}.md#x' not found in index"
                }
        except BaseException as exc:  # noqa: BLE001 - reported by the main thread
            problems.append(exc)

    threads = [threading.Thread(target=work, args=(f"p{n}",)) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not problems
