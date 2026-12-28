"""Both extensions of the cicd module over one contract: servers of the products and jobs their events start."""

import io
import json
import os
import re
import zipfile
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from tests.conftest import Project, Result, write_extension
from tests.engine.conftest import EngineProject, echo

HEAD = "a" * 40
CALLER = {"id": "stack.caller", "implements": "stack", "run": "ext.py", "actions": ["prepare"], "optional": [
    f"cicd.{name}" for name in ("init", "sync", "context", "annotate", "get-checks", "run-job", "get-job", "dispatch", "logs", "get-secrets")]}
NEW = "2026-12-20T10:00:00Z"


def archive(files: Mapping[str, str]) -> bytes:
    """Zip with files."""
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as out:
        for name, text in files.items():
            out.writestr(name, text)
    return data.getvalue()


class Server:
    """What the API of a product keeps, a request without the token is refused."""

    token = "t0ken"
    header: str
    prefix: str

    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], Any] = {}
        self.requests: list[tuple[Any, ...]] = []

    def __call__(self, method: str, path: str, headers: Mapping[str, str], body: bytes) -> tuple[int, Mapping[str, str], bytes]:
        parts = urlsplit(path)
        name = unquote(parts.path.removeprefix(self.prefix)).strip("/")
        if self.token not in {key.lower(): value for key, value in headers.items()}.get(self.header, ""):
            return 401, {}, b'{"message": "no token"}'
        found = self.routes.get((method, name), (404, {"message": "Not Found"}))
        query = {key: values[0] for key, values in parse_qs(parts.query).items()}
        if callable(found):
            found = found(query, json.loads(body) if body else None)
        status, data, more = (*found, {})[:3] if isinstance(found, tuple) else (200, found, {})
        if isinstance(data, list) and int(query.get("page", 1)) > 1:
            data = []
        return status, more, data if isinstance(data, bytes) else json.dumps(data).encode()

    def sent(self, *methods: str) -> list[tuple[str, str]]:
        """Changing requests the server got."""
        return [(method, unquote(path)) for method, path, _, _ in self.requests if method in (methods or ("POST", "PUT", "DELETE"))]

    def bodies(self, end: str) -> list[Any]:
        """Bodies sent to addresses with this end."""
        return [json.loads(body) for method, path, _, body in self.requests if method == "POST" and unquote(path).endswith(end)]


class Github(Server):
    """GitHub with the repository team/app."""

    name, use, env = "github", "github-actions", "GH_TOKEN"
    header, prefix = "authorization", "/api/v3/repos/team/app"
    check_file, run_file = ".github/workflows/ah-check.yml", ".github/workflows/ah-run.yml"
    own_ci = (".github/workflows/build.yml", "on: pull_request\njobs:\n  build:\n    steps:\n      - run: make\n")
    git = {"repo": "team/app"}
    script = "on: push\njobs:\n  one:\n    steps:\n      - run: |\n          {}\n"

    def __init__(self) -> None:
        super().__init__()
        self.artifacts: list[dict[str, Any]] = []
        self.started = 0
        self.routes |= {
            ("GET", ""): {"default_branch": "main"},
            ("GET", "actions/artifacts"): self._artifacts,
            ("GET", "actions/secrets"): {"secrets": [{"name": "GH_TOKEN"}]},
            ("GET", "actions/organization-secrets"): {"secrets": [{"name": "SHARED"}]},
            ("GET", "pulls/12"): self.pull(),
            ("GET", "pulls"): [self.pull()],
            ("GET", f"commits/{HEAD}/status"): {"statuses": []},
        }
        for workflow in ("deploy.yml", "ah-run.yml"):
            self.routes["POST", f"actions/workflows/{workflow}/dispatches"] = self._start
        self.checks()

    def pull(self) -> dict[str, Any]:
        return {"number": 12, "body": "Closes #7", "labels": [{"name": "ah"}],
                "base": {"ref": "main"}, "head": {"ref": "feature/7-x", "sha": HEAD}}

    # jobs - (имя, итог); ah - задания ah-run.yml на той же голове; прежние попытки идут первыми.
    def checks(self, *jobs: tuple[str, str | None], ah: tuple[tuple[str, str | None], ...] = ()) -> None:
        """Sets jobs on the head of the PR."""
        runs = [{"id": number, "check_suite_id": number, "workflow_id": number, "event": "pull_request", "name": path, "path": path,
                 "status": "completed" if all(state for _, state in group) else "in_progress", "conclusion": "success", "html_url": "u"}
                for number, (path, group) in enumerate(((".github/workflows/build.yml", jobs), (self.run_file, ah)), 1) if group]
        found = [{"id": 10 * suite + number, "name": name, "status": "completed" if state else "queued", "conclusion": state,
                  "html_url": f"https://ci/{name}", "check_suite": {"id": suite}, "app": {"slug": "github-actions"}}
                 for suite, group in ((1, jobs), (2, ah)) for number, (name, state) in enumerate(group)]
        self.routes["GET", "actions/runs"] = {"workflow_runs": runs}
        self.routes["GET", f"commits/{HEAD}/check-runs"] = {"check_runs": found}
        for run in runs:
            self.routes["GET", f"actions/runs/{run['id']}/jobs"] = {"jobs": [
                {key: item[key] for key in ("id", "name", "status", "conclusion", "html_url")} for item in found if item["check_suite"]["id"] == run["id"]]}

    def job(self, state: str | None) -> None:
        """Sets the state of the last started job."""
        self.routes["GET", f"actions/runs/{self.started}"] = {
            "status": "completed" if state else "in_progress", "conclusion": state, "html_url": "https://ci/run"}

    def _start(self, query: Any, body: Any) -> Any:
        self.started += 1
        self.job(None)
        return 200, {"workflow_run_id": self.started, "html_url": f"https://ci/{self.started}"}

    def _artifacts(self, query: Any, body: Any) -> Any:
        return {"artifacts": [item for item in self.artifacts if item["name"] == query.get("name", item["name"])]}

    def keep(self, row: str, number: int, text: str, *, issue: bool = False) -> None:
        """Keeps the state directory of a job of a PR or an issue."""
        one = len(self.artifacts) + 1
        self.artifacts.append({"id": one, "name": f"ah-{row}-{number}", "expired": False, "workflow_run": {"id": one}})
        self.routes["GET", f"actions/artifacts/{one}/zip"] = 200, archive({"run": text})
        self.routes["GET", f"actions/runs/{one}"] = {"path": self.run_file, "event": "issue_comment"}

    # --- события ---

    def _env(self, event: str, payload: Mapping[str, Any], row: str, file: str | None = None) -> dict[str, str]:
        return {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": event, "GITHUB_JOB": row, "GITHUB_REPOSITORY": "team/app",
                "GITHUB_REF": "refs/heads/main", "GITHUB_WORKFLOW_REF": f"team/app/{file or self.run_file}@refs/heads/main",
                "PAYLOAD": json.dumps({"repository": {"default_branch": "main"}, "sender": {"login": "ann", "type": "User"}, **payload})}

    def check_job(self) -> dict[str, str]:
        return self._env("pull_request", {"pull_request": self.pull()}, "ah-check", self.check_file)

    def foreign_job(self) -> dict[str, str]:
        """Job of the project that may run code of a PR with secrets."""
        return self._env("pull_request_target", {"action": "labeled", "label": {"name": "go"}, "pull_request": self.pull()}, "row", self.own_ci[0])

    def labeled(self, label: str) -> dict[str, str]:
        return self._env("pull_request_target", {"action": "labeled", "label": {"name": label}, "pull_request": self.pull()}, "row")

    def comment(self, text: str, *, issue: bool = False, member: bool = True, bot: bool = False, author: str = "ann") -> dict[str, str]:
        place = {"number": 7, "labels": []} if issue else {"number": 12, "body": "Closes #7", "labels": [{"name": "ah"}], "pull_request": {}}
        user = {"login": author, "type": "Bot" if bot else "User"}
        return self._env("issue_comment", {"action": "created", "issue": place, "sender": user, "comment": {
            "id": 55, "body": text, "user": user, "author_association": "MEMBER" if member else "NONE"}}, "row")

    def scheduled(self) -> dict[str, str]:
        return self._env("schedule", {"schedule": "0 1 * * *"}, "row")

    def released(self) -> dict[str, str]:
        return self._env("release", {"action": "published"}, "row") | {
            "GITHUB_REF": "refs/tags/v1", "GITHUB_WORKFLOW_REF": f"team/app/{self.run_file}@refs/tags/v1"}

    def by_hand(self, row: str, **inputs: str) -> dict[str, str]:
        return self._env("workflow_dispatch", {"inputs": {"ah-row": row, "ah-dispatch": "", **inputs}}, row)

    def dispatched(self) -> list[tuple[str, dict[str, str]]]:
        """Rows of the jobs the dispatch action started, with their environment."""
        found = []
        for body in self.bodies("/ah-run.yml/dispatches"):
            row = json.loads(body["inputs"]["ah-dispatch"])["row"]
            found.append((row, self._env("workflow_dispatch", {"inputs": body["inputs"]}, row)))
        return found


class Gitlab(Server):
    """GitLab with the project team/app."""

    name, use, env = "gitlab", "gitlab-ci", "GITLAB_TOKEN"
    header, prefix = "private-token", "/api/v4/projects/team%2Fapp"
    check_file, run_file = ".gitlab-ci.yml", ".gitlab/ci/ah-run.yml"
    own_ci = (".gitlab-ci.yml", "build:\n  script:\n    - make\n")
    git = {"project": "team/app"}
    script = "one:\n  script:\n    - |\n      {}\n"

    def __init__(self) -> None:
        super().__init__()
        self.pipelines: list[dict[str, Any]] = []
        self.jobs: list[dict[str, Any]] = []
        self.kept: dict[str, list[dict[str, Any]]] = {name: [] for name in ("hooks", "triggers", "pipeline_schedules", "protected_branches")}
        self.next = 100
        self.routes |= {
            ("GET", ""): {"id": 3, "default_branch": "main"},
            ("GET", "variables"): [{"key": "GITLAB_TOKEN"}],
            ("GET", "merge_requests/12"): self.pull(),
            ("GET", "merge_requests"): [self.pull()],
            ("GET", "members/all/1"): {"access_level": 30},
            ("GET", "members/all/2"): (404, {"message": "Not found"}),
            ("GET", f"repository/commits/{HEAD}/merge_requests"): [self.pull()],
            ("GET", "pipelines"): lambda query, body: [
                item for item in self.pipelines if item["source"] == query.get("source", item["source"])],
            ("GET", "jobs"): lambda query, body: self.jobs,
            ("POST", "pipeline"): self._start,
        }
        for kind, items in self.kept.items():
            self.routes["GET", kind] = items
            self.routes["POST", kind] = lambda query, body, kind=kind: self._keep(kind, body)
        self.checks()

    def __call__(self, method: str, path: str, headers: Mapping[str, str], body: bytes) -> tuple[int, Mapping[str, str], bytes]:
        if path.startswith("/api/v4/user"):
            return 200, {}, b'{"id": 9, "username": "robot"}'
        return super().__call__(method, path, headers, body)

    def pull(self, **more: Any) -> dict[str, Any]:
        return {"iid": 12, "description": "Closes #7", "state": "opened", "sha": HEAD, "created_at": NEW, "source_branch": "feature/7-x",
                "target_branch": "main", "labels": ["ah"], **more}

    def checks(self, *jobs: tuple[str, str | None], ah: tuple[tuple[str, str | None], ...] = ()) -> None:
        """Sets jobs on the head of the PR."""
        states = {"success": "success", "failure": "failed", None: "running", "skipped": "skipped"}
        done = all(state for _, state in jobs)
        pipeline = {"id": 1, "source": "merge_request_event", "status": "success" if done else "running", "web_url": "u", "sha": HEAD}
        # Повтор GitLab заменяет задание сам.
        self.routes["GET", "pipelines/1/jobs"] = [
            {"id": number, "name": name, "status": states[state], "allow_failure": False, "web_url": f"https://ci/{name}"}
            for number, (name, state) in enumerate(dict(jobs).items(), 1)]
        self.routes["GET", "merge_requests/12"] = self.pull(head_pipeline=pipeline if jobs else None)
        self.pipelines = [pipeline] if jobs else []
        if ah:
            self.pipelines.insert(0, {"id": 2, "source": "trigger", "status": "failed", "web_url": "u", "sha": HEAD})

    def job(self, state: str | None) -> None:
        """Sets the state of the last started job."""
        self.routes["GET", f"jobs/{self.next}"] = {
            "id": self.next, "status": {"success": "success", "failure": "failed", None: "running"}[state], "web_url": "https://ci/run"}

    def _start(self, query: Any, body: Any) -> Any:
        self.next += 1
        self.routes["GET", f"pipelines/{self.next}/jobs"] = [{"id": self.next, "name": "deploy.yml", "status": "created", "web_url": f"https://ci/{self.next}"}]
        self.job(None)
        return 201, {"id": self.next, "web_url": f"https://ci/{self.next}"}

    def _keep(self, kind: str, body: Any) -> Any:
        self.next += 1
        item = {"id": self.next, "owner": {"username": "robot"}, **body, **({"token": "f" * 30} if kind == "triggers" else {})}
        self.kept[kind].append(item)
        self.routes["DELETE", f"{kind}/{self.next}"] = lambda query, body: (204, self.kept[kind].remove(item))
        if kind == "pipeline_schedules":
            item["variables"] = []
            self.routes["GET", f"{kind}/{self.next}"] = item
            self.routes["POST", f"{kind}/{self.next}/variables"] = lambda query, body: (201, item["variables"].append(body))
        return 201, item

    def keep(self, row: str, number: int, text: str, *, issue: bool = False) -> None:
        """Keeps the state directory of a job of a PR or an issue."""
        self.next += 1
        self.jobs.append({"id": self.next, "name": f"ah-{row}", "created_at": NEW, "pipeline": {"id": self.next}, "artifacts_file": {"filename": "a.zip"}})
        given = json.dumps({"issue" if issue else "change": str(number)})
        self.routes["GET", f"pipelines/{self.next}/variables"] = [{"key": "AH_ROW", "value": row}, {"key": "AH_INPUTS", "value": given}]
        self.routes["GET", f"jobs/{self.next}/artifacts"] = 200, archive({".ah/state/run": text})

    # --- события ---

    def _env(self, source: str, row: str, **more: str) -> dict[str, str]:
        return {"GITLAB_CI": "true", "CI_PIPELINE_SOURCE": source, "CI_PIPELINE_ID": "50", "CI_JOB_NAME": f"ah-{row}", "CI_COMMIT_SHA": HEAD,
                "CI_COMMIT_REF_PROTECTED": "true", "CI_COMMIT_BRANCH": "main", "CI_DEFAULT_BRANCH": "main", "CI_PROJECT_PATH": "team/app", **more}

    def check_job(self) -> dict[str, str]:
        return self._env("merge_request_event", "check", CI_COMMIT_REF_PROTECTED="false", CI_MERGE_REQUEST_IID="12", CI_MERGE_REQUEST_LABELS="ah,bug",
                         CI_MERGE_REQUEST_TARGET_BRANCH_NAME="main")

    def foreign_job(self) -> dict[str, str]:
        """Job of the project that may run code of a PR with secrets."""
        return {**self.labeled("go"), "CI_COMMIT_REF_PROTECTED": "false"}

    def _hook(self, payload: Mapping[str, Any]) -> dict[str, str]:
        return self._env("trigger", "row", PAYLOAD=json.dumps(payload))

    def _change(self) -> dict[str, Any]:
        return {"iid": 12, "description": "Closes #7", "target_branch": "main", "last_commit": {"id": HEAD}, "labels": [{"title": "ah"}]}

    def labeled(self, label: str) -> dict[str, str]:
        return self._hook({
            "object_kind": "merge_request", "user": {"id": 1, "username": "ann"}, "labels": [{"title": "ah"}, {"title": label}],
            "object_attributes": {**self._change(), "action": "update", "updated_at": NEW},
            "changes": {"labels": {"previous": [{"title": "ah"}], "current": [{"title": "ah"}, {"title": label}]}}})

    def comment(self, text: str, *, issue: bool = False, member: bool = True, bot: bool = False, author: str = "ann") -> dict[str, str]:
        place = {"issue": {"iid": 7}} if issue else {"merge_request": self._change()}
        user = {"id": 1 if member else 2, "username": "project_3_bot_0a1b" if bot else author}
        return self._hook({"object_kind": "note", "user": user, **place, "object_attributes": {
            "id": 55, "note": text, "action": "create", "created_at": NEW, "noteable_type": "Issue" if issue else "MergeRequest"}})

    def scheduled(self) -> dict[str, str]:
        return self._env("schedule", "row", AH_ROW="row")

    def released(self) -> dict[str, str]:
        return self._env("push", "row", CI_COMMIT_TAG="v1", CI_COMMIT_BRANCH="")

    def by_hand(self, row: str, **inputs: str) -> dict[str, str]:
        return self._env("web", row, AH_ROW=row, **{f"AH_INPUT_{name.upper()}": value for name, value in inputs.items()})

    def dispatched(self) -> list[tuple[str, dict[str, str]]]:
        """Rows of the jobs the dispatch action started, with their environment."""
        given = [{item["key"]: item["value"] for item in body["variables"]} for body in self.bodies("/pipeline")]
        return [(item["AH_ROW"], self._env("api", item["AH_ROW"], **item)) for item in given]


class Ci(EngineProject):
    """Project whose CI system is a product with a server in its place."""

    server: Any

    def configure(self, triggers: Mapping[str, Any] | None = None, **sections: Any) -> None:
        """Enables the extension with triggers and commits the config."""
        given = {"triggers": triggers} if triggers else {}
        self.config({"git": {"path": None, "use": self.server.name, "url": self.url, **self.server.git}, "cicd": {"use": self.server.use, **given},
                     "stack": [{"path": str(self.fake("stack.caller")), "dir": "."}], **sections})
        self.commit("config")

    url: str = ""

    def env(self, job: Mapping[str, str] | None = None, token: bool = True) -> dict[str, str]:
        """Environment of a job, its payload becomes a file."""
        given = dict(job or {})
        if "PAYLOAD" in given:
            place = str(self.write(".fake/payload.json", given.pop("PAYLOAD")))
            given["GITHUB_EVENT_PATH" if self.server.name == "github" else "TRIGGER_PAYLOAD"] = place
        return {**given, "AH_EXTENSION": "stack.caller", **({self.server.env: self.server.token} if token else {})}

    def ask(self, action: str, given: Any = None, job: Mapping[str, str] | None = None, token: bool = True) -> Any:
        """Output of an action that has to succeed."""
        result = self.tried(action, given, job, token)
        assert result.code == 0, result.err or result.out
        return json.loads(result.out)["data"]

    def tried(self, action: str, given: Any = None, job: Mapping[str, str] | None = None, token: bool = True) -> Result:
        """Call of an action."""
        return self.ah("call", f"cicd.{action}", input=json.dumps(given or {}), env=self.env(job, token))

    def doctor(self, check: str, token: bool = True) -> list[str]:
        """Findings of a doctor check of the extension."""
        lines = self.ah("doctor", env=self.env(token=token)).lines()
        return [line for line in lines if line.startswith(f"cicd.{self.server.use}/{check}:")]


def made(project: Project, product: Callable[..., Any], monkeypatch: pytest.MonkeyPatch, server: Any) -> Ci:
    """Project on a product."""
    for name in [name for name in os.environ if re.match(r"GITHUB_|GITLAB_|CI(_|$)|GH_", name)]:
        monkeypatch.delenv(name)
    found = Ci(project.root, project.machine)
    found.server = server
    found.url, server.requests = product(server)
    server.routes["GET", "repository/branches/main"] = lambda query, body: {"commit": {"id": found.git("rev-parse", "main").strip()}}
    write_extension(found.fake("stack.caller"), CALLER)
    found.workflow("t-talk", {"main": echo("main")}, inputs={
        "change": {"type": "integer", "default": 0}, "issue": {"type": "string", "default": ""},
        "alert": {"type": "string", "default": "", "description": "Key of the alert"}})
    found.configure()
    return found


@pytest.fixture(params=[Github, Gitlab], ids=["github", "gitlab"])
def ci(request, project, product, monkeypatch) -> Ci:
    """Project on each product in turn."""
    return made(project, product, monkeypatch, request.param())


@pytest.fixture
def github(project, product, monkeypatch) -> Ci:
    return made(project, product, monkeypatch, Github())


@pytest.fixture
def gitlab(project, product, monkeypatch) -> Ci:
    return made(project, product, monkeypatch, Gitlab())
