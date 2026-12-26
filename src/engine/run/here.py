"""Run the code of a step, a gate or a module works for."""

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager

from core.api.types import ConfigError
from core.config import current as config
from core.lib.refusal import Refusal, raised_as
from core.registry.declarations import Owner

from ..api.types import NoRun
from ..journal.log import of_project
from ..messages import msg
from .copy import branch_of
from .live import Live
from .lock import forget, held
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
    journal, branch = of_project(present), branch_of(project.workdir)
    with journal.reading() as group:
        here = [run for run in runs(group) if run.branch == branch] if group else []
    if len(here) != 1:
        raise NoRun(msg("no_run"))
    try:
        return Live(present, journal, here[0], lambda text: None)
    except Refusal as error:
        raise NoRun(str(error)) from None


# Процесс, который ведет запуск, о чужой остановке не узнал бы. Ждать его хук не может: агент ограничивает время хука.
@contextmanager
def alone() -> Iterator[Live | None]:
    """Gives the run as it is now while no other process leads it."""
    here: Live | None = live()
    assert here
    with ExitStack() as taken:
        try:
            taken.enter_context(held(here.config.project, here.run.id, 0))
            here.reread()
            if here.run.ended:   # его закончили, пока хук читал: файл блокировки уже не нужен
                forget(here.config.project, here.run.id)
                here = None
        except Refusal:
            here = None
        yield here


def stage(here: Live) -> Owner:
    """Returns the stage of the place a run stands on."""
    found = here.scope.stage(here.run.visit.place) if here.run.visit else None
    if found is None:
        raise NoRun(msg("no_step", here.run.id))
    return found
