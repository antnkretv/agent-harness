"""Starting a workflow from module code."""

from collections.abc import Mapping

from .types import InputsSource, RunState

# Движок тот же, что у ah workflow run.


# inputs_source - источник входов для журнала; ci=True ставит .run.ci и режим headless всем ролям;
# agent - расширение агента режима headless, без него - единственный агент;
# change - номер PR в .run.change; job - имя задания: source ci:<job>
def start(
    workflow: str,
    inputs: Mapping[str, object],
    *,
    inputs_source: InputsSource = "triggers",
    ci: bool = False,
    agent: str | None = None,
    change: int | None = None,
    job: str | None = None,
) -> RunState:
    """Starts a run or resumes the unfinished run of the task."""
    raise NotImplementedError
