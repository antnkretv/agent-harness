"""Answers of ah init."""

from typing import Any

from core.api import InitIn, InitOut, Question

from ..messages import msg
from .api import located, path_on

_PUBLIC = "https://gitlab.com"


# Проект на сервере origin расширение берет из origin само.
def answers(i: InitIn) -> InitOut:
    """Returns questions left and settings that differ from the defaults."""
    given, origin = i["answers"], str(i["detected"].get("origin", ""))
    questions: list[Question] = []
    url = given.get("url", _PUBLIC).rstrip("/")
    if not path_on(origin, _PUBLIC):
        if "url" not in given:
            host, _ = located(origin)
            questions.append({"id": "url", "text": msg("gitlab_issues_ask_url"),
                              "default": f"https://{host}" if "gitlab" in host else _PUBLIC})
        elif "project" not in given and not path_on(origin, url):
            questions.append({"id": "project", "text": msg("gitlab_issues_ask_project")})
    settings: dict[str, Any] = {"url": url} if url != _PUBLIC else {}
    if "project" in given:
        settings["project"] = given["project"]
    return {"questions": questions, "files": [], "findings": [], "config": settings}
