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
from ..messages import msg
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
        raise Refusal(INVALID, msg("command_needs_module", declaration["usage"], module.id, module.id))
    if not module.works_in(config.mode):
        raise Refusal(INVALID, msg("module_wrong_mode", module.id, config.mode))
    owner = calls.provider(config, module, declaration["action"])
    if owner is None:
        raise Refusal(INVALID, msg("action_no_provider", module.id, declaration["action"]))
    result = calls.invoke(config, owner, declaration["action"], invocation.values)
    if result["status"] == "error":
        raise Refusal(UNAVAILABLE, result["cause"])
    if result["status"] == "failure":
        return _print_findings(result["findings"])
    if result["status"] != "success":
        raise Refusal(UNAVAILABLE, msg("action_no_result", module.id, declaration["action"], result["status"]))
    if result["data"]:
        print(json.dumps(hide(result["data"]), ensure_ascii=False))
    return 0


def _show_config() -> None:
    config = current.valid().with_workflows()
    for key, sourced in config.effective().items():
        print(f"{key} {value_text(sourced['value'])} {sourced['source']}")


def _show_rules() -> None:
    registry = rules.read(current.valid())
    if registry is None:
        raise Refusal(INVALID, msg("rules_no_registry"))
    for entry in registry.get("rules", []):
        print(f"{entry['id']} {entry['path']} {', '.join(entry['paths'])}")
    for override in registry.get("overrides", []):
        print(f"{override['id']} override {override['status']}")


def _show(invocation: Invocation) -> int:
    kind, name = invocation.text("kind") or "", invocation.text("id")
    if kind in ("config", "rules"):
        if name:
            raise Refusal(INVALID, msg("show_takes_no_id", kind))
        _show_config() if kind == "config" else _show_rules()
        return 0
    if not name:
        raise Refusal(INVALID, msg("show_needs_id", kind))
    config = current.valid()
    if kind == "workflow":
        file = config.registry.workflow(name).dir / "workflow.yaml"
        parts = [texts.Part(file, file.read_text(encoding="utf-8"))]
    else:
        parts = texts.find(config, kind, name)
    if not parts:
        raise Refusal(INVALID, msg("text_unknown", kind, name))
    for part in parts:
        root = config.project.root
        print(f"# {part.file.relative_to(root) if part.file.is_relative_to(root) else part.file}")
        print(part.text.rstrip("\n"))
    return 0


def _eject(invocation: Invocation) -> int:
    config = current.valid()
    copy = eject(config, invocation.text("kind") or "", invocation.text("id") or "")
    print(msg("copied_to", copy.relative_to(config.project.root)))
    return 0


def _config_set(invocation: Invocation) -> int:
    config = current.load()
    key, text = invocation.text("key") or "", invocation.text("value")
    secret = edit.secret_setting(config, key)
    if secret is None:
        if text is None:
            unknown = msg("secret_value_missing", key, key)
            raise Refusal(INVALID, config.problems[0] if config.problems else unknown)
        edit.set_value(config, key, text, to_machine=invocation.flag("machine"))
        return 0
    if text is not None or invocation.flag("machine"):
        raise Refusal(INVALID, msg("secret_from_input", key, key))
    value = getpass.getpass(f"{key}: ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\r\n")
    if not value:
        raise Refusal(INVALID, msg("secret_input_empty", key))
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
    findings: list[Finding] = []
    if not project.lock_file.exists():
        findings = setup.set_up(project, Registry(running(), project.ah), answers)
        print(msg("release_pinned", running().dir.name))
    elif answers:
        raise Refusal(INVALID, msg("init_done"))
    return max(_print_findings(findings), _doctor(invocation))


def _sync(invocation: Invocation) -> int:
    agent = invocation.text("agent")
    if agent:
        sync.add_agent(current.valid(), agent)
    return _print_findings(sync.sync(current.valid(), remove=invocation.flag("remove")))


def _upgrade(invocation: Invocation) -> int:
    version, diffs = sync.upgrade(current.valid())
    for line in (msg("release_pinned", version), *diffs):
        print(line)
    return _print_findings(sync.sync(current.valid()))


def _run(invocation: Invocation) -> int:
    config = current.valid()
    workflow = config.registry.workflow(invocation.text("workflow") or "")
    for problem in (*required_modules(config), *input_needs(config, workflow, dict(invocation.free))):
        raise Refusal(INVALID, problem)
    return _no_engine(invocation)


def _no_engine(invocation: Invocation) -> int:
    raise Refusal(UNAVAILABLE, msg("engine_missing", running().dir.name))


HANDLERS: dict[str, Callable[[Invocation], int]] = {
    "gate": _gate, "call": _call, "show": _show, "eject": _eject, "config set": _config_set,
    "hook": lambda invocation: 0,
    "doctor": _doctor, "init": _init, "sync": _sync, "upgrade": _upgrade, "run": _run,
    **dict.fromkeys(("next", "report", "resume", "skip", "cancel", "accept", "requirement defer",
                     "requirement drop", "log"), _no_engine),
}
