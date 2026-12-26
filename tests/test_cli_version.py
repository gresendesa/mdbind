from typer.testing import CliRunner

from mdbind import __version__
from mdbind.cli import app

runner = CliRunner()


def test_cli_version():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert f"mdb version {__version__}" in result.output


# -- B-075: pyproject.toml is the single version source ---------------------------------------

import tomllib  # noqa: E402
from pathlib import Path  # noqa: E402

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def _pyproject_version() -> str:
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]


def test_version_matches_pyproject():
    """Fails if the installed metadata and pyproject.toml diverge (reinstall after a bump)."""

    assert __version__ == _pyproject_version()
    result = runner.invoke(app, ["--version"])
    assert result.output.strip() == f"mdb version {_pyproject_version()}"


def test_version_is_not_hard_coded():
    source = (Path(__file__).resolve().parents[1] / "src/mdbind/__init__.py").read_text()
    assert "importlib.metadata" in source
    assert _pyproject_version() not in source


def test_health_reports_package_version(tmp_path):
    import pytest

    pytest.importorskip("starlette")
    pytest.importorskip("httpx")
    from starlette.testclient import TestClient

    from mdbind.platform.server import MemoryServer, ServerConfig

    client = TestClient(MemoryServer(ServerConfig(data_dir=tmp_path / "data")).app)
    assert client.get("/v1/health").json()["version"] == _pyproject_version()


def test_version_fallback_when_not_installed(monkeypatch):
    import importlib
    import importlib.metadata

    import mdbind

    def missing(name):
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", missing)
    try:
        assert importlib.reload(mdbind).__version__ == "0+unknown"
    finally:
        monkeypatch.undo()
        importlib.reload(mdbind)
