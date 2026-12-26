"""S34-T03: characterization of the 1.x graph read commands (``--json``).

The golden file was recorded *before* the JSON builders moved from ``cli.py``
to :mod:`mdbind.graph_queries`; the CLI output must stay byte-identical. The
fixture is copied to a temporary directory and its path is replaced by
``<ROOT>`` so the golden data does not depend on the machine.
"""

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from mdbind.cli import app

FIXTURES = Path(__file__).parent / "fixtures"
GOLDEN = FIXTURES / "graph_queries_golden.json"
runner = CliRunner()

# name -> argv; '{root}' is the copied fixture directory
CASES = {
    "context-intro": ["context", "{root}/intro.md#intro", "--root", "{root}", "--json"],
    "context-conceito-a": ["context", "{root}/conceitos.md#conceito-a", "--root", "{root}", "--json"],
    "backlinks-conceito-a": ["backlinks", "{root}/conceitos.md#conceito-a", "--root", "{root}", "--json"],
    "backlinks-detalhe": ["backlinks", "{root}/sub/detalhe.md#detalhe", "--root", "{root}", "--json"],
    "impact-detalhe": ["impact", "{root}/sub/detalhe.md#detalhe", "--root", "{root}", "--json"],
    "impact-intro": ["impact", "{root}/intro.md#intro", "--root", "{root}", "--json"],
    "tree-intro": ["tree", "{root}/intro.md#intro", "--root", "{root}", "--json"],
    "tree-intro-depth1": ["tree", "{root}/intro.md#intro", "--root", "{root}", "--depth", "1", "--json"],
    "tree-detalhe-refs": ["tree", "{root}/sub/detalhe.md#detalhe", "--root", "{root}", "--refs", "--json"],
    "query-and-not": ["query", "section~=conceito AND NOT section=conceito-b", "--root", "{root}", "--json"],
    "query-or-paren": ["query", "(section=intro OR heading~=detalhe)", "--root", "{root}", "--json"],
    "query-path-regex": ["query", "path~=/sub/", "--root", "{root}", "--json"],
    "query-empty": ["query", "", "--root", "{root}", "--json"],
    "get-intro": ["get", "{root}/intro.md#intro", "--json"],
}


def _run(root: Path, argv: list[str]) -> dict:
    args = [a.replace("{root}", str(root)) for a in argv]
    result = runner.invoke(app, args)
    return {
        "exit_code": result.exit_code,
        "output": result.output.replace(str(root), "<ROOT>"),
    }


def _outputs(root: Path) -> dict:
    return {name: _run(root, argv) for name, argv in CASES.items()}


@pytest.fixture()
def repo(tmp_path):
    root = tmp_path / "repo"
    shutil.copytree(FIXTURES / "repo", root)
    return root


def test_graph_read_json_is_unchanged(repo):
    expected = json.loads(GOLDEN.read_text(encoding="utf-8"))
    actual = _outputs(repo)
    assert set(actual) == set(expected)
    for name in CASES:
        assert actual[name] == expected[name], name


def test_query_invalid_regex_message_is_unchanged(repo):
    result = runner.invoke(app, ["query", "title~=/[/", "--root", str(repo), "--json"])
    assert result.exit_code == 1
    assert "Error parsing expression: invalid regex:" in result.output


if __name__ == "__main__":  # regenerate the golden file (only before an intended change)
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        shutil.copytree(FIXTURES / "repo", root)
        GOLDEN.write_text(json.dumps(_outputs(root), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
