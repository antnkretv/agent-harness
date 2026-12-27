"""Machine file with the secrets of the developer, which an agent does not read."""

from pathlib import Path

from engine.api.types import HookOut

from ..messages import msg


# Поиск печатает строки файлов каталога, поэтому каталог над файлом закрыт для него тоже. Без пути он идет по каталогу сессии.
def denied(path: str | None, *, search: bool = False) -> HookOut | None:
    """Returns the refusal of a tool that would show the file."""
    if path is None and not search:
        return None
    machine = (Path.home() / ".config" / "agent-harness" / "config.yaml").resolve()
    place = Path(path or ".").expanduser().resolve()
    if place != machine and not (search and machine.is_relative_to(place)):
        return None
    return {"decision": "deny", "reason": msg("machine_file", path or place)}
