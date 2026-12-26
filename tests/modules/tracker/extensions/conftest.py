"""Projects whose tracker is a built-in extension with a server in place of the product."""

import json
from dataclasses import dataclass, field
from typing import Any

import pytest

from tests.conftest import Project, Result
from tests.modules.tracker.extensions.products import TOKEN, GitHub, GitLab, Jira, JiraCloud, Server

ACTIONS = ["get-issue", "find", "create", "update", "find-or-create", "comment", "set-status", "assign", "link-change",
           "get-data", "set-data", "init"]


@dataclass
class Tracker:
    project: Project
    server: Server
    config: dict[str, Any]
    env: dict[str, str]
    url: str
    requests: list[tuple[Any, ...]] = field(default_factory=list)

    def setup(self, **settings: Any) -> None:
        self.project.config({"tracker": {**self.config, **settings}})

    def ah(self, action: str, **data: Any) -> Result:
        return self.project.ah("call", f"tracker.{action}", input=json.dumps(data),
                               env={**self.env, "AH_EXTENSION": "agents.fake"})

    def call(self, action: str, **data: Any) -> Any:
        """Returns the data of an action that has to succeed."""
        result = self.ah(action, **data)
        assert result.code == 0, result.err
        return json.loads(result.out)["data"]

    def interrupted(self, action: str, **data: Any) -> Any:
        """Repeats an action whose write came through without an answer."""
        self.server.lost = True
        assert self.ah(action, **data).code == 3
        return self.call(action, **data)

    def findings(self, check: str) -> list[str]:
        return [line for line in self.project.ah("doctor", env=self.env).lines() if f"/{check}" in line]


@pytest.fixture
def connect(project, product):
    """Connects the project to a server of a product."""

    def start(server: Server, extension: str, env: str, **settings: Any) -> Tracker:
        url, requests = product(server)
        project.manifest("agents.fake", optional=[f"tracker.{action}" for action in ACTIONS])
        tracker = Tracker(project, server, {"use": extension, "url": url, **settings}, {env: TOKEN}, url, requests)
        tracker.setup()
        return tracker

    return start


@pytest.fixture
def github(connect):
    return connect(GitHub(), "github-issues", "GH_TOKEN", repo="acme/shop")


@pytest.fixture
def gitlab(connect):
    return connect(GitLab(), "gitlab-issues", "GITLAB_TOKEN", project="acme/shop")


@pytest.fixture
def jira(connect):
    return connect(Jira(), "jira", "JIRA_TOKEN", project="SHOP")


@pytest.fixture
def jira_cloud(connect):
    return connect(JiraCloud(), "jira", "JIRA_TOKEN", project="SHOP", email="kit@example.com")


@pytest.fixture(params=["github", "gitlab", "jira", "jira_cloud"])
def tracker(request):
    """Every built-in extension of the module in turn."""
    return request.getfixturevalue(request.param)
