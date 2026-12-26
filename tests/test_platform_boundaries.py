import json

from mdbind.platform import (
    ArtifactIdentity,
    CommandResult,
    MemoryIdentity,
    Projection,
    RepositoryIdentity,
    ValidationReport,
)


def _artifact(memory_id: str, branch: str) -> ArtifactIdentity:
    repository = RepositoryIdentity("repo:mdbind")
    memory = MemoryIdentity(repository, memory_id, branch)
    return ArtifactIdentity(memory, "B-001")


def test_local_artifact_ids_remain_distinct_across_memories() -> None:
    feature = _artifact("BR-001", "feature-auth")
    infrastructure = _artifact("BR-002", "infrastructure")

    assert feature != infrastructure
    assert {feature.canonical, infrastructure.canonical} == {
        "BR-001/B-001",
        "BR-002/B-001",
    }


def test_command_result_has_deterministic_json_envelope() -> None:
    result = CommandResult(
        command="artifact.update",
        identities=(_artifact("BR-002", "infrastructure"),),
        affected_files=("scrum/backlog/B-001.md",),
        previous_commit="a" * 40,
        new_commit="b" * 40,
        validation=ValidationReport(valid=True),
    )

    payload = result.to_dict()
    assert payload["identities"] == ["mdb://BR-002/B-001"]
    assert json.loads(json.dumps(payload, sort_keys=True)) == payload


def test_projection_port_has_no_authoritative_write_method() -> None:
    assert set(Projection.__dict__) >= {"rebuild", "status", "locate"}
    assert "write" not in Projection.__dict__
    assert "update" not in Projection.__dict__


def test_1x_cli_loads_no_server_dependencies() -> None:
    """`import mdbind.cli` (and the graph builders) must not load Starlette, uvicorn, or MCP."""

    import subprocess
    import sys

    code = (
        "import sys, mdbind.cli, mdbind.graph_queries, mdbind.platform; "
        "bad = [m for m in ('starlette', 'uvicorn', 'mcp', 'mcp_types') if m in sys.modules]; "
        "print(','.join(bad))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == ""
