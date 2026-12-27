"""Review threads of a PR."""

from typing import Any

from core.api.types import ApiError
from modules.git.types import Comment, Thread

from ..messages import msg
from .client import Client, account

_THREADS = """query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) { pullRequest(number: $number) { reviewThreads(first: 100, after: $after) {
    pageInfo { hasNextPage endCursor }
    nodes { id path line isResolved comments(first: 100) { nodes { databaseId author { __typename login } body } } }
  } } }
}"""
_RESOLVE = "mutation($thread: ID!) { resolveReviewThread(input: {threadId: $thread}) { thread { id } } }"


def threads(client: Client, number: int) -> list[Thread]:
    """Returns threads of a PR."""
    owner, _, name = client.repo.partition("/")
    found: list[Thread] = []
    after = None
    while True:
        data = client.graphql(_THREADS, {"owner": owner, "name": name, "number": number, "after": after}, lambda: None)
        if data is None:
            return _without_graphql(client, number)
        page = data["repository"]["pullRequest"]["reviewThreads"]
        found += [_thread(node["id"], node["isResolved"], node, [
            {"id": str(item["databaseId"]), "author": account(item["author"]), "body": item["body"]}
            for item in node["comments"]["nodes"]]) for node in page["nodes"]]
        if not page["pageInfo"]["hasNextPage"]:
            return found
        after = page["pageInfo"]["endCursor"]


def thread(client: Client, number: int, id_: str) -> Thread:
    """Returns a thread of a PR, which has to exist."""
    found = next((item for item in threads(client, number) if item["id"] == id_), None)
    if not found:
        raise ApiError(msg("github_no_thread", number, id_))
    return found


# В облачной сессии id треда - id его первого комментария.
def resolve(client: Client, number: int, id_: str) -> None:
    """Resolves a thread."""
    client.graphql(_RESOLVE, {"thread": id_}, lambda: client.call("POST", f"/pulls/{number}/ccr/comments/{id_}/resolve"))


def _without_graphql(client: Client, number: int) -> list[Thread]:
    known = {str(item["id"]): item for item in client.pages(f"/pulls/{number}/comments")}
    found = []
    for node in client.pages(f"/pulls/{number}/ccr/review_threads"):
        comments: list[Comment] = [{"id": id_, "author": (known[id_]["user"] or {}).get("login", ""), "body": known[id_]["body"]}
                                   for id_ in map(str, node["comment_ids"]) if id_ in known]
        if comments:
            found.append(_thread(comments[0]["id"], node["resolved"], node, comments))
    return found


def _thread(id_: str, resolved: bool, node: dict[str, Any], comments: list[Comment]) -> Thread:
    found: Thread = {"id": id_, "resolved": resolved, "path": node["path"], "comments": comments}
    if node.get("line"):   # у треда на прошлом диффе строки нет
        found["line"] = node["line"]
    return found
