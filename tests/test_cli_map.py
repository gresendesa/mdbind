"""The mind map in docs/cli-map must describe the real CLI."""

import importlib.util
from pathlib import Path

import typer
import yaml
from typer.testing import CliRunner

from mdbind.cli import app

FOLDER = Path(__file__).parents[1] / "docs" / "cli-map"
DATA = yaml.safe_load((FOLDER / "cli-map.yaml").read_text(encoding="utf-8"))


def _real_commands(group, prefix=""):
    for name, command in group.commands.items():
        children = getattr(command, "commands", None)
        if children is None or command.invoke_without_command:
            names = {True: set(), False: set()}
            for param in command.params:
                if param.name != "help":
                    is_option = param.param_type_name == "option"
                    names[param.required].add(param.opts[0] if is_option else param.name.upper())
            yield prefix + name, names[True], names[False]
        if children is not None:
            yield from _real_commands(command, f"{prefix}{name} ")


def test_map_lists_every_command_and_option():
    listed = [item for area in DATA["areas"] for group in area["groups"] for item in group["commands"]]
    mapped = {item["command"]: (set(item["needs"]), set(item["options"])) for item in listed}
    assert len(mapped) == len(listed)
    assert mapped == {name: (needs, options) for name, needs, options in _real_commands(typer.main.get_command(app))}
    assert DATA["subtitle"].startswith(f"{len(listed)} commands")


def test_image_is_generated_from_the_map():
    spec = importlib.util.spec_from_file_location("cli_map_render", FOLDER / "render.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert (FOLDER / "cli-map.svg").read_text(encoding="utf-8") == module.render(DATA), (
        "run: python docs/cli-map/render.py"
    )


def test_every_command_shows_its_help():
    for name, _, _ in _real_commands(typer.main.get_command(app)):
        result = CliRunner().invoke(app, [*name.split(), "--help"])
        assert result.exit_code == 0 and "Usage:" in result.output, name
