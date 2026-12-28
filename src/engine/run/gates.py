"""Gates of the acceptance of a step and of the steps that run gates."""

import copy
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

from core.api.types import Finding, GateResult
from core.config.effective import Config
from core.context import git
from core.context.masks import matching
from core.gates import gates
from core.gates.formats import is_advice
from core.lib.mask import mask_json
from core.registry import calls
from core.registry.declarations import Extension

from ..api.types import AgentCapabilities, TranscriptIn
from ..messages import msg
from .live import Live


# labels - место и шаг, None - итоговый прогон: все включенные гейты.
def turned_on(live: Live, labels: Collection[str] | None, base: str) -> list[str]:
    """Returns the gates the section checks turns on whose paths cover the changed files."""
    config = live.config
    found = [gate for name, entry in config.checks().items() if entry != "off" and (gate := gates.find(config, name))]
    found = [gate for gate in found if labels is None or set(gate.labels) & set(labels)]
    if any(gate.paths is not None for gate in found):
        files = git.changed(live.workdir, git.branch_point(live.workdir, base))
        found = [gate for gate in found if gate.paths is None or matching(files, gate.paths)]
    return [gate.id for gate in found]


# wanted - params гейта из приемки по его id; since - откуда считать измененные файлы, base - где находка уже была;
# context - поля входа гейта на Python; files - измененные файлы, если в рабочей копии их нет.
def judged(live: Live, wanted: Mapping[str, Mapping[str, Any]], since: str, base: str, context: Mapping[str, Any],
           files: Sequence[str] | None = None) -> list[GateResult]:
    """Runs gates and marks the findings that the base branch already has."""
    checks = live.config.checks()
    found = []
    for name, params in wanted.items():
        given = {**context, **({"params": params} if params else {})}
        # Дальше текст находок переписывают, а переписанное значение маска не узнает.
        [result] = mask_json(gates.run(live.config, [name], files=files, base=since, context=given, keep=live.keep), live.config.secret_values())
        if "output" in result and not result["output"]["tail"]:   # команда ничего не напечатала
            del result["output"]
        entry = checks.get(name)
        if result["status"] == "failure" and isinstance(entry, dict) and entry.get("baseline"):
            result = {**result, "findings": _compared(live, name, result["findings"], since, base, given, files)}
        found.append(result)
    return found


# Находки базы и советы задачу не держат.
def new_findings(result: GateResult) -> list[Finding]:
    """Returns the findings the change has to answer for."""
    if result["status"] != "failure":
        return []
    return [finding for finding in result["findings"] if finding.get("baselineState") != "unchanged" and not is_advice(finding)]


def verdict(results: Iterable[GateResult]) -> dict[str, Any]:
    """Returns the result of a step that runs gates."""
    results = list(results)
    cause = next((f"{result['gate']}: {result['cause']}" for result in results if result["status"] == "error"), None)
    if cause:
        return {"status": "error", "cause": cause}
    findings = [finding for result in results for finding in new_findings(result)]
    return {"status": "failure", "findings": findings} if findings else {"status": "success"}


# Агент неизвестен - спросить не о чем. Хуки молчат - гейт идет по транскрипту сессии, которая сдает отчет.
def unseen(live: Live, gate: str) -> tuple[list[str], str | None]:
    """Returns the hook events a gate needs and the agent does not send, with the source that replaces them."""
    found = gates.find(live.config, gate)
    needed = found.spec.get("requires", []) if found else []
    if found is None or not needed:
        return [], None
    if live.run.unhooked:
        return needed, "transcript" if "transcript" in found.spec.get("fallback", []) and _told(live.config) else None
    agent = agent_of(live.config, live.run.agent)
    if agent is None:
        return [], "hooks"
    sent = abilities(agent)["hooks"]["events"]
    missing = [event for event in needed if event not in sent]
    if not missing:
        return [], "hooks"
    replaced = {"tool.after": "tool.after" in sent, "transcript": "transcript" in agent.actions}
    return missing, next((name for name in found.spec.get("fallback", []) if replaced[name]), None)


# Агента называет вызов, а если расширение одно - оно.
def agent_of(config: Config, name: str | None) -> Extension | None:
    """Returns the extension that leads agent steps."""
    known = [entry.extension for entry in config.entries if "hooks" in entry.extension.data.get("capabilities", {})]
    if name:
        return next((extension for extension in known if name in (extension.id, extension.name)), None)
    return known[0] if len(known) == 1 else None


def abilities(agent: Extension) -> AgentCapabilities:
    """Returns what the extension of an agent offers the engine."""
    return cast(AgentCapabilities, agent.data["capabilities"])


# Слово, с которого у агента начинается вызов скилла.
def skill_prefix(agent: Extension | None) -> str:
    """Returns what stands before the name of a skill in a message."""
    return abilities(agent).get("skillPrefix", "/") if agent else "/"


# Время в выводе разное при каждом прогоне.
def steady(text: str) -> str:
    """Returns a message without what differs in every run of a gate."""
    return re.sub(r"\d+\.\d+", "0", text)


# Гейт-команда идет на базе раз за запуск: коммит базы тот же, и ответ был бы тем же. Гейт на Python видит отчет и файлы, поэтому
# идет снова, когда они другие. Не прошел гейт там вовсе, например его или его инструмент добавила сама задача, - старых находок нет.
def _compared(live: Live, gate: str, findings: Sequence[Finding], since: str, base: str, context: Mapping[str, Any],
              files: Sequence[str] | None) -> list[Finding]:
    """Marks the findings of a gate that the base branch has too."""
    workdir = live.config.project.workdir
    point = git.branch_point(workdir, base)
    files = git.changed(workdir, git.branch_point(workdir, since)) if files is None else files
    found = gates.find(live.config, gate)
    assert found
    # Вызывающего и файлы получает только гейт на Python: итог команды от них не зависит.
    asked = [files, {**context, "report": {**context.get("report", {}), "attempt": ""}}] if found.is_python else \
        [command for command, _ in gates.commands(live.config, found)]
    key = hashlib.sha256(json.dumps([gate, point, found.entry, found.spec, asked], sort_keys=True, default=str).encode()).hexdigest()
    old = live.journal.on_base(live.run.id, key)
    if old is None:
        result = _on_base(live.config, gate, point, files, context)
        if isinstance(result, str):
            live.warn(f"{gate}: {point}: {result}")
            result = []
        else:
            live.journal.keep_base(live.run.id, key, result)
        old = result
    marked: list[Finding] = []
    for finding in findings:
        known = (same := _key(finding, workdir)) in old
        if known:
            old.remove(same)
        marked.append({**finding, "baselineState": "unchanged" if known else "new"})
    return marked


# Пустая сессия - та, которая зовет команду. Ошибку чтения назовет сам гейт.
def _told(config: Config) -> bool:
    """Tells whether an agent knows the transcript of the session that calls the command."""
    asked: TranscriptIn = {"session": ""}
    return any(answer["status"] != "failure" for answer in calls.call_each(config, "transcript", asked).values())


# changed - измененные файлы задачи; гейту идут те, что есть и в базе: сама база от себя ничем не отличается.
def _on_base(config: Config, gate: str, point: str, changed: Sequence[str], context: Mapping[str, Any]) -> list[list[str]] | str:
    """Runs a gate on the base branch and returns what its findings are known by, or why it could not run."""
    workdir, here = config.project.workdir, Path.cwd()
    with tempfile.TemporaryDirectory(prefix="ah-") as directory:
        tree = Path(directory).resolve() / "tree"
        if git.git(workdir, "worktree", "add", "--detach", str(tree), point) is None:
            return msg("baseline_failed", point)
        there = copy.copy(config)
        there.project = replace(config.project, workdir=tree)
        try:
            os.chdir(tree)   # гейт проекта берет рабочую копию из текущего каталога
            files = [path for path in changed if (tree / path).is_file()]
            [result] = mask_json(gates.run(there, [gate], files=files, base=point, context=context), config.secret_values())
        finally:
            os.chdir(here)
            git.git(workdir, "worktree", "remove", "--force", str(tree))
    if result["status"] == "error":
        return str(result["cause"])
    return [_key(finding, tree) for finding in result["findings"]] if result["status"] == "failure" else []


# Строка файла сдвигается от правок выше, поэтому в сравнении ее нет.
def _key(finding: Finding, directory: Path) -> list[str]:
    """Returns what a finding is known by on another branch."""
    files = [place.get("physicalLocation", {}).get("artifactLocation", {}).get("uri", "") for place in finding.get("locations", [])]
    return [finding["ruleId"], steady(finding["message"]["text"].replace(str(directory), "")), " ".join(files)]
