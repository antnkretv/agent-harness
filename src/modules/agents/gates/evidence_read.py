"""Gate agents/evidence-read: the agent has read the changed files, the files of the parameter and the skill of the run."""

import re
from collections.abc import Iterable, Iterator
from pathlib import Path, PurePath

from core.api import Finding, GateResult, context, data
from core.api.types import ApiError
from engine.api import context as run_context
from engine.api import journal
from engine.api.types import StepGateInput

from ..layout import project
from ..messages import msg
from ..trace import shell, transcript
from ..trace.paths import inside
from .result import finding, result

_WORDS = re.compile(r"[\s'\"=;|&<>()]+")


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _findings(input))


def _findings(input: StepGateInput) -> Iterator[Finding]:
    if "step" not in input:   # ah gate зовет гейт вне шага
        return
    step, params = run_context.current(), input["params"]
    # Шаг, который файлов не правит, например ревью, читает изменение задачи.
    wanted = [*(input["files"] or step["paths"]), *context.files(params.get("files", []))]
    if params.get("skill") and "skill" in step:
        wanted.append(_skill(step["skill"]))
    files = [path for path in dict.fromkeys(wanted) if (Path(step["workdir"]) / path).is_file()]
    if not files:
        return
    # Со всех заходов: следующий круг ревью смотрит одну разницу, прочитанного снова не открывает.
    events = list(journal.read(step=input["step"]))
    read = {event["data"]["path"] for event in events if event["type"] == "agents/agent.file.read"}
    # Агент шлет событие чтения - команда, которая файл лишь называет, его не заменяет.
    ran = [] if input.get("source") == "hooks" else [command for command, code in shell.recorded(events) if code is not None]
    if input.get("source") == "transcript":
        told = transcript.told(events)
        if told is None:   # сверить нечем
            return
        # Общего имени у чтения нет: агенты зовут инструмент Read, а путь - path или file_path.
        read |= {str(call["input"][key]) for call in told["calls"] if call["tool"].lower() == "read"
                 for key in ("path", "file_path") if key in call["input"]}
        ran += [command for command, code in shell.called(told["calls"]) if code is not None]
    seen = {inside(step["workdir"], path) for path in (*read, *_named(ran, files))}
    yield from (finding(input["gate"], msg("file_unread", path), path) for path in files if path not in seen)


def _skill(name: str) -> str:
    """Returns the file of a skill of the registry."""
    registry = data.read(str(project.root() / ".ah" / "registry.yaml"))
    found = next((skill["path"] for skill in registry.get("skills", []) if skill["id"] == name), None)
    if found is None:
        raise ApiError(msg("evidence_skill_unknown", name))
    return str(found)


def _named(commands: Iterable[str], files: Iterable[str]) -> Iterator[str]:
    """Returns words of commands that may be paths of the files."""
    names = {PurePath(path).name for path in files}
    return (word for command in commands for word in _WORDS.split(command) if word.rpartition("/")[2] in names)
