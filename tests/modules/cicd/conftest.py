"""Fixtures of the cicd module: a project whose CI system and stack are fakes, on the branch of a PR."""

from collections.abc import Mapping
from typing import Any

import pytest

from tests.conftest import AGENTS_FAKE, Project, Result, write_extension
from tests.engine.conftest import EngineProject, echo

CICD_FAKE = {"id": "cicd.fake", "implements": "cicd", "run": "ext.py",
             "actions": ["init", "sync", "context", "annotate", "get-checks", "run-job", "get-job", "dispatch", "logs", "get-secrets"]}
STACK_FAKE = {"id": "stack.fake", "implements": "stack", "run": "ext.py", "actions": ["prepare"]}
JOB = {"job": "nightly", "trusted": True, "labels": ["ah"], "base": "main"}


class CiProject(EngineProject):
    """Project with the extension cicd.fake."""

    def configure(self, triggers: Mapping[str, Any] | None = None, agent: str | None = None, **sections: Any) -> None:
        """Enables cicd.fake with triggers and commits the config."""
        given = {name: value for name, value in (("triggers", triggers), ("agent", agent)) if value}
        self.config({"cicd": {"path": str(self.fake("cicd.fake")), **given}, **sections})
        self.commit("config")

    def job(self, **fields: Any) -> None:
        """Sets the context of the CI job."""
        self.reply("cicd.fake", "context", {"status": "success", "data": {**JOB, **fields}})

    def ci(self, *args: str) -> Result:
        return self.ah("cicd", *args)

    def asked(self, extension: str, action: str) -> list[dict[str, Any]]:
        """Inputs an action of a fake extension got."""
        return [request["input"] for request in self.requests(extension, action)]

    def runs(self) -> list[dict[str, Any]]:
        """Data of the start of every run."""
        return self.data("engine/run.started")


@pytest.fixture
def ci(project: Project) -> CiProject:
    """Project with a trusted CI job of a PR with the label ah."""
    found = CiProject(project.root, project.machine)
    for manifest in (CICD_FAKE, STACK_FAKE, {**STACK_FAKE, "id": "stack.second"}, {**AGENTS_FAKE, "id": "agents.second"}):
        write_extension(found.fake(manifest["id"]), manifest)
    found.job()
    found.reply("cicd.fake", "dispatch", {"status": "success", "data": {"jobs": []}})
    for stack in ("stack.fake", "stack.second"):
        found.reply(stack, "prepare", {"status": "success", "data": {"steps": []}})
    found.configure()
    return found


@pytest.fixture
def talk(ci: CiProject) -> CiProject:
    """The same project with the workflow t-talk, which takes inputs of a PR and of a comment."""
    ci.workflow("t-talk", {"main": echo("main"), "extra": {
        "inputs": {"depth": {"type": "integer", "default": 1}}, "reads": {"change": "optional"}, "steps": echo("extra")}},
        places=[{"id": "main", "optional": True}, {"id": "extra"}],
        inputs={"change": {"type": "integer", "default": 0}, "comment": {"type": "string", "default": ""}},
        data={"change": {"type": "int", "input": "change"}})
    return ci
