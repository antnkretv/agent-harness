"""Core test fixtures: a release of the core with its own part and modules, so a change of the kit does not touch them.

hub - required, one extension, project only. bots - several extensions merged over the layers, a silent command.
board - optional, works only in the project mode, gives the label nightly. unit - a part with a config section.
"""

import json
import shutil
import sys
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any, ClassVar

import pytest

from core.config import machine as running_machine
from core.registry.declarations import running
from tests.conftest import KIT, SRC, VERSION, Machine, Project, write_extension

HUB_FAKE: dict[str, Any] = {
    "id": "hub.fake", "implements": "hub", "description": "Fake hub", "run": "ext.py", "actions": ["file-url"],
    "settings": {
        "token": {"type": "string", "secret": True, "env": "AH_FAKE_TOKEN", "description": "Hub token"},
        "host": {"type": "string", "default": "hub.example.com", "description": "Hub host"},
    },
}
BOTS_FAKE: dict[str, Any] = {
    "id": "bots.fake", "implements": "bots", "description": "Fake bot", "run": "ext.py", "actions": ["parts"],
}

TYPES = """\
from typing import NotRequired, TypedDict


class Empty(TypedDict):
    pass


class FileUrlIn(TypedDict):
    path: str


class FileUrlOut(TypedDict):
    url: str


class PartsOut(TypedDict):
    parts: NotRequired[list[str]]
"""

HUB_CLI = """\
from core.api import cli


def show_link(command):
    args = cli.parse(command)
    result = cli.invoke("file-url", {"path": args["path"]})
    cli.write(f"link={result['data']['url']} token={args['token']}")
    return cli.NOT_CLEAN


def echo(command):
    cli.write("|".join(command.args))
    return 0
"""

UNIT_CLI = """\
from core.config import current


def unit_next(invocation):
    print(current.valid().sourced("unit.limits.size")["value"])
    return 0
"""

BOTS_CLI = """\
from core.api import cli, config


def ping(command):
    config.effective()
    return 0


def add(command):
    config.add_extension("bots", cli.parse(command)["name"])
    return 0
"""

RELEASE: dict[str, Any] = {
    "kit.json": {**KIT, "parts": ["unit"]},
    "unit/commands.json": {"title": "Unit", "commands": {"unit next": {
        "usage": "ah unit next", "description": "Print the limit", "runner": "lock", "exit": [0]}}},
    "unit/cli.py": UNIT_CLI,
    "unit/doctor.json": {},
    "unit/schemas/config.schema.json": {"properties": {"unit": {
        "type": "object", "x-layer": "stricter", "additionalProperties": False, "properties": {"limits": {
            "type": "object", "additionalProperties": False, "properties": {
                "size": {"type": "integer", "minimum": 1, "default": 3}}}}}}},
    "modules/__init__.py": "",
    "modules/hub/module.json": {
        "id": "hub", "description": "Hub", "required": True, "extensions": {"min": 1, "max": 1}, "layer": "project",
        "types": "types.py",
        "settings": {"titleMax": {"type": "int", "default": 72, "description": "Title limit"}},
        "actions": {
            "file-url": {"in": "FileUrlIn", "out": "FileUrlOut", "by": "extension", "description": "Return a file URL"},
            "parts": {"in": "Empty", "out": "PartsOut", "by": "module", "description": "Return parts of the module"}},
        "commands": {"show link": {"usage": "show link <path> --token <text>", "description": "Show a link"},
                     "echo": {"usage": "echo [-n] key=value...", "description": "Print the arguments"}}},
    "modules/hub/types.py": TYPES,
    "modules/hub/cli.py": HUB_CLI,
    "modules/hub/actions/parts.py": "def parts(i):\n    return {'status': 'success', 'data': {'parts': ['hub']}}\n",
    "modules/hub/templates/note.md": "${Title}\n\n${Body}\n\nTask: ${Key}\n",
    "modules/bots/module.json": {
        "id": "bots", "description": "Bots", "required": True, "extensions": {"min": 1, "layers": "merge"},
        "ask": "Bot extension", "types": "types.py",
        "actions": {"parts": {"in": "Empty", "out": "PartsOut", "by": "extension", "description": "Return parts of a bot"}},
        "commands": {"ping": {"usage": "ping <name>", "silent": True, "description": "Handle a signal"},
                     "add": {"usage": "add <name>", "description": "Add a bot to the local config"}}},
    "modules/bots/types.py": TYPES,
    "modules/bots/cli.py": BOTS_CLI,
    "modules/bots/extensions/plain/extension.json": {
        "id": "bots.plain", "implements": "bots", "description": "Built-in bot"},
    "modules/board/module.json": {
        "id": "board", "description": "Board", "required": False, "extensions": {"min": 0, "max": 1},
        "ask": "Board extension", "modes": ["project"], "labels": ["nightly"], "types": "types.py", "actions": {
            "get-item": {"in": "Empty", "out": "Empty", "by": "extension", "description": "Read an item"}}},
    "modules/board/types.py": TYPES,
    "modules/board/extensions/paper/extension.json": {
        "id": "board.paper", "implements": "board", "description": "List in a directory of the project",
        "settings": {"dir": {"type": "string", "default": ".", "description": "Directory of the list"},
                     "check": {"type": "string", "default": "cat list.txt", "description": "Command of the gate lines"}},
        "gates": {"lines": {"run": "settings.check", "cwd": "settings.dir", "format": "lines", "presets": ["minimal"],
                            "description": "The list is empty"}}},
}


def write_files(directory: Path, contents: Mapping[str, Any]) -> None:
    """Writes files; a value that is not a text is written as JSON."""
    for path, content in contents.items():
        target = directory / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")


class CoreProject(Project):
    """Project that enables hub.fake and bots.fake."""

    fakes: ClassVar[dict[str, dict[str, Any]]] = {"bots": BOTS_FAKE, "hub": HUB_FAKE}


@pytest.fixture(scope="session")
def release(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Release of the core under test with the part and the modules of these tests."""
    target = tmp_path_factory.mktemp("release") / VERSION
    shutil.copytree(SRC / "core", target / "core", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(SRC / "ah.py", target / "ah.py")
    write_files(target, RELEASE)
    return target


@pytest.fixture
def kit() -> dict[str, Any]:
    """kit.json of the release under test."""
    return dict(RELEASE["kit.json"])


@pytest.fixture
def cached(machine: Machine) -> Path:
    """The release in the machine cache."""
    return machine.cache / "kit" / VERSION


@pytest.fixture
def machine(machine: Machine, release: Path) -> Machine:
    """Machine whose launcher is the package of the same release."""
    machine.launcher = release
    return machine


@pytest.fixture
def bare(tmp_path: Path, machine: Machine) -> CoreProject:
    project = CoreProject(tmp_path / "repo", machine)
    project.create()
    return project


@pytest.fixture
def second_hub(bare: CoreProject) -> Path:
    """Second fake extension of hub next to hub.fake."""
    path = bare.fake("hub.other")
    write_extension(path, {**HUB_FAKE, "id": "hub.other"})
    return path


@pytest.fixture
def in_project(in_project: CoreProject, cached: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[CoreProject]:
    """The running release is the cached one: its modules are found and imported."""
    def forget() -> None:
        running.cache_clear()
        for name in [name for name in sys.modules if name.partition(".")[0] == "modules"]:
            del sys.modules[name]

    monkeypatch.setattr(running_machine, "RELEASE", cached)
    monkeypatch.syspath_prepend(str(cached))
    forget()
    yield in_project
    forget()


@pytest.fixture
def hub_cli(cached: Path) -> Callable[[str], int]:
    """Writer of cli.py of the module hub in the cached release."""
    return lambda text: (cached / "modules" / "hub" / "cli.py").write_text(text, encoding="utf-8")
