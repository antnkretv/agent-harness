"""The .gitlab-ci.yml of the project."""

import re

from core.api import context

from . import project
from .runs import RUN_FILE

_INCLUDE = re.compile(rf"^[^#\n]*['\"\s:/\[]/?{re.escape(RUN_FILE)}['\"\s,}}\]]*(?:#.*)?$", re.MULTILINE)


# Файл проекта может подключать запуски и через другой свой файл.
def includes_runs() -> bool:
    """Tells whether the project includes ah-run.yml."""
    return any(_INCLUDE.search(text) for file, text in project.texts(context.files(project.MASKS)).items() if file != RUN_FILE)


def include() -> str:
    """Returns the lines that include ah-run.yml."""
    return project.template("snippets/ah-run-include.yml")
