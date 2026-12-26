"""Starting a workflow from module code."""

from collections.abc import Mapping, Sequence
from typing import Any

from core.api.types import ConfigError

from .types import InputsSource, RunState

# Движок тот же, что у ah workflow run.


# ключ - полное имя: workflow комплекта и свои из .ah/workflows/
def declared() -> dict[str, Mapping[str, Any]]:
    """Returns declarations of workflows of the project."""
    from core.config import current
    from core.lib.refusal import raised_as

    from ..definition.places import workflows

    with raised_as(ConfigError):
        return {name: workflow.data for name, workflow in workflows(current.valid().owners).items()}


# со stage - входы этапа и данные, которые он читает
def inputs(workflow: str, stage: str | None = None) -> set[str]:
    """Returns names of the inputs a call may give to a workflow or to one place of it."""
    from core.config import current
    from core.lib.refusal import raised_as

    from ..definition.places import workflow_named
    from ..run.launch import accepted

    with raised_as(ConfigError):
        config = current.valid()
        return accepted(config, workflow_named(config.owners, workflow), stage)


# inputs_source - источник входов для журнала; source - откуда запуск: local или <место>:<задание>;
# attended=False - человека в сессии нет, все роли идут в режиме headless, на шаге wait вызов возвращает waiting и сам не ждет;
# agent - расширение агента режима headless, без него - единственный агент;
# inputs - значения типов входов; текст для входа integer или boolean приводится к типу, как флаг командной строки;
# неверный вход - тот же отказ до первого шага, что у команды;
# stage - исполнить одно место этапа, inputs тогда - входы этого этапа и данные, которые он читает;
# skip - места или этапы, которые пропустить;
# какой незаконченный запуск продолжить и как он берет новые inputs и skip, решает то же правило, что у команды:
# docs/engine/README.md, разделы "Какой запуск продолжается" и "Новое значение посреди запуска"
def start(
    workflow: str,
    inputs: Mapping[str, object],
    *,
    inputs_source: InputsSource = "caller",
    source: str = "local",
    attended: bool = True,
    agent: str | None = None,
    stage: str | None = None,
    skip: Sequence[str] = (),
) -> RunState:
    """Starts a run, or a run of one stage, or resumes the unfinished run of the task."""
    from ..run.service import from_code

    return from_code(workflow, inputs, inputs_source=inputs_source, source=source, attended=attended, agent=agent,
                     stage=stage, skip=skip)
