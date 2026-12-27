"""Programs pinned by enabled extensions and their place in the machine cache."""

import json
import os
import shutil
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..lib import process
from . import machine
from .effective import Config


@dataclass(frozen=True)
class Program:
    """External program of an extension."""

    owner: str
    name: str
    spec: Mapping[str, Any]

    @property
    def directory(self) -> Path:
        return machine.tools() / self.name / str(self.spec["version"])

    # Рядом с программой лежат и чужие, например Python ее окружения: в PATH им нельзя.
    @property
    def entry(self) -> Path:
        """Directory for PATH with this program alone."""
        return self.directory / ".path"

    @property
    def source(self) -> str:
        """Declaration the cached program is compared with."""
        return json.dumps(self.spec, sort_keys=True)

    # Кеш общий для проектов машины: та же версия из другого источника - другая программа.
    @property
    def ready(self) -> bool:
        """Tells whether the cache has the program from this very source."""
        try:
            same = (self.directory / ".source").read_text(encoding="utf-8") == self.source
        except OSError:
            return False
        return same and shutil.which(self.name, path=str(self.entry)) is not None


def pinned(config: Config) -> Iterator[Program]:
    """Iterates over programs of enabled extensions."""
    for extension in {entry.extension.id: entry.extension for entry in config.entries}.values():
        for name, spec in extension.data.get("tools", {}).items():
            yield Program(extension.id, name, spec)


# Расширения могут закрепить разные версии одной программы: первой идет версия owner.
def environment(config: Config, owner: str | None, env: Mapping[str, str] = os.environ) -> dict[str, str]:
    """Returns an environment that finds cached pinned programs before the ones of the machine."""
    found = [str(program.entry) for program in _for(config, owner) if program.ready]
    return {**env, "PATH": os.pathsep.join([*found, env.get("PATH", os.defpath)])}


def absent(config: Config, owner: str | None, command: str) -> bool:
    """Tells whether the program of a command is pinned and its version is not in the cache."""
    name = process.program(command)
    pin = next((program for program in _for(config, owner) if program.name == name), None)
    return pin is not None and not pin.ready


def missing(config: Config, owner: str | None, command: str, directory: Path) -> str | None:
    """Returns the program of a command that is not found where the command looks for it."""
    if absent(config, owner, command):
        return process.program(command)
    return process.missing(command, directory, environment(config, owner)["PATH"])


def _for(config: Config, owner: str | None) -> list[Program]:
    return sorted(pinned(config), key=lambda program: program.owner != owner)
