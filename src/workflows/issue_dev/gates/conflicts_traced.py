"""Gate issue-dev/conflicts-traced: conflicts quote rules of the changed files from the base branch."""

from collections.abc import Iterator
from pathlib import Path

from core.api import GateResult, process
from engine.api import context
from engine.api.types import StepContext, StepGateInput

from ..messages import msg
from .quotes import quoted
from .result import result

_CONTRACT = "contract:"


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _problems(input))


def _problems(input: StepGateInput) -> Iterator[str]:
    conflicts = input["report"].get("conflicts")
    if not conflicts:
        return
    step = context.current()
    rules = {rule["path"] for rule in step["rules"]}
    for conflict in conflicts:
        rule, other = conflict["rule"], conflict["other"]
        for side in (rule, other):
            if side is other and side["path"].startswith(_CONTRACT):
                text = _contract(step, side["path"])
            elif side["path"] in rules:
                text = _on_base(step["base"], side["path"])
            else:
                yield msg("rule_not_of_files", side["path"])
                continue
            if not quoted(side["quote"], text):
                yield msg("rule_not_quoted", side["path"], side["quote"])


# Агент видит контракт только своего шага.
def _contract(step: StepContext, path: str) -> str:
    """Returns the contract of the step with the additions of the project."""
    name = path.rpartition("/")[2]
    files = [Path(file) for file in step["prompts"]]
    return "\n".join(file.read_text(encoding="utf-8") for file in files if file.name in (f"{name}.md", f"{name}.append.md"))


# Локальная ветка базы отстает от origin.
def _on_base(base: str, path: str) -> str:
    """Returns a file of the base branch."""
    for ref in (f"refs/remotes/origin/{base}", base):
        done = process.run(["git", "show", f"{ref}:{path}"])
        if done["exitCode"] == 0:
            return done["output"]
    return ""
