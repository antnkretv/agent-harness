"""Servers in place of GitHub, GitLab and Jira: issues in memory behind the REST paths of each product."""

import base64
import json
import re
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

ME, PERSON = "kit", "anna"
TOKEN = "t0ken"


def page(items: list[Any], query: dict[str, str]) -> list[Any]:
    size, number = int(query.get("per_page", 20)), int(query.get("page", 1))
    return items[size * (number - 1):size * number]


class Server:
    """Issues of one project and what people do with them."""

    def __init__(self) -> None:
        self.issues: list[dict[str, Any]] = []
        self.writes: list[tuple[str, str]] = []   # принятые запросы на запись
        self.lost = False                         # ответ на следующую запись не дойдет
        self.denied: set[str] = set()             # права, которых у токена нет
        self.labels: list[str] = []               # метки проекта
        self.count = 0

    def number(self) -> int:
        self.count += 1
        return self.count

    def add(self, title: str = "Discount", body: str = "Round it", labels: Any = (), author: str = PERSON, **fields: Any) -> str:
        """Creates an issue and returns its key."""
        self.issues.append({"n": self.number(), "title": title, "body": body, "labels": list(labels), "author": author,
                            "status": "To Do", "assignees": [], "comments": [], "edits": [], "properties": {}, "links": {},
                            **fields})
        return self.key(self.issues[-1])

    def key(self, issue: dict[str, Any]) -> str:
        return str(issue["n"])

    def issue(self, key: str) -> dict[str, Any]:
        return next(issue for issue in self.issues if self.key(issue) == key)

    def say(self, key: str, body: str, author: str = PERSON) -> dict[str, Any]:
        self.issue(key)["comments"].append({"id": self.number(), "body": body, "author": author, "properties": []})
        return self.issue(key)["comments"][-1]

    def edit(self, key: str, author: str = PERSON, **fields: Any) -> None:
        self.issue(key).update(fields)
        self.issue(key)["edits"].append({"id": self.number(), "author": author, "fields": list(fields)})

    def __call__(self, method: str, path: str, headers: dict[str, str], body: bytes) -> tuple[int, dict[str, str], bytes]:
        parts = urlsplit(path)
        query = {name: values[0] for name, values in parse_qs(parts.query).items()}
        status, answer = 401, {"message": "Bad credentials"}
        if self.signed({name.lower(): value for name, value in headers.items()}):
            status, answer = self.answer(method, parts.path, query, json.loads(body) if body else {})
            if method != "GET" and status < 300 and not parts.path.endswith("graphql"):
                self.writes.append((method, parts.path))
                if self.lost:
                    self.lost, status, answer = False, 502, {"message": "Bad gateway"}
        return status, {}, json.dumps(answer).encode() if answer is not None else b""

    def signed(self, headers: dict[str, str]) -> bool:
        raise NotImplementedError

    def answer(self, method: str, path: str, query: dict[str, str], data: dict[str, Any]) -> tuple[int, Any]:
        raise NotImplementedError


class GitHub(Server):
    repo = "/api/v3/repos/acme/shop"

    def signed(self, headers: dict[str, str]) -> bool:
        return headers.get("authorization", "").lower() == f"bearer {TOKEN}"

    def answer(self, method: str, path: str, query: dict[str, str], data: dict[str, Any]) -> tuple[int, Any]:
        route = (method, *path.removeprefix(self.repo).strip("/").split("/"))
        match route:
            case ("GET", "api", "v3", "user"):
                return 200, self.person(ME)
            case ("POST", "api", "graphql"):
                return 200, {"data": self.history(data["variables"])}
            case ("GET", "labels"):
                return 200, page([{"name": label} for label in self.labels], query)
            case ("GET", "api", "v3", "search", "issues"):
                words = re.findall(r'"([^"]*)"|(\S+)', query["q"])
                assert ("", "repo:acme/shop") in words and ("", "is:issue") in words
                texts = re.findall(r'(?:^| )"([^"]*)"', query["q"])
                found = [issue for issue in self.issues if all(text in issue["title"] + issue["body"] for text in texts)
                         and all(label in issue["labels"] for label in re.findall(r'label:"([^"]*)"', query["q"]))]
                return 200, {"items": page([self.shown(issue) for issue in found], query), "incomplete_results": False}
            case ("GET", "issues"):
                wanted = [label for label in query.get("labels", "").split(",") if label]
                return 200, page([self.shown(issue) for issue in reversed(self.issues)
                                  if query.get("state", "open") in ("all", self.shown(issue)["state"])
                                  and set(wanted) <= set(issue["labels"])
                                  and query.get("creator", issue["author"]) == issue["author"]], query)
            case ("POST", "issues"):
                if "write" in self.denied:
                    return 403, {"message": "Resource not accessible by personal access token"}
                if "title" not in data:
                    return 422, {"message": "Validation Failed"}
                self.add(data["title"], data.get("body", ""), data.get("labels", []), ME)
                return 201, self.shown(self.issues[-1])
            case ("PATCH", "issues", "comments", number):
                comment = next(c for issue in self.issues for c in issue["comments"] if str(c["id"]) == number)
                comment["body"] = data["body"]
                return 200, self.comment(comment)
            case (_, "issues", key, *rest):
                if key not in map(self.key, self.issues):
                    return 404, {"message": "Not Found"}
                return self.one(method, key, rest, query, data)
        return 404, {"message": "Not Found"}

    def one(self, method: str, key: str, rest: list[str], query: dict[str, str], data: dict[str, Any]) -> tuple[int, Any]:
        issue = self.issue(key)
        match (method, *rest):
            case ("GET",):
                return 200, self.shown(issue)
            case ("PATCH",):
                if {"title", "body"} & data.keys():
                    self.edit(key, ME, **{name: data[name] for name in ("title", "body") if name in data})
                if "labels" in data:   # замена списка стирает метку, которую человек поставил рядом
                    return 422, {"message": "labels are replaced"}
                if "state" in data:
                    issue["status"] = "Done" if data["state"] == "closed" else "To Do"
                return 200, self.shown(issue)
            case ("GET", "comments"):
                return 200, page([self.comment(comment) for comment in issue["comments"]], query)
            case ("POST", "comments"):
                return 201, self.comment(self.say(key, data["body"], ME))
            case ("POST", "labels"):
                known = [label.lower() for label in issue["labels"]]
                issue["labels"] += [label for label in data["labels"] if label.lower() not in known]
                return 200, [{"name": label} for label in issue["labels"]]
            case ("DELETE", "labels", name):
                issue["labels"] = [label for label in issue["labels"] if label.lower() != unquote(name).lower()]
                return 200, [{"name": label} for label in issue["labels"]]
            case ("POST", "assignees"):
                issue["assignees"] += [name for name in data["assignees"] if name in (ME, PERSON)
                                       and name not in issue["assignees"]]
                return 201, self.shown(issue)
        return 404, {"message": "Not Found"}

    def person(self, login: str) -> dict[str, Any]:
        return {"login": login, "type": "Bot" if login.endswith("[bot]") else "User"}

    def shown(self, issue: dict[str, Any]) -> dict[str, Any]:
        return {"number": issue["n"], "title": issue["title"], "body": issue["body"], "user": self.person(issue["author"]),
                "html_url": f"https://github.test/acme/shop/issues/{issue['n']}",
                "state": "closed" if issue["status"] == "Done" else "open",
                "labels": [{"name": label} for label in issue["labels"]],
                "assignees": [self.person(login) for login in issue["assignees"]],
                **({"pull_request": {}} if issue.get("change") else {})}

    def comment(self, comment: dict[str, Any]) -> dict[str, Any]:
        return {"id": comment["id"], "body": comment["body"], "user": self.person(comment["author"]),
                "html_url": f"https://github.test/comment/{comment['id']}"}

    def history(self, variables: dict[str, Any]) -> dict[str, Any]:
        def actor(edit: dict[str, Any]) -> dict[str, str]:
            return {"__typename": self.person(edit["author"])["type"], "login": edit["author"].removesuffix("[bot]")}

        edits = self.issue(str(variables["number"]))["edits"]
        body = [edit for edit in edits if "body" in edit["fields"]][-1:]
        names = [edit for edit in edits if "title" in edit["fields"]][-1:]
        return {"viewer": {"login": ME}, "repository": {"issue": {
            "lastEditedAt": f"2026-12-01T00:00:{body[0]['id']:02}Z" if body else None,
            "editor": actor(body[0]) if body else None,
            "timelineItems": {"nodes": [{"createdAt": f"2026-12-01T00:00:{edit['id']:02}Z", "actor": actor(edit)}
                                        for edit in names]}}}}


class GitLab(Server):
    project = "/api/v4/projects/acme%2Fshop"

    def signed(self, headers: dict[str, str]) -> bool:
        return headers.get("private-token") == TOKEN

    def answer(self, method: str, path: str, query: dict[str, str], data: dict[str, Any]) -> tuple[int, Any]:
        route = (method, *path.removeprefix(self.project).removeprefix("/api/v4").strip("/").split("/"))
        match route:
            case ("GET", "user"):
                return 200, self.person(ME)
            case ("GET", "users"):
                return 200, [self.person(name) for name in (ME, PERSON) if name == query["username"]]
            case ("GET", "labels"):
                return 200, page([{"name": label} for label in self.labels], query)
            case ("GET", "personal_access_tokens", "self"):
                return 200, {"scopes": ["read_api"] if "write" in self.denied else ["api"]}
            case ("GET", "issues"):
                wanted = [label for label in query.get("labels", "").split(",") if label]
                return 200, page([self.shown(issue) for issue in reversed(self.issues)
                                  if query.get("state", "all") in ("all", self.shown(issue)["state"])
                                  and set(wanted) <= set(issue["labels"])
                                  and (query.get("scope") != "created_by_me" or issue["author"] == ME)
                                  and query.get("search", "") in issue["title"] + issue["body"]], query)
            case ("POST", "issues"):
                self.add(data["title"], data.get("description", ""), filter(None, data.get("labels", "").split(",")), ME)
                return 201, self.shown(self.issues[-1])
            case (_, "issues", key, *rest):
                if key not in map(self.key, self.issues):
                    return 404, {"message": "404 Not found"}
                return self.one(method, key, rest, query, data)
        return 404, {"message": "404 Not found"}

    def one(self, method: str, key: str, rest: list[str], query: dict[str, str], data: dict[str, Any]) -> tuple[int, Any]:
        issue = self.issue(key)
        match (method, *rest):
            case ("GET",):
                return 200, self.shown(issue)
            case ("PUT",):
                fields = {"title": data.get("title"), "body": data.get("description")}
                if any(value is not None for value in fields.values()):
                    self.edit(key, ME, **{name: value for name, value in fields.items() if value is not None})
                removed, added = (data.get(name, "").split(",") for name in ("remove_labels", "add_labels"))
                issue["labels"] = [*(label for label in issue["labels"] if label not in (*removed, *added)), *filter(None, added)]
                if "state_event" in data:
                    issue["status"] = "Done" if data["state_event"] == "close" else "To Do"
                if "assignee_ids" in data:
                    issue["assignees"] = [name for name in (ME, PERSON) if self.person(name)["id"] in data["assignee_ids"]]
                return 200, self.shown(issue)
            case ("GET", "notes"):
                notes = [self.note(comment) for comment in issue["comments"]]
                notes += [{**self.note({"id": edit["id"], "author": edit["author"], "body": text}), "system": True}
                          for edit in issue["edits"] for field, text in
                          (("title", "changed title from **a** to **b**"), ("body", "changed the description"))
                          if field in edit["fields"]]
                notes.sort(key=lambda note: note["id"], reverse=query.get("sort", "desc") == "desc")
                return 200, page(notes, query)
            case ("POST", "notes"):
                return 201, self.note(self.say(key, data["body"], ME))
            case ("PUT", "notes", number):
                comment = next(comment for comment in issue["comments"] if str(comment["id"]) == number)
                comment["body"] = data["body"]
                return 200, self.note(comment)
        return 404, {"message": "404 Not found"}

    def person(self, name: str) -> dict[str, Any]:
        login = "project_7_bot_ab12" if name.endswith("[bot]") else name
        return {"id": {ME: 1, PERSON: 2}.get(name, 3), "username": login}

    def shown(self, issue: dict[str, Any]) -> dict[str, Any]:
        return {"iid": issue["n"], "title": issue["title"], "description": issue["body"],
                "author": self.person(issue["author"]), "web_url": f"https://gitlab.test/acme/shop/-/issues/{issue['n']}",
                "state": "closed" if issue["status"] == "Done" else "opened", "labels": issue["labels"],
                "assignees": [self.person(name) for name in issue["assignees"]]}

    def note(self, comment: dict[str, Any]) -> dict[str, Any]:
        return {"id": comment["id"], "body": comment["body"], "author": self.person(comment["author"]), "system": False}


class Jira(Server):
    """Jira Data Center: a personal access token and paging by offset."""

    search = "search"
    signature = f"Bearer {TOKEN}"
    account = "name"
    categories = {"To Do": "new", "Doing": "indeterminate", "Done": "done"}

    def key(self, issue: dict[str, Any]) -> str:
        return f"SHOP-{issue['n']}"

    def signed(self, headers: dict[str, str]) -> bool:
        return headers.get("authorization") == self.signature

    def answer(self, method: str, path: str, query: dict[str, str], data: dict[str, Any]) -> tuple[int, Any]:
        path = path.removeprefix("/rest/api/2/")
        match (method, *path.split("/")):
            case ("GET", "myself"):
                return 200, self.person(ME)
            case ("GET", "mypermissions"):
                assert query["projectKey"] == "SHOP"
                return 200, {"permissions": {name: {"havePermission": name not in self.denied} for name in
                                             (*query["permissions"].split(","), *self.denied)}}
            case ("GET", *_) if path == self.search:
                return 200, self.found(query)
            case ("POST", "issue"):
                fields = data["fields"]
                assert fields["project"] == {"key": "SHOP"}
                key = self.add(fields["summary"], fields.get("description", ""), author=ME)
                self.fill(self.issue(key), fields)
                return 201, {"key": key}
            case (_, "issue", key, *rest):
                if key not in map(self.key, self.issues):
                    return 404, {"errorMessages": ["Issue Does Not Exist"]}
                return self.one(method, key, rest, query, data)
        return 404, {"errorMessages": ["no such path"]}

    def one(self, method: str, key: str, rest: list[str], query: dict[str, str], data: dict[str, Any]) -> tuple[int, Any]:
        issue = self.issue(key)
        match (method, *rest):
            case ("GET",):
                history = [{"id": str(edit["id"]), "author": self.person(edit["author"]), "items": [
                    {"field": {"title": "summary", "body": "description"}.get(name, name)} for name in edit["fields"]]}
                    for edit in issue["edits"]]
                return 200, {**self.shown(issue), **({"changelog": {"histories": history}} if query.get("expand") else {})}
            case ("PUT",):
                fields = data["fields"]
                texts = {name: fields[field] for name, field in (("title", "summary"), ("body", "description")) if field in fields}
                if texts:
                    self.edit(key, ME, **texts)
                self.fill(issue, fields)
                issue["labels"] = [*issue["labels"], *(entry["add"] for entry in data["update"]["labels"])]
                return 204, None
            case ("GET", "comment"):
                start, size = int(query["startAt"]), int(query["maxResults"])
                shown = [self.comment(comment, "properties" in query.get("expand", "")) for comment in issue["comments"]]
                return 200, {"comments": shown[start:start + size], "total": len(shown)}
            case ("POST", "comment"):
                comment = self.say(key, data["body"], ME)
                comment["properties"] = data.get("properties", [])
                return 201, self.comment(comment)
            case ("PUT", "comment", number):
                comment = next(comment for comment in issue["comments"] if str(comment["id"]) == number)
                comment.update(data)
                return 200, self.comment(comment)
            case ("PUT", "assignee"):
                issue["assignees"] = [data[self.account]]
                return 204, None
            case ("GET", "transitions"):
                return 200, {"transitions": [{"id": str(number), "name": f"to {name}", "to": self.status(name)}
                                             for number, name in enumerate(self.categories) if name != issue["status"]]}
            case ("POST", "transitions"):
                issue["status"] = list(self.categories)[int(data["transition"]["id"])]
                return 204, None
            case ("GET", "properties", name):
                if name not in issue["properties"]:
                    return 404, {"errorMessages": ["no property"]}
                return 200, {"key": name, "value": issue["properties"][name]}
            case ("PUT", "properties", name):
                issue["properties"][name] = data
                return 200, None
            case ("POST", "remotelink"):
                issue["links"][data["globalId"]] = data["object"]
                return 201, {"id": 1}
        return 404, {"errorMessages": ["no such path"]}

    def fill(self, issue: dict[str, Any], fields: dict[str, Any]) -> None:
        issue["labels"] = fields.get("labels", issue["labels"])
        for name in ("issuetype", "priority", "components"):
            if name in fields:
                issue[name] = fields[name]

    def found(self, query: dict[str, str]) -> dict[str, Any]:
        clauses = query["jql"].partition(" ORDER BY ")[0].split(" AND ")
        found = [self.shown(issue) for issue in reversed(self.issues) if all(self.fits(issue, clause) for clause in clauses)]
        start, size = int(query.get("startAt", 0)), int(query["maxResults"])
        return {"issues": found[start:start + size], "total": len(found)}

    def fits(self, issue: dict[str, Any], clause: str) -> bool:
        if clause.startswith("("):
            return any(self.fits(issue, part) for part in clause[1:-1].split(" OR "))
        field, operator, value = clause.split(" ", 2)
        value = json.loads(value) if value.startswith('"') else value
        if operator == "~":
            return json.loads(value) in issue["title"] + issue["body"]
        category = self.categories[issue["status"]]
        return value.lower() in {"project": ["shop"], "labels": [label.lower() for label in issue["labels"]],
                                 "status": [issue["status"].lower()], "statusCategory": [category],
                                 "creator": ["currentuser()"] if issue["author"] == ME else []}[field]

    def person(self, name: str) -> dict[str, Any]:
        return {"name": name, "displayName": name.title()}

    def status(self, name: str) -> dict[str, Any]:
        return {"name": name, "statusCategory": {"key": self.categories[name]}}

    def shown(self, issue: dict[str, Any]) -> dict[str, Any]:
        return {"key": self.key(issue), "fields": {
            "summary": issue["title"], "description": issue["body"] or None, "labels": issue["labels"],
            "status": self.status(issue["status"]), "issuetype": issue.get("issuetype", {"name": "Task"}),
            "priority": issue.get("priority"), "components": issue.get("components", []),
            "assignee": self.person(issue["assignees"][0]) if issue["assignees"] else None}}

    def comment(self, comment: dict[str, Any], properties: bool = False) -> dict[str, Any]:
        return {"id": str(comment["id"]), "body": comment["body"], "author": self.person(comment["author"]),
                **({"properties": comment["properties"]} if properties else {})}


class JiraCloud(Jira):
    """Jira Cloud: an account with an API token and paging by a page token."""

    search = "search/jql"
    signature = "Basic " + base64.b64encode(f"kit@example.com:{TOKEN}".encode()).decode()
    account = "accountId"
    seen = 0

    def person(self, name: str) -> dict[str, Any]:
        return {"accountId": name, "accountType": "app" if name.endswith("[bot]") else "atlassian", "displayName": name.title()}

    def found(self, query: dict[str, str]) -> dict[str, Any]:
        # Новая задача появляется в поиске не сразу.
        fresh, self.seen = self.issues[self.seen:], len(self.issues)
        hidden = {self.key(issue) for issue in fresh if issue["author"] == ME}
        whole = [issue for issue in super().found({"jql": query["jql"], "maxResults": "1000000"})["issues"]
                 if issue["key"] not in hidden]
        start = int(query.get("nextPageToken", 0))
        rest = whole[start + 50:]
        return {"issues": whole[start:start + 50], "isLast": not rest, **({"nextPageToken": str(start + 50)} if rest else {})}
