"""Entries of the kit in the hooks file of the user, which keeps entries of other owners too."""

import hashlib
import json
import os
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from core.api import config
from core.api.types import SyncEntry


# Одно событие агента бывает источником нескольких общих, а запись у него одна.
def wanted() -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Returns what each hooks file has to have, by its path, and the agents that do not tell the form of an entry."""
    found: dict[str, dict[str, Any]] = {}
    silent = []
    for agent, declared in config.extensions("agents").items():
        hooks = declared["capabilities"]["hooks"]
        if "entry" not in hooks:
            silent.append(agent)
            continue
        name, form = agent.partition(".")[2], json.dumps(hooks["entry"])
        entries = {event: [json.loads(form.replace("${Command}", f"ah agents hook {name} {event}"))]
                   for events in hooks["events"].values() for event in events}
        put(found.setdefault(hooks["userFile"], {}), {**hooks.get("head", {}), "hooks": entries})
    return found, silent


# Негодный файл пользователя - ValueError: чинит его владелец.
def read(path: str) -> dict[str, Any]:
    """Returns the content of a hooks file, empty without the file."""
    try:
        content = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(content, dict):
        raise ValueError(path)
    return content


# Замена целиком: оборванная запись не должна оставить пользователя без его настроек.
def write(path: str, content: Mapping[str, Any]) -> None:
    """Writes a hooks file, or removes it when nothing is left in it."""
    file = Path(path).expanduser().resolve()
    if not content:
        file.unlink(missing_ok=True)
        return
    file.parent.mkdir(parents=True, exist_ok=True)
    draft = file.with_name(f"{file.name}.{os.getpid()}.ah")   # соседний проект пишет в тот же файл
    draft.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if file.exists():
        draft.chmod(file.stat().st_mode)
    os.replace(draft, file)


# Поле другого вида, чем у комплекта, - ValueError.
def put(content: dict[str, Any], entries: Mapping[str, Any]) -> None:
    """Adds entries the content does not have."""
    for key, value in entries.items():
        held = content.setdefault(key, type(value)() if isinstance(value, (dict, list)) else value)
        if isinstance(value, (dict, list)) and not isinstance(held, type(value)):
            raise ValueError(key)
        if isinstance(value, dict):
            put(held, value)
        elif isinstance(value, list):
            held += [item for item in value if item not in held]


# Поле вроде version нужно и чужим записям, поэтому уходит, только когда в файле больше ничего нет.
def drop(content: dict[str, Any], record: SyncEntry) -> None:
    """Removes a recorded entry with the lists and objects it leaves empty."""
    key, _, rest = record["key"].partition("/")
    held = content.get(key)
    if isinstance(held, dict) and rest:
        drop(held, {**record, "key": rest})
    elif isinstance(held, list) and not rest:
        held[:] = [item for item in held if _hash(item) != record["sha256"]]
    elif not rest and content.keys() == {key} and _hash(held) == record["sha256"]:
        del content[key]
    if held in ({}, []):
        del content[key]


def records(path: str, entries: Mapping[str, Any], above: str = "") -> Iterator[SyncEntry]:
    """Returns the records of entries of the kit."""
    for key, value in entries.items():
        if isinstance(value, dict):
            yield from records(path, value, f"{above}{key}/")
        elif isinstance(value, list):
            for item in value:
                yield {"path": path, "kind": "entry", "key": f"{above}{key}", "sha256": _hash(item)}
        else:
            yield {"path": path, "kind": "entry", "key": f"{above}{key}", "sha256": _hash(value)}


def _hash(entry: Any) -> str:
    return hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest()
