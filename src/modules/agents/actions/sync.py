"""agents.sync: lays out ah-* files, hides them from git and puts entries into the hooks of the user."""

import copy
import hashlib
import os
from collections.abc import Collection, Iterable
from pathlib import Path

from core.api import ActionResult, Finding, SyncIn, SyncOut, SyncRecord
from core.api.types import SyncEntry

from ..gates.result import finding
from ..layout import entries, files, project
from ..messages import msg


# Записано то, что должно лежать, а не то, что изменил этот вызов: повтор после обрыва вернет в список все.
def sync(i: SyncIn) -> ActionResult[SyncOut]:
    root, exclude = project.root(), project.exclude_file()
    layout = files.Layout() if i["remove"] else files.wanted(root)
    hooks, silent = ({}, []) if i["remove"] else entries.wanted()
    hidden = [f"/{path}" for path in layout.texts if not Path(path).is_absolute()]
    old: list[SyncEntry] = [record for record in i["previous"] if record["kind"] == "entry"]
    others = i.get("others", [])
    # Копии голого репозитория делят один exclude, а проекты это разные.
    _hide(exclude, hidden, {record["key"] for record in old if record["path"] == str(exclude) and record not in others})
    _lay(root, layout, [record["path"] for record in i["previous"] if record["kind"] == "file"])
    records: list[SyncRecord] = [{"path": path, "kind": "file", "sha256": _hash(text)} for path, text in layout.texts.items()]
    records += [{"path": str(exclude), "kind": "entry", "key": line, "sha256": _hash(line)} for line in hidden]
    findings: list[Finding] = [finding("agents/sync", msg("hooks_entry_missing", agent)) for agent in silent]
    for path in dict.fromkeys([*hooks, *(record["path"] for record in old if record["path"] != str(exclude))]):
        mine = [record for record in old if record["path"] == path]
        now = list(entries.records(path, hooks.get(path, {})))
        try:
            content = entries.read(path)
            before = copy.deepcopy(content)
            entries.put(content, hooks.get(path, {}))
            is_new = content != before
            for record in reversed(mine):   # обязательные поля файла стоят первыми, а уходят последними
                if record not in now and record not in others:
                    entries.drop(content, record)
            entries.put(content, hooks.get(path, {}))
        except ValueError:
            findings.append(finding("agents/sync", msg("hooks_file_invalid", path)))
            records += mine
            continue
        if content != before:
            entries.write(path, content)
            if is_new:
                findings.append({**finding("agents/sync", msg("hooks_written", path)), "level": "note"})
        records += now
    return {"status": "success", "data": {"records": records, "findings": findings}}


def _hide(exclude: Path, lines: Collection[str], old: Collection[str]) -> None:
    """Lists files in the exclude file of git instead of the ones listed before."""
    text = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
    kept = [line for line in text.splitlines() if line not in old or line in lines]
    found = "".join(f"{line}\n" for line in [*kept, *(line for line in lines if line not in kept)])
    if found != text:
        exclude.parent.mkdir(exist_ok=True)
        exclude.write_text(found, encoding="utf-8")


def _lay(root: Path, layout: files.Layout, old: Iterable[str]) -> None:
    """Writes files and links and removes the ones that are not needed any more."""
    for path in {*old} - layout.texts.keys():
        (root / path).unlink(missing_ok=True)
        _prune(root, (root / path).parent)
    for path, text in layout.files.items():
        place = _cleared(root / path)
        place.write_text(text, encoding="utf-8")
    for path, target in layout.links.items():
        place = _cleared(root / path)
        try:
            place.symlink_to(os.path.relpath(root / target, place.parent))
        except OSError:   # Windows без права на ссылки
            place.write_text(layout.files[target], encoding="utf-8")


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _prune(root: Path, directory: Path) -> None:
    """Removes empty directories from this one up to the project."""
    while directory != root:
        try:
            directory.rmdir()
        except OSError:
            return
        directory = directory.parent


def _cleared(place: Path) -> Path:
    """Returns a place with its directory and without what stood there."""
    place.parent.mkdir(parents=True, exist_ok=True)
    place.unlink(missing_ok=True)
    return place
