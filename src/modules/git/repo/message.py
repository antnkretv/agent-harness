"""Commit messages by the templates of the module."""

from collections.abc import Mapping
from typing import Any

from core.api import data
from core.api.types import ApiError

from ..messages import msg
from ..types import CommitFields
from . import refs, texts


def title(fields: Mapping[str, Any], issue: str = "") -> str:
    """Returns the title of a commit."""
    return refs.render("commit-title", {"Type": fields["type"], "Scope": fields.get("scope", ""), "IssueKey": texts.reference(issue),
                                        "Breaking": "!" if fields.get("breaking") else "", "Summary": " ".join(fields["summary"].split())})


def compose(fields: Mapping[str, Any], branch: str, issue: str = "") -> str:
    """Returns the whole message of a commit that keeps to the settings."""
    if found := wrong(fields, issue):
        raise ApiError("; ".join(found))
    return whole(title(fields, issue), branch, fields.get("body", "").strip(), issue)


def whole(head: str, branch: str, body: str = "", issue: str = "") -> str:
    """Returns the whole message of a commit by its title."""
    values = {"Title": head, "Body": body, "Branch": branch, "IssueKey": issue}
    return texts.compose("commit-message", values.get)


def wrong(fields: Mapping[str, Any], issue: str = "") -> list[str]:
    """Returns what differs in commit fields from their form, the template of a title and the limits."""
    found = data.problem(fields, CommitFields)
    return [found] if found else problems(title(fields, issue), fields.get("body", "").strip())


def problems(head: str, body: str) -> list[str]:
    """Returns what differs from the template of a title and the limits."""
    if not head.strip():
        return [msg("title_empty")]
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
    return next((line.partition("${Branch}")[0] for line in texts.template("commit-message").splitlines() if "${Branch}" in line), None)


def of_task(name: str, branch: str) -> bool:
    """Tells whether a message names its own branch or another task branch."""
    return name == branch or refs.parse("branch", name)["valid"]


def branches(text: str, start: str | None) -> set[str]:
    """Returns the branches a message names in lines with this beginning."""
    return {line.removeprefix(start).strip() for line in text.splitlines() if start and line.startswith(start)}
