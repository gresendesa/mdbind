"""B-070 (S42-T03): records, history, and the data of each block of the dashboard."""

import copy
import re
import time
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
import yaml

from mdbind.platform.dashboard_adapter import BLOCKS, load_adapter
from mdbind.platform.dashboard_data import (
    BlockReader,
    HistoryCache,
    MetadataCache,
    Snapshot,
    file_entries,
    table_rows,
)
from mdbind.platform.git import CommitMutation, Signature
from mdbind.platform.store import LAYOUT_PATH, MAIN_REF, MemoryStore

REPO_ROOT = Path(__file__).resolve().parents[1]
ANA, RUI = Signature("Ana", "ana@example.com"), Signature("Rui", "rui@example.com")
TODAY = date(2026, 12, 29)  # a Tuesday
LAYOUT = {"layout_version": 1, "artifact_types": {
    "C": {"directory": "cards", "id_format": "C-{n:03d}"}, "RUN": {"directory": "runs", "id_format": "RUN-{year}-{n:02d}"}}}
ADAPTER = {
    "interface": 1,
    "statuses": {
        "idea": {"meaning": "waiting", "label": "Idea"}, "work": {"meaning": "active", "label": "Work"},
        "stuck": {"meaning": "blocked", "label": "Stuck"}, "check": {"meaning": "done", "label": "Check"},
        "ready": {"meaning": "done", "label": "Ready"}, "no": {"meaning": "dropped", "label": "No"},
    },
    "fields": {"weight": {"label": "Weight"}},
    "sources": {
        "cards": {"artifacts": "C"},
        "waiting": {"artifacts": "C", "where": {"status": ["idea"]}, "sort": ["weight", "-id"]},
        "lost": {"artifacts": "C", "where": {"status": None}},
        "run": {"artifacts": "RUN", "title": ["goal"], "sort": ["-id"], "limit": 1},
        "steps": {"rows_of": "run", "columns": {"id": ["Step"], "status": ["Status"], "title": ["What"]},
                  "values": {"[x]": "ready", "[ ]": "idea"}},
        "log": {"records": "log.md", "id": "DEC", "title": ["Decision"]},
    },
    "pages": [{"id": "all", "title": "All", "blocks": [{"block": "progress", "source": "cards"}]}],
}


def seconds(day: str) -> int:
    return int(datetime.fromisoformat(day + "T12:00").replace(tzinfo=timezone.utc).timestamp())


def card(card_id, title="Card", extra="", **meta) -> bytes:
    dumped = yaml.safe_dump({"section": card_id, **meta}, sort_keys=False)
    return f"# {card_id} - {title}\n\n```yaml\n{dumped}```\n\n{extra}".encode()


class Memory:
    def __init__(self, tmp_path, layout=LAYOUT):
        self.repo = MemoryStore(tmp_path / "data").create_project("demo", ANA, layout=layout)
        self.metadata = MetadataCache()
        self.histories = HistoryCache(self.metadata)

    def commit(self, day, files, author=ANA):
        head = self.repo.resolve_commit(MAIN_REF)
        new = self.repo.create_commit(CommitMutation(
            parent_commit=head, message="x", files=files, author=author, timestamp=seconds(day)))
        self.repo.compare_and_swap_ref(MAIN_REF, head, new)
        return new

    def reader(self, today=TODAY, **changes):
        adapter = load_adapter(yaml.safe_dump({**copy.deepcopy(ADAPTER), **changes}).encode())
        assert not adapter.problems, adapter.problems
        head = self.repo.resolve_commit(MAIN_REF)
        return BlockReader(adapter, Snapshot(self.repo, head, self.metadata), self.histories.get(self.repo, head), today)


@pytest.fixture()
def memory(tmp_path):
    return Memory(tmp_path)


@pytest.fixture()
def team(memory):
    """Cards with a known history."""

    def move(day, card_id, status, author=ANA, **meta):
        memory.commit(day, {f"cards/{card_id}.md": card(card_id, f"Card {card_id[-1]}", status=status, **meta)}, author)

    move("2026-12-01", "C-001", "idea", weight=2)
    move("2026-12-07", "C-001", "work", weight=2)
    move("2026-12-11", "C-001", "check", weight=2)
    move("2026-12-14", "C-001", "ready", weight=2)  # two statuses mean done: it ended on day 11
    move("2026-12-10", "C-002", "idea", owner="Rui")
    move("2026-12-15", "C-002", "work", RUI, owner="Rui")
    move("2026-12-20", "C-002", "stuck", RUI, owner="Rui")
    move("2026-12-22", "C-003", "ready")  # already finished when it entered
    move("2026-12-23", "C-004", "idea", weight=1, needs=["C-001", "C-002", "C-099", "C-005"])
    memory.commit("2026-12-24", {"cards/C-005.md": b"# C-005 - Old card\n\n- Status: done\n"})
    memory.commit("2026-12-28", {"cards/C-006.md": card("C-006", "New", status="martian", owner="Ana")})
    return memory


def ids(records):
    return [r.id for r in records]


def test_every_block_of_the_contract_has_data(team):
    reader = team.reader()
    for name in BLOCKS:
        assert callable(getattr(reader, f"_block_{name}")), name


def test_records_without_a_known_status_are_never_pending(team):
    data = team.reader().block({"block": "progress", "source": "cards"})
    assert data["total"] == 6
    assert data["counts"] == {"waiting": 1, "active": 0, "blocked": 1, "done": 2, "dropped": 0, "unknown": 2}
    assert ids(team.reader().records("lost")) == ["C-005"]
    old = team.reader().artifact("C-005")
    assert old.metadata == "missing" and old.title == "Old card"


def test_board_limits_and_cards_that_stopped(team):
    spec = {"block": "board", "source": "cards", "columns": ["idea", "work", "stuck", "ready"], "stale_days": 7,
            "limits": {"idea": 1, "stuck": 1}}
    data = team.reader().block(spec)
    columns = {c["status"]: c for c in data["columns"]}
    assert ids(i["record"] for i in columns["ready"]["items"]) == ["C-003", "C-001"]  # the latest first
    assert columns["stuck"]["items"][0] == {"record": team.reader().artifact("C-002"), "days": 9, "stale": True}
    assert not columns["idea"]["items"][0]["stale"] and data["stale"] == 1  # what waits did not stop
    assert not any(c["over"] for c in data["columns"])
    assert ids(data["unplaced"]) == ["C-005", "C-006"]
    team.commit("2026-12-28", {"cards/C-007.md": card("C-007", status="stuck")})
    assert {c["status"]: c["over"] for c in team.reader().block(spec)["columns"]}["stuck"]


def test_limits_come_from_the_rules_of_the_project(team):
    spec = {"block": "board", "source": "cards", "columns": ["work", "stuck"],
            "limits": {"file": "RULES.md", "section": "flow", "field": "wip"}}
    assert team.reader().block(spec)["limits_readable"] is False
    rules = "# Rules\n\n## Flow\n\n```yaml\nsection: flow\nwip: {work: 3, stuck: many}\n```\n"
    team.commit("2026-12-28", {"RULES.md": rules.encode()})
    data = team.reader().block(spec)
    assert data["limits_readable"] and [c["limit"] for c in data["columns"]] == [3, None]


def test_times_come_only_from_what_git_tells(team):
    reader = team.reader()
    days = reader.block({"block": "bars", "source": "cards", "measure": "days_to_finish"})
    assert [(b["record"].id, b["value"]) for b in days["bars"]] == [("C-001", 4)] and days["unknown"] == 1
    weeks = reader.block({"block": "bars", "source": "cards", "measure": "finished_by_week", "weeks": 4})
    assert [(b["week"].isoformat(), b["value"]) for b in weeks["bars"]] == [
        ("2026-12-07", 1), ("2026-12-14", 0), ("2026-12-21", 0), ("2026-12-28", 0)]
    assert weeks["bars"][-1]["current"] and weeks["unknown"] == 1
    assert reader.measure({"median_days": "cards", "from": "work", "to": "check"}) == 4
    assert reader.measure({"median_days": "cards", "from": "stuck", "to": "ready"}) is None
    assert [(p["status"], p["days"], p["current"]) for p in reader.path_of("C-002")] == [
        ("idea", 5, False), ("work", 5, False), ("stuck", 9, True)]


def test_old_work_written_down_today_did_not_finish_today(team):
    """The first status of an old record is a note about the past, not something that happened."""

    team.commit("2026-12-20", {"cards/C-020.md": card("C-020"), "cards/C-021.md": card("C-021")})
    team.commit("2026-12-29", {"cards/C-020.md": card("C-020", status="ready"), "cards/C-021.md": card("C-021", status="work")})
    reader = team.reader()
    weeks = reader.block({"block": "bars", "source": "cards", "measure": "finished_by_week", "weeks": 4})
    assert weeks["bars"][-1]["value"] == 0 and weeks["unknown"] == 2
    told = reader.block({"block": "changes", "source": "cards", "days": 1})
    assert ids(i["change"] for i in told["items"]) == ["C-021"] and told["texts"] == 1
    assert [(p["status"], p["since"] and p["since"].isoformat(), p["days"]) for p in reader.path_of("C-020")] == [
        (None, "2026-12-20", None), ("ready", None, None)]
    team.commit("2026-12-29", {"cards/C-021.md": card("C-021", status="ready")})
    assert team.reader().block({"block": "bars", "source": "cards", "measure": "finished_by_week", "weeks": 4})["bars"][-1]["value"] == 1


def test_a_card_that_came_back_is_not_finished(team):
    team.commit("2026-12-27", {"cards/C-001.md": card("C-001", status="work")})
    data = team.reader().block({"block": "bars", "source": "cards", "measure": "days_to_finish"})
    assert data["empty"] and data["unknown"] == 1


def test_list_groups_order_and_dependencies(team):
    team.commit("2026-12-28", {"cards/C-007.md": card("C-007", status="idea", weight=1),
                               "cards/C-008.md": card("C-008", status="idea")})
    data = team.reader().block({"block": "list", "source": "waiting", "group_by": "weight", "waits_for": "needs"})
    assert [(g["value"], ids(i["record"] for i in g["items"])) for g in data["groups"]] == [
        (1, ["C-007", "C-004"]), (None, ["C-008"])]
    waits = data["groups"][0]["items"][1]
    assert ids(waits["waits"]) == ["C-002"] and waits["unknown"] == ["C-099", "C-005"]


def test_changes_are_facts_in_plain_order(team):
    team.commit("2026-12-28", {"cards/C-004.md": card("C-004", "Card 4", status="idea", weight=3)}, RUI)
    team.commit("2026-12-28", {"cards/C-004.md": card("C-004", "Card 4", "new text", status="idea", weight=3, color="red")})
    team.commit("2026-12-29", {"cards/C-006.md": None})
    data = team.reader().block({"block": "changes", "days": 7})
    told = [(i["change"].id, i["change"].kind, i["fields"]) for i in data["items"]]
    assert told[:3] == [("C-006", "removed", {}), ("C-004", "changed", {"weight": (1, 3)}), ("C-006", "created", {})]
    assert data["items"][1]["change"].author == "Rui" and data["texts"] == 1
    assert data["items"][0]["record"] is None
    assert min(i["change"].day for i in data["items"]) == date(2026, 12, 23)  # 7 days, today included


def test_people_have_only_open_work(team):
    data = team.reader().block({"block": "people", "source": "cards", "field": "owner"})
    assert [(p["name"], ids(p["records"])) for p in data["people"]] == [("Ana", ["C-006"]), ("Rui", ["C-002"])]
    assert data["nobody"] == 1  # C-004; C-005 has no metadata, so it tells nothing


STEPS = """## Goal

Harvest before the rain.

## Steps

| Step | Status | What |
|------|--------|------|
| S-1  | [x]    | Cut \\| tie |
| S-2  | work   | Carry |
| S-3  | [ ]    | Store |

```
| Step | Status |
| S-9  | [x]    |
```
"""


def test_rows_of_the_current_run_and_its_deadline(memory):
    def run_file(run_id, text="", **meta):
        return {f"runs/{run_id}.md": card(run_id, "", text, **meta)}

    memory.commit("2026-12-01", run_file("RUN-2026-01", status="work", goal="First", begun="2026-12-01"))
    memory.commit("2026-12-04", run_file("RUN-2026-01", status="ready", goal="First", begun="2026-12-01"))
    memory.commit("2026-12-27", run_file("RUN-2026-02", STEPS.replace("[x]", "[ ]"), status="work", goal="Harvest"))
    memory.commit("2026-12-28", run_file("RUN-2026-02", STEPS, status="work", goal="Harvest"))
    page = {"id": "run", "title": "Run", "about": "run", "headline": "{title}: {done} of {all}",
            "values": {"done": {"count": "steps", "where": {"status": "ready"}}, "all": {"count": "steps"}},
            "blocks": [{"block": "progress", "source": "steps"}]}
    reader = memory.reader(pages=[page])
    assert reader.values(page) == {"done": 1, "all": 3, "title": "Harvest"}
    steps = reader.block(page["blocks"][0])
    assert [(r.id, r.title, r.meaning) for r in steps["records"]] == [
        ("S-1", "Cut | tie", "done"), ("S-2", "Carry", "active"), ("S-3", "Store", "waiting")]
    deadline = {"block": "deadline", "source": "run", "end": "until", "start": "begun"}
    data = reader.block(deadline)
    assert data["end"] is None and data["days_left"] is None and data["past_days"] == [3]
    assert reader.block({"block": "changes", "source": "run"})["items"][0]["rows_finished"] == 1
    assert reader.block({"block": "text", "source": "run", "section": ["Focus", "goal"]})["text"] == "Harvest before the rain."
    memory.commit("2026-12-29", run_file("RUN-2026-02", STEPS, status="work", goal="Harvest", until=date(2026, 12, 31)))
    assert memory.reader().block(deadline)["days_left"] == 2


def test_empty_projects_answer_every_block(memory):
    reader = memory.reader()
    for spec in [
        {"block": "number", "label": "x", "value": {"median_days": "cards", "from": "idea", "to": "ready"}},
        {"block": "progress", "source": "steps"}, {"block": "list", "source": "cards", "group_by": "weight"},
        {"block": "board", "source": "cards", "columns": ["idea"]}, {"block": "timeline", "source": "log", "date": "date"},
        {"block": "bars", "source": "cards", "measure": "days_to_finish"}, {"block": "changes"},
        {"block": "bars", "source": "cards", "measure": "finished_by_week"},
        {"block": "people", "source": "cards", "field": "owner"}, {"block": "deadline", "source": "run", "end": "until"},
        {"block": "alert", "when": {"count": "cards"}, "text": "x"}, {"block": "document", "file": "log.md"},
        {"block": "text", "source": "run", "section": ["Goal"]},
    ]:
        assert reader.block(spec)["empty"], spec


# -- records of one file ---------------------------------------------------------------------------


def test_the_three_forms_of_a_list_of_records():
    bullets = ("- ID: DEC-XXX\n- Date:\n\n---\n\n- ID: DEC-002\n- Date: 2026-12-02\n- Decision:\n  1. Use bees. They work.\n"
               "  2. No poison.\n- Files affected: a\n\n---\n\n- ID: DEC-001\n- Date: 2026-12-01\n- Decision: Plant.\n\n## End\n\ntext\n")
    first, second = file_entries(bullets, "DEC", ["Decision"])
    assert (first["id"], first["title"], first["date"]) == ("DEC-002", "Use bees", "2026-12-02")
    assert "No poison" in first["body"] and second["title"] == "Plant" and "text" not in second["body"]
    sections = "# Log\n\n### DEC-001 - Bees\n\n```yaml\nsection: log.DEC-001\nid: DEC-001\ndate: 2026-12-01\n```\n\nThey work.\n\n#### More\n\nyes\n\n### Other\n"
    (entry,) = file_entries(sections, "DEC", [])
    assert (entry["id"], entry["title"], entry["date"]) == ("DEC-001", "Bees", "2026-12-01") and entry["body"].endswith("yes")
    (entry,) = file_entries("* **DEC-001 (2026-12-01):** Started. More.\n  And more.\n", "DEC", [])
    assert (entry["title"], entry["date"]) == ("Started", "2026-12-01") and "And more" in entry["body"]


def test_rows_in_several_tables_are_one():
    text = "| Task | Title |\n|--|--|\n| T-1 | One |\n\n| Task | Status |\n|--|--|\n| T-1 | done |\n| T-2 | [ ] |\n"
    columns = {"id": ["Task"], "title": ["Title"], "status": ["Status"]}
    assert table_rows(text, columns, {"[ ]": "todo"}) == [
        {"id": "T-1", "title": "One", "status": "done"}, {"id": "T-2", "status": "todo"}]


# -- history ---------------------------------------------------------------------------------------


def test_history_read_in_steps_equals_history_read_at_once(team):
    for n in range(4):
        team.reader()  # keeps the history of this commit
        team.commit("2026-12-29", {"cards/C-004.md": card("C-004", status=["idea", "work"][n % 2])})
    head = team.repo.resolve_commit(MAIN_REF)
    fresh = HistoryCache(MetadataCache()).get(team.repo, head)
    assert team.histories.get(team.repo, head) == fresh and len(fresh.changes) == 15


def test_a_long_history_starts_where_it_can(team):
    head = team.repo.resolve_commit(MAIN_REF)
    short = HistoryCache(MetadataCache(), max_commits=3).get(team.repo, head)
    assert short.truncated and [c.id for c in short.changes] == ["C-004", "C-005", "C-006"]
    assert short.periods("C-002") == []  # unknown, and never "today"
    team.commit("2026-12-29", {"cards/C-002.md": card("C-002", status="ready")})
    head = team.repo.resolve_commit(MAIN_REF)
    short = HistoryCache(MetadataCache(), max_commits=2).get(team.repo, head)
    assert short.periods("C-002") == [("stuck", None), ("ready", date(2026, 12, 29))]


def test_an_imported_history_without_a_layout_keeps_its_dates(tmp_path):
    memory = Memory(tmp_path, layout={"layout_version": 1, "artifact_types": {}})
    memory.commit("2026-12-01", {LAYOUT_PATH: None, "cards/C-001.md": card("C-001", status="idea")})
    memory.commit("2026-12-05", {"cards/C-001.md": card("C-001", status="work")})
    memory.commit("2026-12-29", {LAYOUT_PATH: yaml.safe_dump(LAYOUT).encode()})
    head = memory.repo.resolve_commit(MAIN_REF)
    history = memory.histories.get(memory.repo, head)
    assert [(c.kind, c.day.day) for c in history.changes] == [("created", 1), ("changed", 5)]


def test_a_change_of_layout_adds_the_new_artifacts(team):
    team.reader()
    layout = copy.deepcopy(LAYOUT)
    layout["artifact_types"]["N"] = {"directory": "notes"}
    team.commit("2026-12-28", {"notes/N-1.md": card("N-1", status="idea")})
    team.commit("2026-12-29", {LAYOUT_PATH: yaml.safe_dump(layout).encode()})
    assert [c.id for c in team.reader().history.changes][-1] == "N-1"
    assert len(team.reader().history.changes) == 12  # the others did not change


# -- hostile content -------------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "# C-001 " + " " * 200_000 + "x",
    "# C-001\n" + "- ID: DEC-1" + " " * 200_000 + "x\n",
    "# C-001\n" + "- ID: DEC-1\n" * 20_000,
    "# C-001\n" + "| Step | Status |\n" * 20_000,
    "# C-001\n" + "|" * 200_000,
    "# C-001\n" + "* **DEC-1" * 20_000,
    "# C-001\n" + "### DEC-1\n\n```yaml\n" * 10_000,
    "# C-001\n" + "`" * 200_000,
    "# C-001\n" + "* **DEC-1:** x\n" + "  y\n" * 50_000,
    "# C-001\n" + "- a: " * 50_000,
])
def test_hostile_texts_do_not_stop_the_server(text):
    start = time.monotonic()
    file_entries(text, "DEC", ["Decision"])
    table_rows(text, {"id": ["Step"], "status": ["Status"]}, {})
    assert time.monotonic() - start < 3


def test_metadata_that_grows_and_broken_files_are_shown(memory):
    bomb = "a: &a [x, x, x, x, x, x, x, x, x]\n" + "".join(
        f"{chr(98 + n)}: &{chr(98 + n)} [{', '.join(['*' + chr(97 + n)] * 9)}]\n" for n in range(12))
    memory.commit("2026-12-28", {
        "cards/C-001.md": f"# C-001 - Bomb\n\n```yaml\nsection: C-001\nstatus: idea\n{bomb}title: *m\nowner: *m\n```\n".encode(),
        "cards/C-002.md": b"# C-002 - Broken\n\n```yaml\nsection: C-002\nstatus: [idea\n```\n",
        "cards/C-003.md": b"\xff\xfe\x00# not text",
        "cards/C-004.md": b"",
        "cards/C-005.md": card("C-005", status=["idea"], weight={"a": 1}),
    })
    start = time.monotonic()
    reader = memory.reader()
    counts = reader.block({"block": "progress", "source": "cards"})["counts"]
    assert counts["waiting"] == 1 and counts["unknown"] == 4
    assert [reader.artifact(f"C-00{n}").metadata for n in range(1, 5)] == ["ok", "invalid", "missing", "missing"]
    for spec in ({"block": "list", "source": "cards", "group_by": "weight"}, {"block": "people", "source": "cards", "field": "owner"},
                 {"block": "board", "source": "cards", "columns": ["idea"]}):
        reader.block(spec)
    assert time.monotonic() - start < 3


# -- the real memory of this project ---------------------------------------------------------------


def test_numbers_equal_a_direct_count_over_the_files(tmp_path):
    folder = REPO_ROOT / "scrum"
    files = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file() and p.suffix in (".md", ".json")}
    direct: dict[str, int] = {}
    for path in (folder / "backlog").glob("B-*.md"):
        block = re.search(r"^```yaml\n(.*?)^```", path.read_text(encoding="utf-8"), re.S | re.M)
        status = re.search(r"^status: (\w+)", block.group(1), re.M) if block else None
        key = status.group(1) if status else "unknown"
        direct[key] = direct.get(key, 0) + 1
    layout = {"layout_version": 1, "artifact_types": {"B": {"directory": "backlog"}, "SPR": {"directory": "sprint"}}}
    repo = MemoryStore(tmp_path / "data").create_project("mdbind", ANA, layout=layout, files=files)
    statuses = {"todo": "waiting", "doing": "active", "blocked": "blocked", "done": "done", "obsolete": "dropped"}
    adapter = load_adapter(yaml.safe_dump({
        "interface": 1, "statuses": {s: {"meaning": m, "label": s} for s, m in statuses.items()},
        "sources": {"items": {"artifacts": "B"}},
        "pages": [{"id": "x", "title": "x", "blocks": [{"block": "progress", "source": "items"}]}]}).encode())
    head, cache = repo.resolve_commit(MAIN_REF), MetadataCache()
    reader = BlockReader(adapter, Snapshot(repo, head, cache), HistoryCache(cache).get(repo, head), TODAY)
    data = reader.block({"block": "progress", "source": "items"})
    assert data["total"] == len(list((folder / "backlog").glob("B-*.md")))
    assert {k: v for k, v in data["counts"].items() if v} == {statuses.get(k, k): v for k, v in direct.items()}
