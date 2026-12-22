"""Location of the project and its lock.json."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..lib.json_schema import Schemas, describe
from ..refusal import INVALID, Refusal

NO_PROJECT = "not in a git repository with agent-harness. Run in the project: ah init"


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
            lines = self.exclude_file.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return False
        return any(line.strip().strip("/") == ".ah" for line in lines)


def find(start: Path) -> Project | None:
    """Returns the git repository around a directory; None outside of one."""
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
            return Project(shared.parent, workdir, shared)
    return None


def read_lock(project: Project, schemas: Path) -> dict[str, Any]:
    """Returns lock.json that passes its schema."""
    try:
        lock = json.loads(project.lock_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Refusal(INVALID, "the project is not set up. Run: ah init") from None
    except ValueError as error:
        raise Refusal(INVALID, f".ah/lock.json is not JSON: {error}. Restore it from git") from None
    problems = Schemas(schemas).check(lock, "lock")
    if problems:
        raise Refusal(INVALID, f".ah/lock.json: {describe(problems)}. Restore it from git")
    data: dict[str, Any] = lock
    return data


def write_lock(project: Project, version: str, checksum: str, schema: int) -> None:
    """Pins a release."""
    project.lock_file.write_text(json.dumps({"kit": version, "sha256": checksum, "schema": schema}) + "\n",
                                 encoding="utf-8")
