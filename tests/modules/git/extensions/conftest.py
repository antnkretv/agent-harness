"""Fixtures of git hosting extensions: the project of the module with an extension of the kit and a server of its product."""

import json
from pathlib import Path
from typing import Any

import pytest

from tests.conftest import Result
from tests.modules.git.conftest import CALLER, OWN, GitProject
from tests.modules.git.extensions.products import COMMENT, MAIN, GitHub, GitLab, Product


class Hosted(GitProject):
    """Project whose hosting is a server of the test."""

    server: Any
    tokens: dict[str, str]
    url: str

    def call(self, action: str, cwd: Path | None = None, **given: Any) -> Result:
        return self.machine.ah("call", f"git.{action}", cwd=cwd or self.root, input=json.dumps(given),
                               env={"AH_EXTENSION": CALLER, **self.tokens})

    def answer(self, action: str, **given: Any) -> dict[str, Any]:
        """Whole result of an action."""
        result = self.call(action, **given)
        assert result.out, result.err
        found: dict[str, Any] = json.loads(result.out)
        return found

    def status(self, action: str, **given: Any) -> str:
        return {0: "success", 1: "failure", 3: "error"}[self.call(action, **given).code]

    def written(self, action: str, **given: Any) -> list[tuple[str, str]]:
        """Writes to the hosting an action makes, which has to succeed."""
        before = len(self.server.writes)
        self.done(action, **given)
        return list(self.server.writes[before:])

    def repeated(self, action: str, **given: Any) -> dict[str, Any]:
        """Output of an action after an attempt whose write came through but whose answer was lost."""
        self.server.lose = True
        assert self.status(action, **given) == "error"
        return self.done(action, **given)

    def finds(self, check: str) -> list[str]:
        """Lines of a doctor check of the extension."""
        result = self.machine.ah("doctor", cwd=self.root, env=self.tokens)
        return [line for line in result.lines() if f"git.{self.server.settings['use']}/{check}" in line]


def hosted(task: GitProject, product: Any, server: Product, monkeypatch: pytest.MonkeyPatch) -> Hosted:
    found = Hosted(task.root, task.machine)
    kinds: Any = server
    found.server, found.tokens = server, {kinds.env: MAIN, "AH_GIT_COMMENT_TOKEN": COMMENT}
    for name in ("GH_TOKEN", "GITLAB_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    found.url, _ = product(server)
    found.manifest(CALLER, requires=[*OWN, *(f"git.{name}" for name in ACTIONS)])
    found.config({"git": {"path": None, "url": found.url, **kinds.settings}})
    return found


ACTIONS = ["get-change", "open-change", "mark-ready", "close-change", "merge", "set-base", "comment", "label", "submit-review",
           "get-review", "reply-thread", "resolve-thread", "create-branch", "create-tag", "write-file", "file-url", "init"]


@pytest.fixture(params=[GitHub, GitLab], ids=["github", "gitlab"])
def hosting(request, task, product, monkeypatch) -> Hosted:
    """The project on each hosting in turn."""
    return hosted(task, product, request.param(), monkeypatch)


@pytest.fixture
def github(task, product, monkeypatch) -> Hosted:
    return hosted(task, product, GitHub(), monkeypatch)


@pytest.fixture
def gitlab(task, product, monkeypatch) -> Hosted:
    return hosted(task, product, GitLab(), monkeypatch)
