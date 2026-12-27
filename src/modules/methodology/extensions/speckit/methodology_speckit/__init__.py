"""Code of the extension methodology.speckit."""

from pathlib import Path

from core.api import ActionResult, Finding, config, data, process
from core.api.types import ApiError, DataError, InitIn, InitOut
from engine.api.types import DetectIn, DetectOut

from .messages import msg

# Остальных агентов Spec Kit зовет так же, как комплект.
_NAMES = {"claude-code": "claude", "cursor": "cursor-agent"}
# Исключены файлы, которые Spec Kit сам прячет от git: они принадлежат одной рабочей копии, как текущий трек.
_FILES = (":/.specify", ":(top,glob).*/skills/speckit-*/**", ":(top,exclude).specify/feature.json",
          ":(top,exclude).specify/integrations/packages", ":(top,exclude).specify/integrations/packages.json",
          ":(top,exclude,glob).specify/extensions/*/local-config.yml")


def detect(i: DetectIn) -> ActionResult[DetectOut]:
    led = [i["agent"]] if i["agent"] else list(config.extensions("agents"))
    names, known = [_name(agent) for agent in led], _known()
    present = any(name in known for name in names)
    reason = "" if present else msg("speckit_absent", ", ".join(led), " ".join(_command(names[0])))
    return {"status": "success", "data": {"present": present, "reason": reason}}


# Конфига еще нет, выбранных агентов называет ядро.
def init(i: InitIn) -> ActionResult[InitOut]:
    for name in map(_name, i["detected"]["extensions"]["agents"]):
        if name not in _known():
            _run(_command(name))
    findings: list[Finding] = []
    # Отдельная рабочая копия задачи получает только файлы из git, поэтому игнорируемые тоже названы.
    if process.run(["git", "status", "--porcelain", "--ignored", "--untracked-files=all", "--", *_FILES])["output"]:
        findings.append({"ruleId": "methodology.speckit/init", "message": {"text": msg("speckit_files")}, "level": "note"})
    return {"status": "success", "data": {"questions": [], "files": [], "findings": findings, "config": {}}}


def top() -> Path:
    """Returns the root of the working copy."""
    done = process.run(["git", "rev-parse", "--show-toplevel"])
    if done["exitCode"]:
        raise ApiError(f"git rev-parse: {done['output'].strip()}")
    return Path(done["output"].removesuffix("\n"))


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
    if not isinstance(state, dict):
        return []
    # Прежние версии писали одного агента в integration, Spec Kit считает его установленным.
    return [*(state.get("installed_integrations") or []), *filter(None, [state.get("integration")])]


# Повторный init с --force вернул бы шаблоны, которые правил проект.
def _command(name: str) -> list[str]:
    """Returns the command that sets Spec Kit up for an agent."""
    if (top() / ".specify").is_dir():
        return ["specify", "integration", "install", name]
    return ["specify", "init", "--here", "--force", "--non-interactive", "--ignore-agent-tools", "--integration", name]


def _run(command: list[str]) -> None:
    done = process.run(command, cwd=str(top()))
    if done["exitCode"] == 127:
        raise ApiError(msg("specify_absent"))
    if done["exitCode"]:
        raise ApiError(f"{' '.join(command)}: {' '.join(done['output'].split())}")
