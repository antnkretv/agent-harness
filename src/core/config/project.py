"""Location of the project and its lock.json."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..lib.json_schema import Schemas, describe
from ..lib.refusal import INVALID, UNAVAILABLE, Refusal
from ..messages import msg


@dataclass(frozen=True)
class Project:
    """Git repository of the project."""

    root: Path     # основной клон, в нем .ah/
    workdir: Path  # рабочая копия процесса: основной клон или рабочая копия git
    git_dir: Path  # общий каталог git

    @property
    def ah(self) -> Path:
        return self.root / ".ah"

    @property
    def config_file(self) -> Path:
        return self.ah / "config.yaml"

    @property
    def local_file(self) -> Path:
        return self.ah / "config.local.yaml"

    @property
    def lock_file(self) -> Path:
        return self.ah / "lock.json"

    @property
    def exclude_file(self) -> Path:
        return self.git_dir / "info" / "exclude"

    def is_local(self) -> bool:
        """Tells whether .ah/ is listed in .git/info/exclude."""
        try:
            lines = self.exclude_file.read_text(encoding="utf-8", errors="replace").splitlines()
        except FileNotFoundError:
            return False
        return any(line.strip().strip("/") == ".ah" for line in lines)


def here() -> Path:
    """Returns the current directory."""
    try:
        return Path.cwd()
    except FileNotFoundError:
        raise Refusal(UNAVAILABLE, msg("workdir_gone")) from None


def find(start: Path) -> Project | None:
    """Returns the git repository around a directory."""
    for workdir in (start, *start.parents):
        git = workdir / ".git"
        if git.is_dir():
            return Project(workdir, workdir, git)
        if git.is_file():
            own = (workdir / git.read_text(encoding="utf-8").removeprefix("gitdir:").strip()).resolve()
            common = own / "commondir"
            # У рабочей копии git есть файл commondir, у подмодуля его нет.
            if not common.is_file():
                return Project(workdir, workdir, own)
            shared = (own / common.read_text(encoding="utf-8").strip()).resolve()
            # У голого репозитория основного клона нет, .ah/ лежит в самой рабочей копии.
            return Project(shared.parent if shared.name == ".git" else workdir, workdir, shared)
    return None


def read_lock(project: Project, release: Path) -> dict[str, Any]:
    """Returns lock.json that passes its schema."""
    try:
        lock = json.loads(project.lock_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Refusal(INVALID, msg("not_set_up")) from None
    except ValueError as error:
        raise Refusal(INVALID, msg("lock_not_json", error)) from None
    problems = Schemas(release).check(lock, "lock")
    if problems:
        raise Refusal(INVALID, msg("lock_invalid", describe(problems)))
    data: dict[str, Any] = lock
    return data


def write_lock(project: Project, version: str, checksum: str, schema: int) -> None:
    """Pins a release."""
    project.lock_file.write_text(json.dumps({"kit": version, "sha256": checksum, "schema": schema}) + "\n",
                                 encoding="utf-8")
