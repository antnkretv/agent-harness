"""Commit messages by the templates of the module."""

from core.api.types import ApiError

from ..messages import msg
from ..types import CommitFields
from . import refs, texts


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
    return texts.compose("commit-message", values.get)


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
    return next((line.partition("${Branch}")[0] for line in texts.template("commit-message").splitlines() if "${Branch}" in line), None)


def of_task(name: str, branch: str) -> bool:
    """Tells whether a message names its own branch or another task branch."""
    return name == branch or refs.parse("branch", name)["valid"]


def branches(text: str, start: str | None) -> set[str]:
    """Returns the branches a message names in lines with this beginning."""
    return {line.removeprefix(start).strip() for line in text.splitlines() if start and line.startswith(start)}
