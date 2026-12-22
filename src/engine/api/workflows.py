"""Starting a workflow from module code."""

from collections.abc import Mapping

from .types import InputsSource, RunState

# Движок тот же, что у ah workflow run.


# inputs_source - источник входов для журнала; source - откуда запуск: local или <место>:<задание>;
# attended=False - человека в сессии нет, все роли идут в режиме headless;
# agent - расширение агента режима headless, без него - единственный агент
def start(
    workflow: str,
    inputs: Mapping[str, object],
    *,
    inputs_source: InputsSource = "triggers",
    source: str = "local",
    attended: bool = True,
    agent: str | None = None,
) -> RunState:
    """Starts a run or resumes the unfinished run of the task."""
    raise NotImplementedError
