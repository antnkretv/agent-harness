"""Directories of the project the journal is kept in and exported to."""

from collections.abc import Callable
from pathlib import Path

from core.config.project import Project
from core.storage import Storage, open_storage

from ..messages import msg

# Оба каталога вне git в любом режиме установки: первая запись кладет в них .gitignore со строкой "*".


# Он один на все задачи и лежит в основном клоне.
def directory(project: Project) -> Path:
    """Returns the directory of the project state."""
    return project.ah / "state"


def exports(project: Project) -> Path:
    """Returns the directory of exported runs."""
    return project.ah / "export"


# хранилище есть и у скачанного каталога состояния; warn получает предупреждение: данные другой версии формата отложены в копию
def opened(place: Path, warn: Callable[[str], None]) -> Storage:
    """Returns the storage in a state directory."""
    return open_storage(place, lambda data, copy: warn(msg("state_set_aside", data, copy)))
