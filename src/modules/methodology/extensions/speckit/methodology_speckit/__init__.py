"""Code of the extension methodology.speckit."""

from pathlib import Path

from core.api import ActionResult, config, data, process
from core.api.types import ApiError, DataError, InitIn, InitOut
from engine.api.types import DetectIn, DetectOut

from .messages import msg

# Остальных агентов Spec Kit зовет так же, как комплект.
_NAMES = {"claude-code": "claude", "cursor": "cursor-agent"}


def detect(i: DetectIn) -> ActionResult[DetectOut]:
    led = [i["agent"]] if i["agent"] else list(config.extensions("agents"))
    names, known = [_name(agent) for agent in led], _known()
    present = any(name in known for name in names)
    reason = "" if present else msg("speckit_absent", ", ".join(led), " ".join(_command(names[0], known)))
    return {"status": "success", "data": {"present": present, "reason": reason}}


# Конфига еще нет, выбранных агентов называет ядро.
def init(i: InitIn) -> ActionResult[InitOut]:
    for name in map(_name, i["detected"]["extensions"]["agents"]):
        known = _known()
        if name not in known:
            _run(_command(name, known))
    return {"status": "success", "data": {"questions": [], "files": [], "findings": [], "config": {}}}


def top() -> Path:
    """Returns the root of the working copy."""
    return Path(process.run(["git", "rev-parse", "--show-toplevel"])["output"].removesuffix("\n"))


def _name(agent: str) -> str:
    """Returns the name Spec Kit gives to an agent."""
    name = agent.removeprefix("agents.")
    return _NAMES.get(name, name)


def _known() -> list[str]:
    """Returns agents Spec Kit is set up for."""
    try:
        state = data.read(".specify/integration.json")
    except DataError:
        return []
    return list(state.get("installed_integrations", [])) if isinstance(state, dict) else []


# Повторный init с --force вернул бы шаблоны, которые правил проект.
def _command(name: str, known: list[str]) -> list[str]:
    """Returns the command that sets Spec Kit up for an agent."""
    if known:
        return ["specify", "integration", "install", name]
    return ["specify", "init", "--here", "--force", "--non-interactive", "--ignore-agent-tools", "--integration", name]


def _run(command: list[str]) -> None:
    done = process.run(command, cwd=str(top()))
    if done["exitCode"] == 127:
        raise ApiError(msg("specify_absent"))
    if done["exitCode"]:
        raise ApiError(msg("specify_failed", " ".join(command), " ".join(done["output"].split())))
