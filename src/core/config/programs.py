"""Programs pinned by enabled extensions and their place in the machine cache."""

import hashlib
import os
import platform
import shutil
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..lib import process
from . import machine
from .effective import Config

_MACHINES = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64"}


@dataclass(frozen=True)
class Program:
    """External program of an extension."""

    owner: str
    name: str
    spec: Mapping[str, Any]

    @property
    def platform(self) -> str:
        """Key of this machine in archives."""
        kind = platform.machine().lower()
        return f"{machine.system()}-{_MACHINES.get(kind, kind)}"

    @property
    def archive(self) -> Mapping[str, str] | None:
        """Archive for this machine."""
        found: Mapping[str, str] | None = self.spec.get("archives", {}).get(self.platform)
        return found

    # Кеш общий для проектов машины, поэтому одна версия из разных источников лежит в разных каталогах.
    @property
    def directory(self) -> Path:
        source = self.archive["sha256"] if self.archive else self.spec.get("install", "")
        mark = hashlib.sha256(source.encode()).hexdigest()[:12]
        return machine.tools() / self.name / str(self.spec["version"]) / mark

    # Рядом с программой лежат и чужие, например Python ее окружения: в PATH им нельзя.
    @property
    def entry(self) -> Path:
        """Directory for PATH with this program alone."""
        return self.directory / ".path"

    @property
    def ready(self) -> bool:
        """Tells whether the program is in the cache."""
        return shutil.which(self.name, path=str(self.entry)) is not None


def pinned(config: Config) -> Iterator[Program]:
    """Iterates over programs enabled extensions need."""
    enabled = {entry.extension.id: entry.extension for entry in config.entries}
    for extension in enabled.values():
        for name, spec in extension.data.get("tools", {}).items():
            if spec.get("usedBy", extension.id) in enabled:
                yield Program(extension.id, name, spec)


# Расширения могут закрепить разные версии одной программы: первой идет версия owner.
def environment(config: Config, owner: str | None, env: Mapping[str, str] = os.environ) -> dict[str, str]:
    """Returns an environment that finds cached pinned programs before the ones of the machine."""
    found = [str(program.entry) for program in _for(config, owner) if program.ready]
    return {**env, "PATH": os.pathsep.join([*found, env.get("PATH", os.defpath)])}


def absent(config: Config, owner: str | None, command: str) -> Program | None:
    """Returns the pinned program of a command when its version is not in the cache."""
    name = process.program(command)
    pin = next((program for program in _for(config, owner) if program.name == name), None)
    return None if pin is None or pin.ready else pin


def missing(config: Config, owner: str | None, command: str, directory: Path) -> str | None:
    """Returns the program of a command that is not found where the command looks for it."""
    if absent(config, owner, command):
        return process.program(command)
    return process.missing(command, directory, environment(config, owner)["PATH"])


def _for(config: Config, owner: str | None) -> list[Program]:
    return sorted(pinned(config), key=lambda program: program.owner != owner)
