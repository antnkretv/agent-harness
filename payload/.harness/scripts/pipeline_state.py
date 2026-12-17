from __future__ import annotations

from contextlib import ExitStack, contextmanager

import functools
import hashlib
import json
import os
from pathlib import Path
import sys
import time

from ci_common import KIT_LINK, LOCK, base_read, file_hash, git_run, linked, msg, placed_digest, step_docs
from manifest import MANIFEST, METHODOLOGY, PROJECT_FILES, harness_file, json_file, project_values, state_file, task_folder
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
    if found is None and base and base_read(base, LOCK) is None and not os.environ.get("CI") \
            and os.path.isfile(harness_file(name)):
        found = Path(harness_file(name)).read_bytes()
        unharnessed(base)
    if found is None:
        raise Blocked(msg('runtime_unsupported_audit_composition'))
    loaded = json.loads(found)
    return project_values(loaded) if name == MANIFEST else loaded


@functools.cache
def unharnessed(base: str) -> None:
    print(msg("runtime_base_unharnessed", base), file=sys.stderr)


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


@contextmanager
def waiting(path: Path):
    with ExitStack() as held:
        for _ in range(200):
            try:
                held.enter_context(file_locked(path))
                break
            except Busy:
                time.sleep(0.05)
        else:
            raise Blocked(msg('runtime_another_runner_owns_this_task_no_actions_were_replayed'))
        yield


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


def journals(root: Path) -> dict:
    path = state_file(root)
    return json_file(path).get("journals", {}) if path else {}


class Journal:
    def __init__(self, source: SourceTree, context: str):
        self.folder = task_folder(Path(source.path))
        if self.folder is None:
            raise Blocked(msg("gate_session_unknown", source.path))
        self.path = state_file(Path(source.path))
        self.directory = self.path.parent / "runs" / context[:16]
        self.directory.mkdir(parents=True, exist_ok=True)
        self.context = context

    def load(self) -> dict:
        return json_file(self.path).get("journals", {}).get(self.context) \
            or {"v": 1, "context": self.context, "records": {}, "transitions": {}}

    def save(self, state: dict) -> None:
        with waiting(self.folder / "state.lock"):
            doc = json_file(self.path)
            doc.setdefault("journals", {})[self.context] = {**state, "saved": time.time()}
            write_json(self.path, doc)
