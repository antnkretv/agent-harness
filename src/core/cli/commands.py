"""Handlers of core commands."""

import getpass
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from ..acceptance import gates
from ..api.types import Finding
from ..config import current, edit
from ..context import rules, texts
from ..install import setup, sync
from ..install.checks import input_needs, required_modules
from ..install.doctor import diagnose
from ..install.eject import eject
from ..names import CALLER_ENV
from ..refusal import INVALID, NOT_CLEAN, UNAVAILABLE, Refusal
from ..registry import calls
from ..registry.declarations import Module, Registry, running
from .output import finding_line, hide, result_lines, value_text
from .usage import Invocation


def _read_json(file: str | None) -> Any:
    source = file or "stdin"
    try:
        return json.loads(Path(file).read_text(encoding="utf-8") if file else sys.stdin.read())
    except (OSError, ValueError) as error:
        raise Refusal(INVALID, f"{source}: {error}") from None


def _gate(invocation: Invocation) -> int:
    name = invocation.text("id")
    results = hide(gates.run(current.valid(), [name] if name else None))
    for line in (line for result in results for line in result_lines(result)):
        print(line)
    statuses = {result["status"] for result in results}
    return UNAVAILABLE if "error" in statuses else NOT_CLEAN if "failure" in statuses else 0


def _print_result(result: Mapping[str, Any]) -> int:
    """Prints an ActionResult for the calling program; an error is a refusal."""
    if result["status"] == "error":
        raise Refusal(UNAVAILABLE, result["cause"])
    print(json.dumps(result, ensure_ascii=False))
    return NOT_CLEAN if result["status"] == "failure" else 0


def _call(invocation: Invocation) -> int:
    config = current.valid()
    data = _read_json(invocation.text("file"))
    return _print_result(calls.call(config, os.environ.get(CALLER_ENV), invocation.text("module.action") or "", data))


def module_command(module: Module, declaration: Mapping[str, Any], invocation: Invocation) -> int:
    """Runs a command of a module: its action gets the arguments as input."""
    config = current.valid()
    if module.id not in config.enabled:
        raise Refusal(INVALID, f"{declaration['usage']} needs module {module.id}. "
                               f"Add section {module.id} to .ah/config.yaml")
    if not module.works_in(config.mode):
        raise Refusal(INVALID, f"module {module.id} does not work in install mode {config.mode}")
    owner = calls.provider(config, module, declaration["action"])
    if owner is None:
        raise Refusal(INVALID, f"no enabled extension of {module.id} has action {declaration['action']}")
    result = calls.invoke(config, owner, declaration["action"], invocation.values)
    if result["status"] == "error":
        raise Refusal(UNAVAILABLE, result["cause"])
    if result["status"] == "failure":
        return _print_findings(result["findings"])
    if result["status"] == "success" and result["data"]:
        print(json.dumps(hide(result["data"]), ensure_ascii=False))
    return 0


def _show_config() -> None:
    config = current.valid().with_workflows()
    for key, sourced in config.effective().items():
        print(f"{key} {value_text(sourced['value'])} {sourced['source']}")


def _show_rules() -> None:
    registry = rules.read(current.valid())
    if registry is None:
        raise Refusal(INVALID, "the project has no .ah/registry.yaml")
    for entry in registry.get("rules", []):
        print(f"{entry['id']} {entry['path']} {', '.join(entry['paths'])}")
    for override in registry.get("overrides", []):
        print(f"{override['id']} override {override['status']}")


def _show(invocation: Invocation) -> int:
    kind, name = invocation.text("kind") or "", invocation.text("id")
    if kind in ("config", "rules"):
        if name:
            raise Refusal(INVALID, f"ah show {kind} takes no id")
        _show_config() if kind == "config" else _show_rules()
        return 0
    if not name:
        raise Refusal(INVALID, f"ah show {kind} needs an id. Usage: ah show <kind> [<id>]")
    config = current.valid()
    if kind == "workflow":
        file = config.registry.workflow(name).dir / "workflow.yaml"
        parts = [texts.Part(file, file.read_text(encoding="utf-8"))]
    else:
        parts = texts.find(config, kind, name)
    if not parts:
        raise Refusal(INVALID, f"no {kind} {name}")
    for part in parts:
        root = config.project.root
        print(f"# {part.file.relative_to(root) if part.file.is_relative_to(root) else part.file}")
        print(part.text.rstrip("\n"))
    return 0


def _eject(invocation: Invocation) -> int:
    config = current.valid()
    copy = eject(config, invocation.text("kind") or "", invocation.text("id") or "")
    print(f"copied to {copy.relative_to(config.project.root)}")
    return 0


def _config_set(invocation: Invocation) -> int:
    config = current.load()
    key, text = invocation.text("key") or "", invocation.text("value")
    secret = edit.secret_setting(config, key)
    if secret is None:
        if text is None:
            unknown = f"{key} is not a secret, give its value: ah config set {key} <value>"
            raise Refusal(INVALID, config.problems[0] if config.problems else unknown)
        edit.set_value(config, key, text, to_machine=invocation.flag("machine"))
        return 0
    if text is not None or invocation.flag("machine"):
        raise Refusal(INVALID, f"{key} is a secret and is read from input. Run: ah config set {key}")
    value = getpass.getpass(f"{key}: ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\r\n")
    if not value:
        raise Refusal(INVALID, f"no value for {key} in the input")
    edit.set_secret(config, secret, value)
    return 0


def _print_findings(findings: Sequence[Finding]) -> int:
    for finding in hide(findings) if findings else []:
        print(finding_line(finding))
    return NOT_CLEAN if findings else 0


def _doctor(invocation: Invocation) -> int:
    findings = diagnose(current.load())
    if not findings:
        print("ok")
    return _print_findings(findings)


def _init(invocation: Invocation) -> int:
    project = current.project()
    answers = setup.parse_answers(invocation.values.get("answer", []))
    findings = [] if project.lock_file.exists() else setup.set_up(project, Registry(running(), project.ah), answers)
    return max(_print_findings(findings), _doctor(invocation))


def _sync(invocation: Invocation) -> int:
    agent = invocation.text("agent")
    if agent:
        sync.add_agent(current.valid(), agent)
    return _print_findings(sync.sync(current.valid(), remove=invocation.flag("remove")))


def _upgrade(invocation: Invocation) -> int:
    version, diffs = sync.upgrade(current.valid())
    for line in (f"kit {version} is pinned", *diffs):
        print(line)
    return _print_findings(sync.sync(current.valid()))


def _run(invocation: Invocation) -> int:
    config = current.valid()
    workflow = config.registry.workflow(invocation.text("workflow") or "")
    for problem in (*required_modules(config), *input_needs(config, workflow, dict(invocation.free))):
        raise Refusal(INVALID, problem)
    return _no_engine(invocation)


def _no_engine(invocation: Invocation) -> int:
    raise Refusal(UNAVAILABLE, f"kit {running().dir.name} cannot run workflows: the release has no engine")


HANDLERS: dict[str, Callable[[Invocation], int]] = {
    "gate": _gate, "call": _call, "show": _show, "eject": _eject, "config set": _config_set,
    "hook": lambda invocation: 0,
    "doctor": _doctor, "init": _init, "sync": _sync, "upgrade": _upgrade, "run": _run,
    **dict.fromkeys(("next", "report", "resume", "skip", "cancel", "accept", "requirement defer",
                     "requirement drop", "log"), _no_engine),
}
