from __future__ import annotations

from contextlib import contextmanager

import hashlib
import json
import os
from pathlib import Path

from ci_common import KIT_LINK, base_read, file_hash, git, git_run, linked, msg, placed_digest, step_docs
from manifest import MANIFEST, METHODOLOGY, PROJECT_FILES, project_values
from file_lock import Busy, locked as file_locked


class Blocked(RuntimeError):
    pass


class Pending(Blocked):
    pass


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def write_json(path: Path, data: object) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def base_manifest(base: str, name: str) -> dict:
    path = f".harness/{name}" if name.startswith(PROJECT_FILES) else f"{KIT_LINK}/{name}"
    found = base_read(base, path) if base else None
    if found is None:
        raise Blocked(msg('runtime_unsupported_audit_composition'))
    loaded = json.loads(found)
    return project_values(loaded) if name == MANIFEST else loaded


def base_definitions(base: str, pipeline: str) -> tuple[list[str], dict, str]:
    declared = base_manifest(base, METHODOLOGY)
    return declared["pipelines"][pipeline], step_docs(declared["processes"]), declared["auditRunner"]


@contextmanager
def locked(path: Path):
    try:
        with file_locked(path):
            yield
    except Busy:
        raise Blocked(msg('runtime_another_runner_owns_this_task_no_actions_were_replayed')) from None


class SourceTree:
    def __init__(self, path: str):
        self.path = path

    def source(self) -> str:
        files = git_run("ls-files", "--cached", "--others", "--exclude-standard", "-z", cwd=self.path,
                        binary=True).stdout.split(b"\0")
        hashes = []
        for raw in sorted(set(files)):
            if not raw:
                continue
            path = Path(self.path, os.fsdecode(raw))
            value = os.readlink(path) if linked(path) else file_hash(path) if path.is_file() else "missing"
            hashes.append((os.fsdecode(raw), value))
        hashes.append(("placed", placed_digest(self.path).hex()))
        return digest(hashes)


def journals(common: Path) -> Path:
    return common / "harness" / "pipelines"


class Journal:
    def __init__(self, source: SourceTree, context: str):
        directory = Path(git("rev-parse", "--git-common-dir", cwd=source.path))
        if not directory.is_absolute():
            directory = Path(source.path, directory)
        self.directory = journals(directory) / context
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "state.json"
        self.context = context

    def load(self) -> dict:
        if self.path.exists():
            state = json.loads(self.path.read_text(encoding="utf-8"))
            if state.get("context") != self.context:
                raise Blocked(msg("runtime_state_belongs_to_another_task"))
            return state
        return {"v": 1, "context": self.context, "records": {}, "transitions": {}}

    def save(self, state: dict) -> None:
        write_json(self.path, state)
