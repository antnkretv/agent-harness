"""Answers of ah init."""

from typing import Any

from core.api import InitIn, InitOut, Question
from modules.tracker.setup.origin import server

from ..messages import msg
from .api import path_on

_PUBLIC = "https://github.com"


# Репозиторий на сервере origin расширение берет из origin само.
def answers(i: InitIn) -> InitOut:
    """Returns questions left and settings that differ from the defaults."""
    given, origin = i["answers"], str(i["detected"].get("origin", ""))
    questions: list[Question] = []
    url = given.get("url", _PUBLIC).rstrip("/")
    if not path_on(origin, _PUBLIC):
        if "url" not in given:
            questions.append({"id": "url", "text": msg("github_issues_ask_url"), "default": server(i, "github", _PUBLIC)})
        elif "repo" not in given and not path_on(origin, url):
            questions.append({"id": "repo", "text": msg("github_issues_ask_repo")})
    settings: dict[str, Any] = {"url": url} if url != _PUBLIC else {}
    if "repo" in given:
        settings["repo"] = given["repo"]
    return {"questions": questions, "files": [], "findings": [], "config": settings}
