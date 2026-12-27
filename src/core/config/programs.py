"""Programs pinned by enabled extensions and their place in the machine cache."""

import os
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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


def pinned(config: Config) -> Iterator[Program]:
    """Iterates over programs of enabled extensions."""
    for extension in {entry.extension.id: entry.extension for entry in config.entries}.values():
        for name, spec in extension.data.get("tools", {}).items():
            yield Program(extension.id, name, spec)


def environment(config: Config, env: Mapping[str, str] = os.environ) -> dict[str, str]:
    """Returns an environment that finds cached pinned programs before the ones of the machine."""
    found = [str(program.entry) for program in pinned(config) if program.entry.is_dir()]
    return {**env, "PATH": os.pathsep.join([*found, env.get("PATH", os.defpath)])}
