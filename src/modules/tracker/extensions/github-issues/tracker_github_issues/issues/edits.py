"""Who changed the text of an issue last."""

from contextlib import suppress
from typing import Any

from core.api.types import ApiError

from .api import graphql, repo

_QUERY = """query($owner: String!, $name: String!, $number: Int!) {
  viewer { login }
  repository(owner: $owner, name: $name) { issue(number: $number) {
    lastEditedAt
    editor { __typename login }
    timelineItems(itemTypes: RENAMED_TITLE_EVENT, last: 1) {
      nodes { ... on RenamedTitleEvent { createdAt actor { __typename login } } }
    }
  } }
}"""


# От имени владельца токена пишут и он сам, и комплект, поэтому его правка - неизвестно чья. GraphQL доступен не
# каждому токену и прокси, задача читается и без него.
def edited_by_human(key: str) -> bool | None:
    """Tells whether a person made the last edit, None if it is not known."""
    with suppress(ApiError):
        owner, name = repo().split("/")
        found = graphql(_QUERY, {"owner": owner, "name": name, "number": int(key)})
        issue = found["repository"]["issue"]
        edits: list[tuple[str, Any]] = [(node["createdAt"], node["actor"]) for node in issue["timelineItems"]["nodes"]]
        if issue["lastEditedAt"]:
            edits.append((issue["lastEditedAt"], issue["editor"]))
        author = max(edits, key=lambda edit: edit[0])[1] if edits else None
        if author and author["__typename"] == "Bot":
            return False
        if author and author["login"] != found["viewer"]["login"]:
            return True
    return None
