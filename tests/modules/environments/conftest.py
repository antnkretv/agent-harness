"""Fixtures of the environments module: a stand of a fake access extension, a fake CI and an origin next to the project."""

import json
from typing import Any

import pytest

from tests.conftest import SRC, Project, Result, write_extension

CALLER = "agents.fake"
OWN = [f"environments.{name}" for name, action
       in json.loads((SRC / "modules/environments/module.json").read_text(encoding="utf-8"))["actions"].items() if action["by"] == "module"]
FAKES: list[dict[str, Any]] = [
    {"id": "environments.fake", "implements": "environments", "run": "ext.py", "actions": ["exec"],
     "capabilities": {"server": "ssh-${name}"}},
    {"id": "environments.other", "implements": "environments", "run": "ext.py", "actions": ["exec"], "capabilities": {}},
    {"id": "cicd.fake", "implements": "cicd", "run": "ext.py", "actions": ["run-job", "get-job"]},
    *({"id": f"observability.{signal}", "implements": "observability", "run": "ext.py", "actions": ["query"],
       "capabilities": {"signal": signal}} for signal in ("metrics", "logs")),
]


class StandProject(Project):
    """Project whose environment demo takes branches."""

    def stand(self, **settings: Any) -> None:
        """Writes the config with the settings of the environment."""
        demo = {"path": str(self.fake("environments.fake")), "modes": ["change", "release"], **settings}
        self.config({"environments": {"demo": demo}, "cicd": {"path": str(self.fake("cicd.fake"))}})

    def call(self, action: str, **given: Any) -> Result:
        return self.ah("call", f"environments.{action}", input=json.dumps(given), env={"AH_EXTENSION": CALLER})

    def done(self, action: str, **given: Any) -> Any:
        """Output of an action that has to succeed."""
        result = self.call(action, **given)
        assert result.code == 0, result.err or result.out
        return json.loads(result.out)["data"]


@pytest.fixture
def stand(project: Project) -> StandProject:
    found = StandProject(project.root, project.machine)
    found.manifest(CALLER, requires=OWN)
    for fake in FAKES:
        write_extension(found.fake(fake["id"]), fake)
    found.write(".fake/.keep", "")
    found.stand()
    return found
