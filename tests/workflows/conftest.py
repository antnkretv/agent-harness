"""Fixtures for runs of the built-in workflows: stubs of module actions and gates and the reports of an agent."""

import re
import subprocess
import sys
import textwrap
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

from core.lib import yaml
from tests.conftest import GIT_FAKE, VERSION, Result, write_extension
from tests.engine.conftest import EngineProject

# Answers with the default changed by <root>/.fake/<owner>.<name>.json, the file Project.reply writes.
STUB = textwrap.dedent("""\
    import json
    from pathlib import Path

    def {function}(input):
        reply = Path(".fake/{owner}.{name}.json")
        answer = {{**{default!r}, **(json.loads(reply.read_text(encoding="utf-8")) if reply.exists() else {{}})}}
        if answer["status"] != "success":
            answer.pop("data", None)
        return answer
""")


@dataclass
class WorkflowProject(EngineProject):
    """Project whose runs of a built-in workflow go on stubs of the modules and on its own gates."""

    REPORTS: ClassVar[dict[str, dict[str, Any]]] = {}
    """Report the acceptance takes by the id of an agent step."""

    said: Result = field(default_factory=lambda: Result(0, "", ""))
    log: list[dict[str, Any]] = field(default_factory=list)

    # Журнал читает отдельный процесс, поэтому между командами его читают один раз.
    def events(self, *types: str) -> list[dict[str, Any]]:
        """Journal events of the task as of the last command, filtered by type."""
        self.log = self.log or super().events()
        return [e for e in self.log if not types or e["type"] in types]

    def tell(self, *args: str, code: int = 0) -> None:
        """Runs an ah workflow command and keeps its answer."""
        self.said, self.log = self.ah("workflow", *args), []
        assert self.said.code == code, self.said.err or self.said.out

    # Без человека запуск начинает код модуля. Заглушки лежат в выпуске на машине, поэтому код идет из него отдельным процессом.
    def unattended(self, workflow: str, inputs: Mapping[str, Any], stage: str | None = None) -> None:
        """Runs a workflow or one place of it the way a CI job does and keeps what it prints."""
        code = f"from engine.api import workflows; workflows.start({workflow!r}, {inputs!r}, source='ci:job', attended=False, stage={stage!r})"
        done = subprocess.run([sys.executable, "-c", code], cwd=self.root, check=True, text=True, stderr=subprocess.PIPE,
                              env={**self.machine.env(), "PYTHONPATH": str(self.machine.cache / "kit" / VERSION)})
        self.said, self.log = Result(done.returncode, "", done.stderr), []

    # Форма у каждого шага своя, и чужой отчет движок не примет: порядок шагов проверяет сама сдача.
    def work(self, *steps: str, code: int = 0, **fields: Any) -> None:
        """Hands in the reports of agent steps in this order; code is the exit of the last one, fields replace its fields."""
        for number, step in enumerate(steps, 1):
            task = re.search(r"ah workflow report (\S+) --file", self.said.out)
            assert task, f"no task for {step}: {self.said.out}"
            report = self.REPORTS[step]
            last = number == len(steps)
            if last:
                own = {name: value for name, value in fields.items() if name in report["data"]}
                report = {**report, **{name: value for name, value in fields.items() if name not in own}, "data": {**report["data"], **own}}
            self.said, self.log = self.report(task[1], **report), []
            assert self.said.code == (code if last else 0), f"{step}: {self.said.err or self.said.out}"

    def refused(self, step: str, gate: str, word: str, **fields: Any) -> None:
        """Hands in a report that a gate rejects with this word in its finding."""
        self.work(step, code=1, **fields)
        rejected = self.events("engine/agent.report.rejected")[-1]["data"]
        assert rejected["gate"] == gate, rejected["message"]
        assert word in rejected["message"]

    def went(self, *names: str) -> list[str]:
        """Steps by id and actions by name in the order they began, only these names."""
        return [name for name, _ in self._began() if name in names]

    def given(self, name: str) -> list[dict[str, Any]]:
        """Input of a step or of an action every time it began."""
        return [input_ for began, input_ in self._began() if began == name]

    def waited(self) -> list[str]:
        """Steps that waited for something but an agent."""
        return [f"{e['stage']}.{e['step']}" for e in self.events("engine/step.waiting") if "attempt" not in e["data"]]

    def stub(self, module: str, actions: Mapping[str, Mapping[str, Any]]) -> None:
        """Puts stubs in place of the actions of a module that its own code does."""
        for action, data in actions.items():
            name = action.replace("-", "_")
            self._write_stub(f"modules/{module}/actions/{name}.py", name, module, action, {"status": "success", "data": data})

    def stub_gates(self, *modules: str) -> None:
        """Puts stubs in place of the gates of modules."""
        for module in modules:
            file = self.machine.cache / "kit" / VERSION / "modules" / module / "module.json"
            for gate, spec in yaml.load(file.read_text(encoding="utf-8"))["gates"].items():
                self._write_stub(f"modules/{module}/{spec['run']}", "gate", module, gate, {"gate": f"{module}/{gate}", "status": "success"})

    # Рабочая копия, как в задании CI, остается на своей ветке, а коммит изменения только лежит в клоне.
    def proposed(self, path: str, text: str) -> str:
        """Commits a change of one file outside of the working copy and returns its head."""
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("switch", "-q", "--detach")
        self.write(path, text)
        self.commit("change")
        head = self.git("rev-parse", "HEAD").strip()
        self.git("switch", "-q", "main")
        return head

    def hosting(self, actions: Mapping[str, Mapping[str, Any]]) -> None:
        """Gives git.fake the actions of a hosting with their answers."""
        self.manifest("git.fake", actions=[*GIT_FAKE["actions"], *(action for action in actions if action not in GIT_FAKE["actions"])])
        self._answers("git.fake", actions)

    def connect(self, module: str, actions: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
        """Makes the extension <module>.fake with these answers and returns its entry of the config."""
        name = f"{module}.fake"
        write_extension(self.fake(name), {"id": name, "implements": module, "run": "ext.py", "actions": list(actions)})
        self._answers(name, actions)
        return {"path": str(self.fake(name))}

    def _answers(self, extension: str, actions: Mapping[str, Mapping[str, Any]]) -> None:
        for action, data in actions.items():
            self.reply(extension, action, {"status": "success", "data": data})

    def _write_stub(self, file: str, function: str, owner: str, name: str, default: Mapping[str, Any]) -> None:
        """Puts a stub in place of the code of an action or a gate."""
        path = self.machine.cache / "kit" / VERSION / file
        path.parent.mkdir(exist_ok=True)
        path.write_text(STUB.format(function=function, owner=owner, name=name, default=default), encoding="utf-8")

    def _began(self) -> list[tuple[str, dict[str, Any]]]:
        return [(e["data"]["uses"] if "." in e["data"]["uses"] else e["step"], e["data"].get("input", {}))
                for e in self.events("engine/step.started")]
