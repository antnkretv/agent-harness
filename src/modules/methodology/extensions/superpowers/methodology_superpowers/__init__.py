"""Code of the extension methodology.superpowers."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from core.api import ActionResult, config
from engine.api.types import DetectIn, DetectOut

from .messages import msg

# Плагин из магазина и плагин, который облачная сессия Claude Code получила с аккаунта.
_PLUGINS = ("cache/*/*/*", "synced/*/*")


def detect(i: DetectIn) -> ActionResult[DetectOut]:
    agents = {name: declared for name, declared in config.extensions("agents").items()
              if i["agent"] in (None, name, name.partition(".")[2])}
    present = any(map(_installed, agents.values()))
    reason = "" if present else msg("superpowers_absent", ", ".join(agents) or i["agent"])
    return {"status": "success", "data": {"present": present, "reason": reason}}


# Плагины лежат рядом с файлом хуков пользователя. Удаленный плагин Claude Code помечает .orphaned_at и убирает позже.
def _installed(agent: Mapping[str, Any]) -> bool:
    """Tells whether an agent has the plugin."""
    plugins = Path(agent["capabilities"]["hooks"]["userFile"]).expanduser().parent / "plugins"
    return any((plugin / "skills/using-superpowers/SKILL.md").is_file() and not (plugin / ".orphaned_at").exists()
               for mask in _PLUGINS for plugin in plugins.glob(mask))
