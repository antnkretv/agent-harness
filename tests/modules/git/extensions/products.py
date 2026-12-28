"""Servers in place of the API of GitHub and GitLab over one state of a project."""

import base64
import json
import re
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

MAIN = "main-token"
HEAD, OTHER = "a" * 40, "b" * 40
LINES = 10
"""Lines of each changed file the diff shows."""

Answer = tuple[int, Any]


class Refusal(Exception):
    def __init__(self, status: int, text: str) -> None:
        super().__init__(text)
        self.status = status


class Product:
    """State of a project that both servers show in their own form."""

    logins = {MAIN: "ah-ci"}
    root = ""

    def __init__(self) -> None:
        self.changes: dict[int, dict[str, Any]] = {}
        self.comments: list[dict[str, Any]] = []
        self.threads: list[dict[str, Any]] = []
        self.labeled: list[dict[str, Any]] = []
        self.members = {"dev", "ah-ci"}
        self.labels: list[str] = []
        self.branches = {"main": HEAD}
        self.tags: dict[str, str] = {}
        self.files: dict[tuple[str, str], str] = {}
        self.commits: dict[tuple[str, str], str] = {}
        self.messages: list[str] = []
        self.writes: list[tuple[str, str]] = []
        self.tokens: list[str] = []
        self.lose = False                      # запись прошла, а ответ потерян
        self.down = False
        self.role = "write"
        self.protection: dict[str, bool] | None = None
        self.unseen: set[int] = set()          # заметки, которых учетная запись не видит
        self.last = 100

    def add(self, **fields: Any) -> dict[str, Any]:
        """Puts a change of the task branch on the hosting."""
        number = len(self.changes) + 12
        self.changes[number] = {"number": number, "title": "feat: 7 Notes", "body": "Notes\n\nCloses #7", "draft": True,
                                "state": "open", "labels": ["ah"], "base": "main", "head": "feature/7-notes", "sha": HEAD,
                                "files": ["notes.txt"], "merge_sha": None, "merging": "", **fields}
        return self.changes[number]

    def said(self, author: str, body: str) -> dict[str, Any]:
        comment = {"id": self.next(), "author": author, "body": body, "at": self.now()}
        self.comments.append(comment)
        return comment

    def thread(self, *bodies: str, author: str = "ah-ci", path: str = "notes.txt", line: int = 3, **fields: Any) -> dict[str, Any]:
        """Opens a thread on a line of a file."""
        thread = {"id": f"thread{self.next()}", "path": path, "line": line, "resolved": False, "review": None,
                  "comments": [{"id": self.next(), "author": author, "body": body} for body in bodies], **fields}
        self.threads.append(thread)
        return thread

    def next(self) -> int:
        self.last += 1
        return self.last

    def now(self) -> str:
        return f"2026-12-27T10:{self.last // 60 % 60:02}:{self.last % 60:02}Z"

    def set_labels(self, change: dict[str, Any], add: list[str] = (), remove: list[str] = ()) -> None:   # type: ignore[assignment]
        for name in add:
            if name not in change["labels"]:
                change["labels"].append(name)
                self.next()
                self.labeled.append({"name": name, "at": self.now()})
        change["labels"] = [name for name in change["labels"] if name not in remove]
        self.next()

    def __call__(self, method: str, path: str, headers: dict[str, str], body: bytes) -> tuple[int, dict[str, str], bytes]:
        parts = urlsplit(path)
        query, data = dict(parse_qsl(parts.query)), json.loads(body) if body else {}
        token = (headers.get("Authorization", "").split() or [headers.get("Private-Token") or headers.get("Private-token")
                                                              or headers.get("PRIVATE-TOKEN", "")])[-1]
        self.tokens.append(token)
        login = self.logins.get(token, "")
        write = method != "GET" and not self.reads(data)
        if self.down:
            return 500, {}, b"broken"
        try:
            if write and not login:
                raise Refusal(401, "Unauthorized")
            status, found = self.route(method, parts.path.removeprefix(self.root).strip("/"), query, data, login)
        except Refusal as refusal:
            status, found = refusal.status, {"message": str(refusal)}
        if write and status < 400:
            self.writes.append((method, parts.path.removeprefix(self.root).strip("/")))
            if self.lose:
                self.lose = False
                return 502, {}, b""
        headers = self.headers()
        if isinstance(found, list) and "per_page" in query:
            size, page = int(query["per_page"]), int(query.get("page", 1))
            headers |= self.paging(page + 1 if len(found) > size * page else None)
            found = [item for item in found[size * (page - 1):size * page] if item.get("id") not in self.unseen]
        return status, headers, b"" if found is None else json.dumps(found).encode()

    def route(self, method: str, path: str, query: dict[str, str], data: dict[str, Any], login: str) -> Answer:
        for wanted, pattern, handle in self.routes():
            match = re.fullmatch(pattern, path)
            if wanted == method and match:
                return handle(*map(unquote, match.groups()), query=query, data=data, login=login)
        raise Refusal(404, f"Not Found: {method} {path}")

    def routes(self) -> Iterator[tuple[str, str, Callable[..., Answer]]]:
        raise NotImplementedError

    def reads(self, data: dict[str, Any]) -> bool:
        return False

    def headers(self) -> dict[str, str]:
        return {}

    def paging(self, following: int | None) -> dict[str, str]:
        return {}

    def change(self, number: str) -> dict[str, Any]:
        if int(number) not in self.changes:
            raise Refusal(404, "Not Found")
        return self.changes[int(number)]

    def merge(self, change: dict[str, Any], sha: str, refusals: dict[str, int]) -> str:
        """Merges a change unless its state forbids that."""
        why = "head" if change["sha"] != sha else change["state"] if change["state"] != "open" else change["merging"]
        if why:
            raise Refusal(refusals.get(why, 405), {"head": "Head branch was modified"}.get(why, "Not allowed"))
        change.update(state="merged", merge_sha="c" * 40)
        return "c" * 40


class GitHub(Product):
    root = "/api/v3/repos/acme/shop"
    settings = {"use": "github", "repo": "acme/shop"}
    env = "GH_TOKEN"

    def __init__(self) -> None:
        super().__init__()
        self.reviews: list[dict[str, Any]] = []
        self.proxy = False                     # прокси облачной сессии не пропускает GraphQL
        self.scopes: str | None = "repo"
        self.approval_closed = False           # репозиторий не дает заданию одобрять PR

    def routes(self) -> Iterator[tuple[str, str, Callable[..., Answer]]]:
        yield "POST", "api/graphql", self.graphql
        yield "GET", "api/v3/user", lambda login, **_: (200, {"login": login, "type": "User"})
        yield "GET", "", lambda **_: (200, {"default_branch": "main", "permissions": {"push": self.role == "write"}})
        yield "GET", "pulls", self.pulls
        yield "POST", "pulls", self.open
        yield "GET", r"pulls/(\d+)", lambda n, **_: (200, self.pull(self.change(n)))
        yield "PATCH", r"pulls/(\d+)", self.edit
        yield "GET", r"pulls/(\d+)/files", lambda n, **_: (200, [
            {"filename": name, "patch": f"@@ -0,0 +1,{LINES} @@"} for name in self.change(n)["files"]])
        yield "PUT", r"pulls/(\d+)/merge", lambda n, data, **_: (200, {"sha": self.merge(self.change(n), data["sha"], {"head": 409})})
        yield "GET", r"pulls/(\d+)/reviews", lambda n, **_: (200, [self.review(item) for item in self.reviews])
        yield "POST", r"pulls/(\d+)/reviews", self.submit
        yield "GET", r"pulls/(\d+)/comments", lambda n, **_: (200, [self.inline(thread, item) for thread in self.threads
                                                                    for item in thread["comments"]])
        yield "POST", r"pulls/(\d+)/comments/(\d+)/replies", self.reply
        yield "GET", r"pulls/(\d+)/ccr/review_threads", lambda n, **_: (200, [
            {"path": item["path"], "line": item["line"], "resolved": item["resolved"],
             "comment_ids": [comment["id"] for comment in item["comments"]]} for item in self.threads])
        yield "POST", r"pulls/(\d+)/ccr/ready_for_review", self.ready
        yield "POST", r"pulls/(\d+)/ccr/comments/(\d+)/resolve", lambda n, id, **_: (200, self.resolve(
            next(item for item in self.threads if str(item["comments"][0]["id"]) == id)))
        yield "GET", r"issues/(\d+)/comments", lambda n, **_: (200, [self.note(item) for item in self.comments])
        yield "POST", r"issues/(\d+)/comments", lambda n, data, login, **_: (201, self.note(self.said(login, data["body"])))
        yield "PATCH", r"issues/comments/(\d+)", self.rewrite
        yield "POST", r"issues/(\d+)/labels", self.label
        yield "DELETE", r"issues/(\d+)/labels/([^/]+)", self.unlabel
        yield "GET", r"issues/(\d+)/events", lambda n, **_: (200, [
            {"event": "labeled", "label": {"name": item["name"]}, "created_at": item["at"]} for item in self.labeled])
        yield "GET", "git/ref/heads/(.+)", lambda name, **_: self.ref(self.branches, name)
        yield "GET", "git/ref/tags/(.+)", lambda name, **_: self.ref(self.tags, name)
        yield "GET", r"git/tags/tag-(\w+)", lambda sha, **_: (200, {"object": {"type": "commit", "sha": sha}})
        yield "POST", "git/tags", lambda data, **_: (201, {"sha": f"tag-{data['object']}"})
        yield "POST", "git/refs", self.create_ref
        yield "GET", "contents/(.+)", self.content
        yield "PUT", "contents/(.+)", self.put_content
        yield "GET", "commits", lambda query, **_: (200, [{"sha": self.commits[query["sha"], query["path"]]}])
        yield "GET", "labels/(.+)", lambda name, **_: (200, {"name": name}) if name in self.labels else self.missing()
        yield "POST", "labels", lambda data, **_: (201, self.labels.append(data["name"]))
        yield "GET", "branches/(.+)/protection", self.protected
        yield "GET", "rules/branches/(.+)", lambda name, **_: (200, [])
        yield "GET", "branches/(.+)", lambda name, **_: (200, {"name": name, "protected": self.protection is not None, "protection": {
            "required_status_checks": {"contexts": ["check"] if (self.protection or {}).get("ci") else []}}})

    def reads(self, data: dict[str, Any]) -> bool:
        return str(data.get("query", "")).lstrip().startswith("query")

    def headers(self) -> dict[str, str]:
        return {} if self.scopes is None else {"X-OAuth-Scopes": self.scopes}

    def missing(self) -> Answer:
        raise Refusal(404, "Not Found")

    def user(self, login: str) -> dict[str, Any]:
        return {"user": {"login": login, "type": "User"}, "author_association": "MEMBER" if login in self.members else "NONE"}

    def pull(self, change: dict[str, Any]) -> dict[str, Any]:
        behind = {"conflict": "dirty", "behind": "behind", "approval": "blocked"}
        return {"number": change["number"], "node_id": f"PR_{change['number']}", "title": change["title"], "body": change["body"],
                "html_url": f"https://hub/{change['number']}", "draft": change["draft"],
                "state": "open" if change["state"] == "open" else "closed",
                "merged_at": self.now() if change["state"] == "merged" else None, "merge_commit_sha": change["merge_sha"],
                "labels": [{"name": name} for name in change["labels"]], "base": {"ref": change["base"]},
                "head": {"ref": change["head"], "sha": change["sha"]}, "mergeable": change["merging"] != "conflict",
                "mergeable_state": behind.get(change["merging"], "clean")}

    def pulls(self, query: dict[str, str], **_: Any) -> Answer:
        state, head = query.get("state", "open"), query["head"].removeprefix("acme:")
        return 200, [self.pull(change) for change in reversed(self.changes.values())
                     if change["head"] == head and (state == "all" or (state == "open") == (change["state"] == "open"))]

    def open(self, data: dict[str, Any], **_: Any) -> Answer:
        if any(change["head"] == data["head"] and change["state"] == "open" for change in self.changes.values()):
            raise Refusal(422, "A pull request already exists")
        return 201, self.pull(self.add(title=data["title"], body=data["body"], draft=data["draft"], base=data["base"],
                                       head=data["head"], labels=[]))

    def edit(self, number: str, data: dict[str, Any], **_: Any) -> Answer:
        change = self.change(number)
        change.update({key: data[key] for key in ("title", "body", "base", "state") if key in data})
        return 200, self.pull(change)

    def ready(self, number: str, **_: Any) -> Answer:
        self.change(number)["draft"] = False
        return 200, {}

    def resolve(self, thread: dict[str, Any]) -> dict[str, Any]:
        thread["resolved"] = True
        return {}

    def graphql(self, data: dict[str, Any], login: str, **_: Any) -> Answer:
        if self.proxy:
            raise Refusal(403, "GraphQL is not enabled for this session, use REST pulls/{n}/ccr/ routes")
        query, given = data["query"], data.get("variables", {})
        if "viewer" in query:
            return 200, {"data": {"viewer": {"__typename": "User", "login": login}}}
        if "markPullRequestReadyForReview" in query:
            self.ready(next(value for value in given.values()).removeprefix("PR_"))
            return 200, {"data": {}}
        if "resolveReviewThread" in query:
            found = [item for item in self.threads if item["id"] in given.values()]
            if not found:
                return 200, {"data": None, "errors": [{"type": "NOT_FOUND", "message": "no thread"}]}
            return 200, {"data": self.resolve(found[0])}
        nodes = [{"id": item["id"], "path": item["path"], "line": item["line"], "isResolved": item["resolved"], "comments": {"nodes": [
            {"databaseId": comment["id"], "author": {"__typename": "User", "login": comment["author"]}, "body": comment["body"]}
            for comment in item["comments"]]}} for item in self.threads]
        return 200, {"data": {"repository": {"pullRequest": {"reviewThreads": {
            "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": nodes}}}}}

    def note(self, item: dict[str, Any]) -> dict[str, Any]:
        return {"id": item["id"], "body": item["body"], "html_url": f"https://hub/12#{item['id']}", "created_at": item["at"],
                **self.user(item["author"])}

    def rewrite(self, id: str, data: dict[str, Any], **_: Any) -> Answer:
        comment = next(item for item in self.comments if str(item["id"]) == id)
        comment["body"] = data["body"]
        return 200, self.note(comment)

    def review(self, item: dict[str, Any]) -> dict[str, Any]:
        return {"id": item["id"], "state": item["state"], "commit_id": item["sha"], "body": item["body"], "submitted_at": item["at"],
                **self.user(item["author"])}

    def submit(self, number: str, data: dict[str, Any], login: str, **_: Any) -> Answer:
        if any(item["path"] not in self.change(number)["files"] or item["line"] > LINES for item in data.get("comments", [])):
            raise Refusal(422, "Line must be part of the diff")
        if data["event"] == "APPROVE" and self.approval_closed:
            raise Refusal(422, "GitHub Actions is not permitted to approve pull requests.")
        state = {"APPROVE": "APPROVED", "REQUEST_CHANGES": "CHANGES_REQUESTED"}[data["event"]]
        review = {"id": self.next(), "state": state, "sha": data["commit_id"], "body": data["body"], "author": login, "at": self.now()}
        self.reviews.append(review)
        for item in data.get("comments", []):
            self.thread(item["body"], author=login, path=item["path"], line=item["line"], review=review["id"])
        return 200, self.review(review)

    def inline(self, thread: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
        return {"id": item["id"], "path": thread["path"], "line": thread["line"], "body": item["body"],
                "pull_request_review_id": thread["review"], "html_url": f"https://hub/12#r{item['id']}",
                **({} if item is thread["comments"][0] else {"in_reply_to_id": thread["comments"][0]["id"]}), **self.user(item["author"])}

    def reply(self, number: str, id: str, data: dict[str, Any], login: str, **_: Any) -> Answer:
        thread = next(item for item in self.threads if str(item["comments"][0]["id"]) == id)
        thread["comments"].append({"id": self.next(), "author": login, "body": data["body"]})
        return 201, self.inline(thread, thread["comments"][-1])

    def label(self, number: str, data: dict[str, Any], **_: Any) -> Answer:
        self.set_labels(self.change(number), add=data["labels"])
        return 200, []

    def unlabel(self, number: str, name: str, **_: Any) -> Answer:
        if name not in self.change(number)["labels"]:
            raise Refusal(404, "Label does not exist")
        self.set_labels(self.change(number), remove=[name])
        return 200, []

    def ref(self, known: dict[str, str], name: str) -> Answer:
        if name not in known:
            raise Refusal(404, "Not Found")
        annotated = known[name].startswith("tag-")
        return 200, {"object": {"type": "tag" if annotated else "commit", "sha": known[name]}}

    def create_ref(self, data: dict[str, Any], **_: Any) -> Answer:
        _refs, kind, name = data["ref"].split("/", 2)
        known = self.branches if kind == "heads" else self.tags
        if name in known:
            raise Refusal(422, "Reference already exists")
        known[name] = data["sha"]
        return 201, {}

    def content(self, path: str, query: dict[str, str], **_: Any) -> Answer:
        if (query["ref"], path) not in self.files:
            raise Refusal(404, "Not Found")
        text = self.files[query["ref"], path]
        return 200, {"type": "file", "sha": f"blob-{text}", "content": base64.encodebytes(text.encode()).decode()}

    def put_content(self, path: str, data: dict[str, Any], **_: Any) -> Answer:
        key = data["branch"], path
        if key in self.files and data.get("sha") != f"blob-{self.files[key]}":
            raise Refusal(409, "sha does not match")
        self.files[key] = base64.b64decode(data["content"]).decode()
        self.commits[key] = f"{self.next():040}"
        self.messages.append(data["message"])
        return 200, {"commit": {"sha": self.commits[key]}}

    def protected(self, name: str, **_: Any) -> Answer:
        if self.protection is None:
            raise Refusal(404, "Branch not protected")
        count = {"required_approving_review_count": 1}
        return 200, {"required_pull_request_reviews": count} if self.protection["approval"] else {}


class GitLab(Product):
    root = "/api/v4/projects/acme%2Fshop"
    settings = {"use": "gitlab", "project": "acme/shop"}
    env = "GITLAB_TOKEN"

    def __init__(self) -> None:
        super().__init__()
        self.approved: set[str] = set()

    def routes(self) -> Iterator[tuple[str, str, Callable[..., Answer]]]:
        yield "GET", "api/v4/user", lambda login, **_: (200, {"username": login, "id": login}) if login else self.denied()
        yield "GET", "", lambda **_: (200, {"id": 1, "default_branch": "main", "merge_method": "merge",
                                            "only_allow_merge_if_pipeline_succeeds": bool((self.protection or {}).get("ci"))})
        yield "GET", "members/all/(.+)", self.member
        yield "GET", "merge_requests", self.requests
        yield "POST", "merge_requests", self.open
        yield "GET", r"merge_requests/(\d+)", lambda n, **_: (200, self.request(self.change(n)))
        yield "PUT", r"merge_requests/(\d+)", self.edit
        yield "GET", r"merge_requests/(\d+)/diffs", lambda n, **_: (200, [
            {"new_path": name, "old_path": name} for name in self.change(n)["files"]])
        yield "PUT", r"merge_requests/(\d+)/merge", self.merge_request
        yield "GET", r"merge_requests/(\d+)/notes", lambda n, **_: (200, [
            *map(self.note, self.comments), *(self.diff_note(thread, item) for thread in self.threads for item in thread["comments"])])
        yield "POST", r"merge_requests/(\d+)/notes", lambda n, data, login, **_: (201, self.note(self.said(login, data["body"])))
        yield "PUT", r"merge_requests/(\d+)/notes/(\d+)", self.rewrite
        yield "GET", r"merge_requests/(\d+)/discussions", lambda n, **_: (200, [
            {"id": "lone", "notes": list(map(self.note, self.comments[:1]))},
            *({"id": item["id"], "notes": [self.diff_note(item, note) for note in item["comments"]]} for item in self.threads)])
        yield "POST", r"merge_requests/(\d+)/discussions", self.discuss
        yield "POST", r"merge_requests/(\d+)/discussions/(\w+)/notes", self.reply
        yield "PUT", r"merge_requests/(\d+)/discussions/(\w+)", self.resolve
        yield "GET", r"merge_requests/(\d+)/resource_label_events", lambda n, **_: (200, [
            {"action": "add", "label": {"name": item["name"]}, "created_at": item["at"].replace("Z", ".000Z")} for item in self.labeled])
        yield "GET", r"merge_requests/(\d+)/approvals", lambda n, **_: (200, {
            "approved_by": [{"user": {"username": name}} for name in self.approved]})
        yield "POST", r"merge_requests/(\d+)/approve", self.approve
        yield "POST", r"merge_requests/(\d+)/unapprove", self.unapprove
        yield "GET", "repository/branches/([^/]+)", self.branch
        yield "POST", "repository/branches", lambda data, **_: self.create(self.branches, data["branch"], data["ref"])
        yield "GET", "repository/tags/([^/]+)", self.tag
        yield "POST", "repository/tags", lambda data, **_: self.create(self.tags, data["tag_name"], data["ref"])
        yield "GET", "repository/files/([^/]+)", self.content
        yield "POST", "repository/commits", self.commit
        yield "GET", "labels/(.+)", self.known_label
        yield "POST", "labels", lambda data, **_: (201, self.labels.append(data["name"]))
        yield "GET", "approval_rules", lambda **_: (200, [{"approvals_required": int(bool((self.protection or {}).get("approval")))}])

    def paging(self, following: int | None) -> dict[str, str]:
        return {"X-Next-Page": str(following or "")}

    def denied(self) -> Answer:
        raise Refusal(401, "Unauthorized")

    def member(self, id: str, **_: Any) -> Answer:
        if id not in self.members:
            raise Refusal(404, "Not found")
        return 200, {"access_level": {"ah-ci": 40 if self.role == "write" else 30}.get(id, 30)}

    def request(self, change: dict[str, Any]) -> dict[str, Any]:
        status = {"conflict": "conflict", "behind": "need_rebase", "approval": "not_approved"}.get(change["merging"], "mergeable")
        return {"iid": change["number"], "title": ("Draft: " if change["draft"] else "") + change["title"], "description": change["body"],
                "web_url": f"https://hub/{change['number']}", "draft": change["draft"],
                "state": {"open": "opened"}.get(change["state"], change["state"]), "labels": change["labels"],
                "target_branch": change["base"], "source_branch": change["head"], "sha": change["sha"], "source_project_id": 1,
                "target_project_id": 1, "merge_commit_sha": change["merge_sha"], "detailed_merge_status": status,
                "has_conflicts": change["merging"] == "conflict",
                "diff_refs": {"base_sha": OTHER, "start_sha": OTHER, "head_sha": change["sha"]}}

    def requests(self, query: dict[str, str], **_: Any) -> Answer:
        state = query.get("state", "all")
        found = [self.request(change) for change in reversed(self.changes.values()) if change["head"] == query["source_branch"]]
        return 200, [item for item in found if state in ("all", item["state"])]

    def titled(self, title: str) -> dict[str, Any]:
        return {"title": title.removeprefix("Draft: "), "draft": title.startswith("Draft: ")}

    def open(self, data: dict[str, Any], **_: Any) -> Answer:
        if any(change["head"] == data["source_branch"] and change["state"] == "open" for change in self.changes.values()):
            raise Refusal(409, "Another open merge request already exists")
        labels = [name for name in data.get("labels", "").split(",") if name]
        change = self.add(**self.titled(data["title"]), body=data["description"], base=data["target_branch"],
                          head=data["source_branch"], labels=[])
        self.set_labels(change, add=labels)
        return 201, self.request(change)

    def edit(self, number: str, data: dict[str, Any], **_: Any) -> Answer:
        change = self.change(number)
        names = {"description": "body", "target_branch": "base"}
        change.update({names[key]: value for key, value in data.items() if key in names})
        change.update(self.titled(data["title"]) if "title" in data else {})
        change.update({"state": "closed"} if data.get("state_event") == "close" else {})
        self.set_labels(change, *([name for name in data.get(key, "").split(",") if name] for key in ("add_labels", "remove_labels")))
        return 200, self.request(change)

    def merge_request(self, number: str, data: dict[str, Any], **_: Any) -> Answer:
        self.merge(self.change(number), data["sha"], {"head": 409, "conflict": 422})
        self.messages.append(data.get("squash_commit_message", ""))
        return 200, self.request(self.change(number))

    def note(self, item: dict[str, Any]) -> dict[str, Any]:
        return {"id": item["id"], "type": None, "body": item["body"], "author": {"username": item["author"], "id": item["author"]},
                "created_at": item["at"].replace("Z", ".000Z"), "system": False, "resolvable": False}

    def diff_note(self, thread: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
        return {**self.note({"at": self.now(), **item}), "type": "DiffNote", "resolvable": True, "resolved": thread["resolved"],
                "position": {"new_path": thread["path"], "new_line": thread["line"], "head_sha": HEAD}}

    def rewrite(self, number: str, id: str, data: dict[str, Any], **_: Any) -> Answer:
        comment = next(item for item in self.comments if str(item["id"]) == id)
        comment["body"] = data["body"]
        return 200, self.note(comment)

    def discuss(self, number: str, data: dict[str, Any], login: str, **_: Any) -> Answer:
        place = data["position"]
        if place["new_path"] not in self.change(number)["files"] or place["new_line"] > LINES:
            raise Refusal(400, "line_code can't be blank")
        thread = self.thread(data["body"], author=login, path=place["new_path"], line=place["new_line"])
        return 201, {"id": thread["id"], "notes": [self.diff_note(thread, thread["comments"][0])]}

    def reply(self, number: str, id: str, data: dict[str, Any], login: str, **_: Any) -> Answer:
        thread = self.found(id)
        thread["comments"].append({"id": self.next(), "author": login, "body": data["body"]})
        return 201, self.diff_note(thread, thread["comments"][-1])

    def resolve(self, number: str, id: str, query: dict[str, str], data: dict[str, Any], **_: Any) -> Answer:
        self.found(id)["resolved"] = str({**query, **data}["resolved"]).lower() == "true"
        return 200, {}

    def found(self, id: str) -> dict[str, Any]:
        for thread in self.threads:
            if thread["id"] == id:
                return thread
        raise Refusal(404, "Discussion Not Found")

    def approve(self, number: str, login: str, **_: Any) -> Answer:
        if login in self.approved:
            raise Refusal(401, "Unauthorized")
        self.approved.add(login)
        return 201, {}

    def unapprove(self, number: str, login: str, **_: Any) -> Answer:
        if login not in self.approved:
            raise Refusal(404, "Not Found")
        self.approved.remove(login)
        return 201, {}

    def branch(self, name: str, **_: Any) -> Answer:
        if name not in self.branches:
            raise Refusal(404, "Branch Not Found")
        return 200, {"name": name, "commit": {"id": self.branches[name]}, "protected": self.protection is not None}

    def tag(self, name: str, **_: Any) -> Answer:
        if name not in self.tags:
            raise Refusal(404, "Tag Not Found")
        return 200, {"name": name, "target": "d" * 40, "commit": {"id": self.tags[name]}}

    def create(self, known: dict[str, str], name: str, sha: str) -> Answer:
        if name in known:
            raise Refusal(400, "already exists")
        known[name] = sha
        return 201, {}

    def content(self, path: str, query: dict[str, str], **_: Any) -> Answer:
        key = query["ref"], path
        if key not in self.files:
            raise Refusal(404, "File Not Found")
        return 200, {"content": base64.b64encode(self.files[key].encode()).decode(), "last_commit_id": self.commits[key]}

    def commit(self, data: dict[str, Any], **_: Any) -> Answer:
        [action] = data["actions"]
        key = data["branch"], action["file_path"]
        if (action["action"] == "update") != (key in self.files):
            raise Refusal(400, "A file with this name exists or does not")
        self.files[key], self.commits[key] = action["content"], f"{self.next():040}"
        self.messages.append(data["commit_message"])
        return 201, {"id": self.commits[key]}

    def known_label(self, name: str, **_: Any) -> Answer:
        if name not in self.labels:
            raise Refusal(404, "Label Not Found")
        return 200, {"name": name}
