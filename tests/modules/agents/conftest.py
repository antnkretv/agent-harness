"""Fixtures of the agents module: a project whose fake agent takes files, hook entries and subagents."""

from pathlib import Path
from typing import Any

import pytest

from tests.conftest import AGENTS_FAKE, HOOK_EVENTS, Project, merge, write_extension
from tests.engine.conftest import EngineProject, agent
from tests.engine.test_hooks import bound, hook

HOOKS = {"entry": {"command": "${Command}"}, "head": {"version": 1}}
LATER, BEFORE = "2999-01-01T00:00:00Z", "2000-01-01T00:00:00Z"


class AgentsProject(EngineProject):
    """Project whose runs are led by the session s1 of agents.fake."""

    @property
    def user_file(self) -> Path:
        """File with hooks of the user."""
        return self.machine.home / ".fake" / "hooks.json"

    def with_agent(self, name: str, **changes: Any) -> None:
        """Enables one more fake agent."""
        manifest = merge(merge({**AGENTS_FAKE, "id": f"agents.{name}"}, {"capabilities": {"hooks": HOOKS}}), changes)
        write_extension(self.fake(f"agents.{name}"), manifest)
        self.config({"agents": [{"path": str(self.fake(f"agents.{one}"))} for one in ("fake", name)]})

    def step(self, *gates: Any, **given: Any) -> str:
        """Starts a run of one agent step on the branch task and binds the session s1 to it."""
        self.config({"engine": {"limits": {"sameFinding": 9}}})   # отчет сдают снова без правок
        self.workflow("t-step", {"main": [agent("t-step.main/work", *gates, **given)]})
        self.git("switch", "-qC", "task")
        attempt: str = bound(self, "t-step")
        return attempt

    def tell(self, event: str, **fields: Any) -> Any:
        """Sends a hook event of the session and returns the decision."""
        return hook(self, {"event": event, **fields})

    def rejected(self, **fields: Any) -> str:
        """Hands in the report of the step and returns why it is rejected, nothing for an accepted one."""
        result = self.report(self.attempt(), **fields)
        assert result.code in (0, 1), result.err
        return str(self.data("engine/agent.report.rejected")[-1]["message"]) if result.code else ""

    def transcript(self, *calls: dict[str, Any], subagents: tuple[dict[str, Any], ...] = ()) -> None:
        """Sets what the agent tells about its session."""
        self.reply("agents.fake", "transcript", {"status": "success", "data": {"calls": list(calls), "subagents": list(subagents)}})


@pytest.fixture
def agents(project: Project) -> AgentsProject:
    """Project with agents.fake that has a directory of subagents and entries for the hooks of the user."""
    found = AgentsProject(project.root, project.machine)
    found.manifest("agents.fake", capabilities={
        "dirs": {"subagents": ".fake-agent/agents/"},
        "hooks": {**HOOKS, "events": {event: [event] for event in (*HOOK_EVENTS, "file.read")}}})
    found.transcript()
    return found
