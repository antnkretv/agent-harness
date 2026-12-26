"""Answers of ah init."""

from urllib.parse import urlsplit

from core.api import InitIn, InitOut, Question

from ..messages import msg


def answers(i: InitIn) -> InitOut:
    """Returns questions left and the settings."""
    given = {name: value.rstrip("/") for name, value in i["answers"].items()}
    texts = {"url": msg("jira_ask_url"), "project": msg("jira_ask_project")}
    questions: list[Question] = [{"id": name, "text": text} for name, text in texts.items() if name not in given]
    if (urlsplit(given.get("url", "")).hostname or "").endswith(".atlassian.net") and "email" not in given:
        questions.append({"id": "email", "text": msg("jira_ask_email")})
    return {"questions": questions, "files": [], "findings": [], "config": given}
