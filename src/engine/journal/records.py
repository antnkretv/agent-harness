"""Records of runs as the journal commands print and export them."""

from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import NamedTuple

from core.config.project import Project

from ..api.types import RemoteState


class Recorded(NamedTuple):
    """Run whose events are in some state directory."""

    run: str      # id запуска
    source: str   # local или <место>:<задание>
    state: Path   # каталог состояния: свой или скачанный


# С run - этот запуск, неизвестный id - Refusal с кодом 2; иначе последние take запусков по времени начала, незаконченные тоже.
# За каждым запуском идут запуски той же задачи из remote: их каталоги состояния скачаны с других машин
def chosen(project: Project, remote: Sequence[RemoteState], *, run: str | None = None, take: int = 1) -> list[Recorded]:
    """Returns the runs a command asks for."""
    raise NotImplementedError


# Одни и те же строки печатает show и кладет в архив export. Вместо длинного текста - ExportedText с путем внутри каталога запуска
def lines(recorded: Recorded) -> Iterator[str]:
    """Returns the lines of events.jsonl of a run: one event a line, in the order of the journal."""
    raise NotImplementedError


# Имя говорит, что в тексте: outputs/<место>.<шаг>.<номер>.<поле события>.txt. Оно собрано из данных запуска, поэтому знаки, которых
# нет в именах файлов хотя бы одной ОС, заменены, выйти за каталог запуска путь не может, имена не повторяются
def texts(recorded: Recorded) -> dict[str, str]:
    """Returns long texts of a run by their path in the archive."""
    raise NotImplementedError
