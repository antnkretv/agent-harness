"""Context of an agent step and the text of its task."""

import json
import typing
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from core.config.effective import Config
from core.context import git, texts
from core.context.masks import matching
from core.lib.process import execute
from core.lib.refusal import UNAVAILABLE, Refusal
from core.registry.typecheck import short

from ..api.types import DocRef, OverrideRef, Proposal, RoleMode, RuleRef, StepContext
from ..definition.values import seconds
from ..messages import msg
from ..run.copy import task_directory
from ..run.live import Live, contents
from ..run.scope import declaring
from ..run.state import StepRun, Visit
from . import rules
from .form import Contract, contract, shown

# Их агент видит в других частях задания или они нужны только движку.
_OWN_PARAMETERS = {"role", "prompt", "mode", "reviewers", "procedure", "diff", "branch", "paths"}
_SHOWN = ("workdir", "branch", "base", "paths", "rules", "knowledge", "overrides", "skill", "language", "task", "requirements")

_FETCH = "120s"

_EVIDENCE = [{"kind": "file | command | read | quote", "path": "", "command": "", "exitCode": 0, "quote": ""}]
_COMMON: dict[str, Any] = {
    "requirements": [{"id": 1, "status": "done | partial | none", "evidence": _EVIDENCE,
                      "propose": f"{shown(Proposal)}, optional"}],
    "added": [{"text": "", "quote": ""}],
    "conflicts": [{"rule": {"path": "", "quote": ""}, "other": {"path": "", "quote": ""}}],
    "paths": [""],
}


def given(live: Live, visit: Visit, step: StepRun, attempt: str, mode: RoleMode) -> StepContext:
    """Returns the context of an agent step."""
    run, scope, project = live.run, live.scope, live.config.project
    base = step.input.get("base") or scope.base
    paths = step.input.get("paths") or git.changed(live.workdir, git.branch_point(live.workdir, base)) or run.paths
    role: str = step.input["role"]
    place = f"{visit.place}.{step.step}"
    found: StepContext = {
        "run": run.id, "workflow": run.workflow, "stage": visit.place, "step": step.step, "attempt": attempt,
        "role": role, "mode": mode, "inputs": scope.inputs(visit.place),
        "data": {name: run.data.get(name) for name in scope.part(visit.place, "reads")}, "base": base, "branch": step.input.get("branch") or run.branch,
        "workdir": str(live.workdir), "taskDir": str(task_directory(project, run.branch)), "paths": paths,
        "prompts": prompt_files(live, step), "rules": [], "overrides": [],
        "requirements": [item for item in run.requirements if place in item.get("steps", [place])],
    }
    if run.sessions:
        found["session"] = run.sessions[-1]
    if (task := task_text(live)) is not None:
        found["task"] = task
    if skill := step.input.get("skill"):
        found["skill"] = skill
    if language := live.config.values.at(("language",)):
        found["language"] = language
    registry = rules.read(live.config)
    if registry:
        files = git.files(live.workdir)
        found["rules"] = list(_rules(registry, files, paths, role))
        found["knowledge"] = list(_documents(registry, files, paths))
        found["overrides"] = list(_overrides(registry, paths, {place, f"{run.workflow}.{place}", step.input["prompt"]},
                                             step.input.get("reviewers") or []))
    return found


def task_text(live: Live) -> str | None:
    """Returns the text of the task."""
    name = live.scope.kind_name("task")
    value = live.run.data.get(name) if name else None
    return contents(live.scope.data, {name: value}, live.workdir).get(name, value) if name and value else None


def prompt_files(live: Live, step: StepRun) -> list[str]:
    """Returns the files the text of a step is made of."""
    names = ["engine/step", step.input["prompt"], *_reviewers(step)]
    parts = [part for name in names for part in texts.find(live.config, "prompt", name)]
    return [str(part.file) for part in [*parts, *_procedure(live.config, step)]]


# У роли бывает только чтение файлов, и git она не позовет. Коммита чужого PR может не быть в клоне.
def patch(live: Live, step: StepRun) -> str | None:
    """Returns the diff from the base of a step to its head."""
    head = step.input.get("head")
    if not head:
        return None
    base, cwd = step.input.get("base") or live.scope.base, str(live.workdir)
    since = next(iter(git.base_refs(live.workdir, base)), base)
    causes = []
    if git.git(live.workdir, "cat-file", "-e", f"{head}^{{commit}}") is None:
        fetched = execute(f"git fetch --quiet origin {head}".split(), cwd=cwd, timeout=seconds(_FETCH))
        causes.append(msg("step_timeout", _FETCH) if fetched.timed_out else fetched.output)
    done = execute(f"git diff {since}...{head}".split(), cwd=cwd, stdin=b"")
    if done.code:
        raise Refusal(UNAVAILABLE, msg("diff_failed", base, head, " ".join([*causes, done.errors]).strip()))
    return done.output


# findings - почему отклонен прошлый отчет.
def text(live: Live, step: StepRun, context: StepContext, findings: str | None, patch: str | None) -> str:
    """Returns the task of an agent step."""
    config, form = live.config, contract(live.config, step.input["prompt"])
    more = [form.text]
    if context["mode"] == "subagent":
        more.insert(0, _part(config, "subagent", Role=context["role"], Attempt=context["attempt"]))
    if findings:
        more.insert(0, _part(config, "rework", Findings=findings))
    elif step.head:
        more.insert(0, _part(config, "again"))
    for part in _procedure(config, step):
        more.append(_part(config, "procedure", Procedure=step.input["procedure"]["name"], Text=part.text.strip()))
    reviewers = _reviewers(step)
    if reviewers:
        bodies = [texts.joined(texts.find(config, "prompt", name)).strip() for name in reviewers]
        more.append(_part(config, "reviewers", Text="\n\n".join(
            f"### {name.rpartition('/')[2]}\n\n{body}" for name, body in zip(reviewers, bodies, strict=True))))
    shown = {name: context[name] for name in _SHOWN if context.get(name)}  # type: ignore[literal-required]
    data = {name: value for name, value in context["data"].items() if name in _OWN_PARAMETERS or name not in step.input}
    parameters = {name: value for name, value in step.input.items() if name not in _OWN_PARAMETERS and value is not None}
    return _part(config, "step", Step=f"{context['stage']}.{context['step']}", Attempt=context["attempt"], Role=context["role"],
                 Mode=context["mode"], Contract="\n\n".join(more), Input=_json({**data, **parameters, **({} if patch is None else {"patch": patch})}),
                 Context=_json(shown), Form=_json(_form(config, form, context["attempt"])))


def _rules(registry: Mapping[str, Any], files: Sequence[str], paths: Sequence[str], role: str) -> Iterator[RuleRef]:
    """Returns the rules of the changed paths and of the role."""
    for entry in registry.get("rules", []):
        if role not in entry.get("roles", [role]):
            continue
        whole = "**" in entry["paths"]
        if whole or matching(paths, entry["paths"]):
            for path in _files(files, entry["path"]):
                yield {"id": entry["id"], "path": path, "why": "all" if whole else "paths"}


def _documents(registry: Mapping[str, Any], files: Sequence[str], paths: Sequence[str]) -> Iterator[DocRef]:
    for entry in registry.get("knowledge", []):
        if "paths" in entry and not matching(paths, entry["paths"]):
            continue
        for path in entry["path"] if isinstance(entry["path"], list) else [entry["path"]]:
            for file in _files(files, path):
                yield {"id": entry["id"], "path": file}


# Предложенное, но не принятое человеком, не действует.
def _overrides(registry: Mapping[str, Any], paths: Sequence[str], step: set[str], reviewers: Sequence[str]) -> Iterator[OverrideRef]:
    for entry in registry.get("overrides", []):
        named = [*entry.get("steps", []), *entry.get("reviewers", [])]
        if entry["status"] == "accepted" and (not named or {*named} & {*step, *reviewers}) and (
                "paths" not in entry or matching(paths, entry["paths"])):
            yield {"id": entry["id"], "text": entry["text"]}


# Промпт проверяющего лежит у этапа, а без него - у workflow.
def _reviewers(step: StepRun) -> list[str]:
    """Returns the prompts of the reviewers of a step."""
    owner = step.input["prompt"].partition("/")[0]
    return [name if "/" in name else f"{owner}/{name}" for name in step.input.get("reviewers") or []]


def _procedure(config: Config, step: StepRun) -> list[texts.Part]:
    """Returns the prompt of the procedure of a step."""
    wanted = step.input.get("procedure")
    if not wanted:
        return []
    owner = declaring(config, wanted["from"], wanted["name"])
    if owner is None:
        return []
    file: Path = owner.dir / owner.data["procedures"][wanted["name"]]["prompt"]
    return [texts.Part(file, file.read_text(encoding="utf-8"))]


def _part(config: Config, name: str, **slots: Any) -> str:
    """Returns a text of the engine with its slots filled."""
    return texts.substitute(texts.joined(texts.find(config, "prompt", f"engine/{name}")), slots).strip()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _form(config: Config, form: Contract, attempt: str) -> dict[str, Any]:
    """Returns the form of a report as an example."""
    fields = {name: " - ".join(filter(None, (_type(spec), spec.get("description")))) for name, spec in form.fields.items()}
    common = {**_COMMON, "commit": _commit(config)}
    return {"attempt": attempt, **{name: common[name] for name in form.common}, **({"data": fields} if fields else {})}


def _files(files: Sequence[str], path: str) -> list[str]:
    """Returns the files of a path or of a mask."""
    return matching(files, [path]) if any(char in path for char in "*?{[") else [path]


def _type(spec: Mapping[str, Any]) -> str:
    """Returns the type of a field of a form."""
    if "items" not in spec:
        return shown(short(spec["type"]))
    fields = "{" + ", ".join(f"{name}: {shown(short(type_))}" for name, type_ in spec["items"].items()) + "}"
    return {"map": fields, "list": f"[{fields}]"}.get(spec["type"], f"{{<key>: [{fields}]}}")   # map[string, list]


# Форму объявляет действие, которое коммитит.
def _commit(config: Config) -> dict[str, str]:
    """Returns the fields of a commit with their types."""
    declared = next(((module, action["fields"]) for module in config.enabled.values() for action in module.actions.values()
                     if action.get("artifact") == "commit" and "fields" in action), None)
    if declared is None:
        return {}
    form = short(declared[1], declared[0].id)
    return {name: hint.__name__ if name in form.__required_keys__ else f"{hint.__name__}, optional"
            for name, hint in typing.get_type_hints(form).items()}
