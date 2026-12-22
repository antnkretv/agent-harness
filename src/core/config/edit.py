"""Writing of settings: ah config set and entries the kit adds itself."""

import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ..lib import yaml
from ..names import AGENTS
from ..refusal import INVALID, Refusal
from . import current, machine
from .effective import Config, Entry


def write_private(file: Path, text: str) -> None:
    """Writes a file only its owner can read."""
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_name(f".{file.name}.{os.getpid()}")
    descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with open(descriptor, "w", encoding="utf-8") as out:
            out.write(text)
        os.replace(temp, file)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def _text(file: Path) -> str:
    try:
        text = file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return f"schema: {machine.kit()['schema']}\n"
    try:
        yaml.load(text)
    except yaml.YamlError as error:
        raise Refusal(INVALID, f"{file}: {error}") from None
    return text


def save(file: Path, path: Sequence[str], value: Any) -> None:
    """Writes a value after the whole config with it is checked."""
    before = current.load()
    text = yaml.set_value(_text(file), path, value)
    after = current.load({file: text})
    known = {*before.problems, *before.violations}
    fresh = [problem for problem in (*after.problems, *after.violations) if problem not in known]
    if fresh:
        raise Refusal(INVALID, fresh[0])
    if file == machine.config_file():
        write_private(file, text)
    else:
        file.write_text(text, encoding="utf-8")


def secret_setting(config: Config, key: str) -> Mapping[str, Any] | None:
    """Returns the declaration of a secret setting by its key."""
    return next((setting for path, setting in config.secret_paths().items() if ".".join(path) == key), None)


def set_secret(setting: Mapping[str, Any], value: str) -> None:
    """Writes a secret value to the machine file."""
    save(machine.config_file(), ["secrets", setting["env"]], value)


def set_value(config: Config, key: str, text: str, *, to_machine: bool) -> None:
    """Writes a non-secret setting to the local layer or to the machine file."""
    file = machine.config_file() if to_machine else config.project.local_file
    path = config.values.find(key) or tuple(key.split("."))
    try:
        value = yaml.load(text)
    except yaml.YamlError:
        value = text
    # Строковая настройка остается строкой, даже если значение похоже на число или true.
    if isinstance(config.values.at(path), str):
        value = text
    entry = next((entry for entry in config.entries if entry.prefix == path[:-1]), None)
    if entry is not None and not entry.extension.module.single:
        path, value = _entry_value(config, file, entry, path[-1], value)
    save(file, path, value)


def _entry_value(config: Config, file: Path, entry: Entry, name: str, value: Any) -> tuple[tuple[str, ...], Any]:
    """Returns the module list of a layer with a setting of one extension; other layers keep their lists."""
    module = entry.extension.module
    if module.id != AGENTS:
        raise Refusal(INVALID, f"a list in {file.name} replaces the whole section {module.id}. "
                               f"Set {'.'.join((*entry.prefix, name))} in the file that has the section")
    section = config.layer("local" if file == config.project.local_file else "machine").get(module.id, [])
    items = [{"use": item} if isinstance(item, str) else dict(item)
             for item in (section if isinstance(section, list) else [section])]
    extension = entry.extension
    own = next((item for item in items if item.get("use") == extension.name or
                "path" in item and (config.project.root / item["path"]) == extension.dir), None)
    if own is None:
        by_name = config.registry.available(module).get(extension.name)
        own = {"use": extension.name} if by_name and by_name.dir == extension.dir else {"path": str(extension.dir)}
        items.append(own)
    own[name] = value
    return (module.id,), items
