"""Commit messages by the templates of the module."""

import re

from core.api import config, context
from core.api.types import ApiError

from ..messages import msg
from ..types import CommitFields
from . import local, refs

_EMPTY = "\0"


def title(fields: CommitFields, issue: str = "") -> str:
    """Returns the title of a commit."""
    return refs.render("commit-title", {"Type": fields["type"], "Scope": fields.get("scope", ""), "IssueKey": issue,
                                        "Breaking": "!" if fields.get("breaking") else "", "Summary": " ".join(fields["summary"].split())})


def compose(fields: CommitFields, branch: str, issue: str = "") -> str:
    """Returns the whole message of a commit that keeps to the settings."""
    head, body = title(fields, issue), fields.get("body", "").strip()
    wrong = problems(head, body)
    if wrong:
        raise ApiError("; ".join(wrong))
    values = {"Title": head, "Body": body, "Branch": branch, "IssueKey": issue}
    text = re.sub(r"\$\{(\w+)\}", lambda found: values.get(found[1], found[0]) or _EMPTY, _template())
    lines = "\n".join(line for line in text.splitlines() if _EMPTY not in line)
    return re.sub(r"\n{3,}", "\n\n", lines).strip()


def problems(head: str, body: str) -> list[str]:
    """Returns what differs from the template of a title and the limits."""
    values, parsed = refs.settings(), refs.parse("commit-title", head)
    found = [] if parsed["valid"] else list(parsed["errors"])
    if len(head) > values["commitTitleMax"]:
        found.append(msg("title_long", len(head), values["commitTitleMax"]))
    if (words := len(body.split())) > values["commitBodyWords"]:
        found.append(msg("body_long", words, values["commitBodyWords"]))
    return found


# Имя трейлера задает шаблон, без ветки в шаблоне узнать ее нельзя.
def branch_line() -> str | None:
    """Returns the beginning of the message line that names the branch."""
    return next((line.partition("${Branch}")[0] for line in _template().splitlines() if "${Branch}" in line), None)


def of_task(name: str, branch: str) -> bool:
    """Tells whether a message names its own branch or another task branch."""
    return name == branch or refs.parse("branch", name)["valid"]


def branches(text: str, start: str | None) -> set[str]:
    """Returns the branches a message names in lines with this beginning."""
    return {line.removeprefix(start).strip() for line in text.splitlines() if start and line.startswith(start)}


def _template() -> str:
    source = config.source("git.commit-message")
    if source["source"] == "default":
        return context.render("git/commit-message", {})
    file: str = source["value"]
    try:
        return (local.top() / file).read_text(encoding="utf-8")
    except (OSError, ValueError) as error:
        raise ApiError(msg("template_unreadable", error)) from None
