"""Test kinds of the tests setting match their types and their scenarios and programs exist."""

from collections.abc import Iterator
from pathlib import PurePosixPath

from core.api import Finding, config, context, data, process
from core.api.types import DataError
from workflows.develop.messages import msg
from workflows.develop.types import AgentKind, RunKind, Scenario, TestKind

_SETTING = "workflows.develop.settings.tests"


def _scenarios(directory: str, where: str) -> Iterator[str]:
    # Внешний источник сверяет только роль tester.
    if "://" in directory:
        return
    # Каталог сравнивается как путь: в маске [1] стало бы набором знаков, а ./ и // не совпали бы ни с чем.
    place = PurePosixPath(directory.strip("/"))
    files = [name for name in context.files(["**/*.yaml"]) if PurePosixPath(name).parent == place]
    if not files:
        yield msg("scenarios_missing", where, directory)
    for name in files:
        try:
            scenario = data.read(name)
        except DataError as error:
            yield f"{name}: {error}"
            continue
        text = data.problem(scenario, Scenario)
        if text:
            yield f"{name}: {text}"
        elif not scenario["steps"]:
            yield msg("steps_empty", name)


def _kind(kind: TestKind, where: str) -> Iterator[str]:
    names = {"environments": [kind["env"]] if "env" in kind else []}
    if "run" in kind:
        program = process.missing(kind["run"])
        if program:
            yield msg("kind_program_missing", where, program)
    else:
        names["tools"] = kind["agent"].get("tools", [])
        yield from _scenarios(kind["agent"]["scenarios"], where)
    for section, used in names.items():
        known = config.get(section) or {}
        yield from (msg("name_unknown", where, section, name) for name in used if name not in known)


def check() -> Iterator[Finding]:
    """Names test kinds that cannot run."""
    for name, kind in (config.get(_SETTING) or {}).items():
        where = f"{_SETTING}.{name}"
        run = isinstance(kind, dict) and "run" in kind
        text = data.problem(kind, RunKind if run else AgentKind, where)
        for found in [text] if text else _kind(kind, where):
            yield {"ruleId": "develop/tests", "message": {"text": found}}
