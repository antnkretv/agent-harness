"""Writing of settings: ah config set and entries the kit adds itself."""

import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ..lib import yaml
from ..lib.refusal import INVALID, Refusal
from ..messages import msg
from . import current, machine
from .effective import Config, Entry


def write_whole(file: Path, text: str, mode: int = 0o666) -> None:
    """Writes a file so that a failure leaves no part of it."""
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_name(f".{file.name}.{os.getpid()}")
    descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with open(descriptor, "w", encoding="utf-8", newline="") as out:
            out.write(text)
        os.replace(temp, file)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def secret_setting(config: Config, key: str) -> Mapping[str, Any] | None:
    """Returns the declaration of a secret setting by its key."""
    return next((setting for path, setting in config.secret_paths().items() if ".".join(path) == key), None)


def set_secret(config: Config, setting: Mapping[str, Any], value: str) -> None:
    """Writes a secret value to the machine file."""
    _save(machine.config_file(), config.secret_path(setting["env"]), value)


def add_extension(config: Config, module: str, name: str) -> None:
    """Adds an extension to the local layer of a module that merges the lists of layers."""
    config.registry.extension(config.registry.release.modules[module], name)
    if any(extension.name == name for extension in config.of(module)):
        return
    section = config.layer("local").get(module, [])
    _save(config.project.local_file, [module], [*(section if isinstance(section, list) else [section]), name])


def set_value(config: Config, key: str, text: str, *, to_machine: bool) -> None:
    """Writes a non-secret setting to the local layer or to the machine file."""
    file = machine.config_file() if to_machine else config.project.local_file
    path = config.values.find(key) or _new_path(config, key)
    try:
        value = yaml.load(text)
    except yaml.YamlError:
        value = text
    # Строковая настройка остается строкой, даже если значение похоже на число или true.
    if isinstance(config.values.at(path), str) or _declared(config, key).get("type") == "string":
        value = text
    try:
        _save(file, *_target(config, file, path, value))
    except Refusal:
        # Тип настройки без значения знает только проверка конфига: 2024 для строковой настройки читается числом.
        if isinstance(value, str) or not _saved(file, *_target(config, file, path, text)):
            raise


def _save(file: Path, path: Sequence[str], value: Any) -> None:
    """Writes a value after the whole config with it is checked."""
    known = current.load().violations
    text = yaml.set_value(_text(file), path, value)
    after = current.load({file: text})
    # При ошибке схемы слои не сверяются, поэтому запись отклоняет и та, что была до нее.
    fresh = [*after.problems, *(problem for problem in after.violations if problem not in known)]
    if fresh:
        raise Refusal(INVALID, fresh[0])
    if file == machine.config_file():
        write_whole(file, text, 0o600)
    else:
        file.write_text(text, encoding="utf-8")


# В id гейтов и именах событий есть свои точки.
def _new_path(config: Config, key: str) -> tuple[str, ...]:
    """Splits the key of a setting without a value."""
    gate = re.fullmatch(r"checks\.([^/]+/[^./]+)(?:\.(.+))?", key)
    if gate:
        return "checks", gate[1], *(gate[2].split(".") if gate[2] else ())
    section, _, name = key.partition(".")
    module = config.registry.release.modules.get(section)
    if module and module.is_map and module.settings["*"]["type"] == "list[string]" and \
            name.partition(".")[0] not in config.registry.available(module):
        return section, name
    return tuple(key.split("."))


def _declared(config: Config, key: str) -> Mapping[str, Any]:
    """Returns the setting an owner of a part declares by its key."""
    owners = config.sound_owners(key.split(".")[1:2])
    return next((owner.data["config"][key] for owner in owners if key in owner.data["config"]), {})


def _target(config: Config, file: Path, path: tuple[str, ...], value: Any) -> tuple[tuple[str, ...], Any]:
    """Returns the key path and the value to write for a setting of the layer."""
    entry = next((entry for entry in config.entries if entry.prefix == path[:-1]), None)
    if entry is None or entry.extension.module.is_map:
        return path, value
    if not entry.extension.module.single:
        return _entry_value(config, file, entry, path[-1], value)
    section = _layer(config, file).get(path[0])
    # Раздел из одного имени расширения становится словарем и сохраняет это имя.
    return ((path[0],), {"use": section, path[-1]: value}) if isinstance(section, str) else (path, value)


def _saved(file: Path, path: Sequence[str], value: Any) -> bool:
    try:
        _save(file, path, value)
    except Refusal:
        return False
    return True


def _text(file: Path) -> str:
    try:
        text = file.read_text(encoding="utf-8")
        yaml.load(text)
    except FileNotFoundError:
        return f"schema: {machine.kit()['schema']}\n"
    except (OSError, ValueError) as error:
        raise Refusal(INVALID, f"{file}: {error}") from None
    return text


# Списки других слоев не меняются.
def _entry_value(config: Config, file: Path, entry: Entry, name: str, value: Any) -> tuple[tuple[str, ...], Any]:
    """Returns the module list of a layer with a setting of one extension."""
    module = entry.extension.module
    if not module.merges:
        raise Refusal(INVALID, msg("list_replaces_section", file.name, module.id, ".".join((*entry.prefix, name))))
    section = _layer(config, file).get(module.id, [])
    items = [{"use": item} if isinstance(item, str) else dict(item)
             for item in (section if isinstance(section, list) else [section])]
    extension = entry.extension
    own = next((item for item in items if item.get("use") == extension.name or
                "path" in item and config.project.root / Path(item["path"]).expanduser() == extension.dir), None)
    if own is None:
        by_name = config.registry.available(module).get(extension.name)
        own = {"use": extension.name} if by_name and by_name.dir == extension.dir else {"path": str(extension.dir)}
        items.append(own)
    own[name] = value
    return (module.id,), items


def _layer(config: Config, file: Path) -> dict[str, Any]:
    return config.layer("local" if file == config.project.local_file else "machine")
