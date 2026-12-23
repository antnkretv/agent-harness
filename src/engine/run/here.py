"""Run the code of a step, a gate or a module works for."""

from core.api.types import ConfigError
from core.config import current as config
from core.lib.refusal import Refusal, raised_as
from core.registry.declarations import Owner

from ..api.types import NoRun
from ..journal.log import of_project
from ..messages import msg
from .copy import branch_of
from .live import Live, opened
from .select import runs
from .walk import current


# Код, который идет отдельным процессом, узнает запуск по ветке рабочей копии.
def live() -> Live:
    """Returns the run whose step is executed, or the only unfinished one of the branch."""
    if found := current.get():
        return found
    with raised_as(NoRun):
        project = config.project()
    with raised_as(ConfigError):
        present = config.valid()
    journal = of_project(present)
    with journal.reading() as group:
        here = [records for run, records in runs(group) if run.branch == branch_of(project.workdir)] if group else []
    if len(here) != 1:
        raise NoRun(msg("no_run"))
    try:
        return opened(present, journal, here[0], lambda text: None)
    except Refusal as error:
        raise NoRun(str(error)) from None


def stage(here: Live) -> Owner:
    """Returns the stage of the place a run stands on."""
    found = here.scope.stage(here.run.visit.place) if here.run.visit else None
    if found is None:
        raise NoRun(msg("no_step", here.run.id))
    return found
