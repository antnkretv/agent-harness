"""ah init: answers, detection of extensions and the files of .ah/."""

import re
import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..api.types import FileWrite, Finding, InitIn, InstallMode, Question
from ..config import current, machine
from ..config.project import Project, write_lock
from ..context.git import files, git
from ..context.masks import matching
from ..lib import yaml
from ..names import AGENTS
from ..refusal import INVALID, UNAVAILABLE, Refusal
from ..registry.calls import invoke
from ..registry.declarations import Extension, Module, Registry
from . import release
from .checks import preset_gates

NONE = "none"
GITIGNORE = "# agent-harness: run state and the personal config stay out of git\nconfig.local.yaml\nworktrees/\n"


@dataclass
class _Answers:
    """Answers from --answer, the terminal and defaults, in this order."""

    given: dict[str, str]
    used: set[str] = field(default_factory=set)

    def ask(self, key: str, text: str, options: Sequence[str] = (), default: str | None = None) -> str:
        self.used.add(key)
        value = self.given.get(key)
        if value is None and sys.stdin.isatty():
            value = self._prompt(text, options, default)
        if value is None:
            value = default
        if value is None:
            raise Refusal(INVALID, f"no answer for {key}. Run: ah init --answer {key}=<{'|'.join(options) or 'value'}>")
        if options and value not in options:
            raise Refusal(INVALID, f"answer {key} must be one of {', '.join(options)}")
        return value

    @staticmethod
    def _prompt(text: str, options: Sequence[str], default: str | None) -> str | None:
        hint = f" ({', '.join(options)})" if options else ""
        print(f"{text}{hint}{f' [{default}]' if default is not None else ''}: ", end="", file=sys.stderr, flush=True)
        return sys.stdin.readline().strip() or None

    def refuse(self, unknown: Sequence[str]) -> None:
        if unknown:
            raise Refusal(INVALID, f"ah init has no question {unknown[0]}. Questions: {', '.join(sorted(self.used))}")


def parse_answers(pairs: Sequence[str]) -> dict[str, str]:
    """Parses <question>=<answer> arguments."""
    answers = {}
    for pair in pairs:
        key, equals, value = pair.partition("=")
        if not equals or not key:
            raise Refusal(INVALID, f"--answer takes <question>=<answer>, not {pair}")
        answers[key] = value
    return answers


def _host(origin: str) -> str:
    """Returns the host of a URL or of an scp-like address user@host:path."""
    return urlsplit(origin).hostname or origin.partition(":")[0].rpartition("@")[2]


def _detected(project: Project, registry: Registry, mode: InstallMode, origin: str,
              asked: set[str]) -> Iterator[Extension]:
    """Returns extensions whose product is seen in the origin address or in the files."""
    known = files(project.workdir)
    for module in registry.release.modules.values():
        if module.id in asked or not module.works_in(mode):
            continue
        found = []
        for extension in registry.available(module).values():
            detect = extension.data.get("detect", {})
            if (detect.get("remote") and detect["remote"] in _host(origin)) or matching(known, detect.get("files", [])):
                found.append(extension)
        if not found and module.data.get("required"):
            remotes = [ext.data["detect"]["remote"] for ext in registry.available(module).values()
                       if ext.data.get("detect", {}).get("remote")]
            raise Refusal(INVALID, f"no {module.id} extension fits origin {_host(origin) or 'without address'} "
                                   f"({', '.join(remotes)}). Set it with: git remote add origin <url>")
        yield from found[:module.limit]


def _from_presets(registry: Registry, mode: InstallMode, preset: str) -> Iterator[Extension]:
    """Returns extensions whose own presets list puts their gates into the preset."""
    for module in registry.release.modules.values():
        if module.works_in(mode):
            yield from (extension for extension in registry.available(module).values()
                        if preset in extension.data.get("presets", {}))


def _section(names: Sequence[str], module: Module) -> Any:
    return names[0] if module.single or (len(names) == 1 and module.id != AGENTS) else list(names)


def _module_questions(project: Project, draft: dict[str, Any], chosen: Sequence[Extension], answers: _Answers,
                      detected: dict[str, Any], mode: InstallMode) -> tuple[list[FileWrite], list[Finding]]:
    """Runs init of chosen extensions until they have no questions; adds their settings to the draft."""
    writes: list[FileWrite] = []
    findings: list[Finding] = []
    config = current.load({project.config_file: yaml.dump(draft)}, mode)
    for extension in chosen:
        module = extension.module
        if "init" not in module.actions or "init" not in extension.actions:
            continue
        replies: dict[str, str] = {}
        while True:
            data: InitIn = {"mode": mode, "answers": replies, "detected": detected}
            result = invoke(config, extension, "init", data)
            if result["status"] != "success":
                cause = result["cause"] if result["status"] == "error" else f"init returned {result['status']}"
                raise Refusal(UNAVAILABLE, f"{extension.id}: {cause}")
            questions: list[Question] = [item for item in result["data"]["questions"] if item["id"] not in replies]
            if not questions:
                break
            for question in questions:
                replies[question["id"]] = answers.ask(f"{module.id}.{question['id']}", question["text"],
                                                      question.get("options", []),
                                                      question.get("recommended", question.get("default")))
        out = result["data"]
        findings += out["findings"]
        writes += out["files"]
        if out["config"]:
            _add_settings(draft, extension, out["config"])
    return writes, findings


def _add_settings(draft: dict[str, Any], extension: Extension, settings: Mapping[str, Any]) -> None:
    module = extension.module
    entry = {"use": extension.name, **settings}
    section = draft[module.id]
    if module.single or not isinstance(section, list):
        draft[module.id] = entry if module.single else [entry]
    else:
        draft[module.id] = [entry if item == extension.name else item for item in section]


def _targets(project: Project, writes: Sequence[FileWrite]) -> list[tuple[Path, str]]:
    """Resolves files of modules; a path outside of the project and a file that is already there are refused."""
    found: dict[Path, str] = {}
    for item in writes:
        target = (project.workdir / item["path"]).resolve()
        if not target.is_relative_to(project.workdir.resolve()):
            raise Refusal(INVALID, f"init of a module asks to write outside of the project: {item['path']}")
        if target.exists() or target in found:
            raise Refusal(INVALID, f"{item['path']} exists, ah init does not overwrite it")
        found[target] = item["content"]
    return list(found.items())


def _exclude(project: Project) -> None:
    if not project.is_local():
        project.exclude_file.parent.mkdir(parents=True, exist_ok=True)
        old = project.exclude_file.read_text(encoding="utf-8") if project.exclude_file.exists() else ""
        gap = "\n" if old and not old.endswith("\n") else ""
        project.exclude_file.write_text(f"{old}{gap}.ah/\n", encoding="utf-8")


def set_up(project: Project, registry: Registry, given: dict[str, str]) -> list[Finding]:
    """Asks the questions and writes .ah/; nothing is written before the last answer. Returns module findings."""
    kit = registry.release.dir
    checksum = release.checksum(kit)
    if not checksum:
        raise Refusal(UNAVAILABLE, f"cached kit {kit.name} has no archive sum. Delete {kit} and run: ah init")
    findings: list[Finding] = []
    mode: InstallMode = "local" if project.is_local() else "project"
    if not project.config_file.exists():
        mode, draft, writes, findings = _collect(project, registry, _Answers(given))
        text = yaml.dump(draft)
        config = current.load({project.config_file: text}, mode)
        # Нарушения своих слоев разработчика видит doctor, а в новом файле их быть не может: там бывает секрет.
        own = [problem for problem in config.violations if problem.startswith(f"{project.config_file}:")]
        for problem in (*config.problems, *own):
            raise Refusal(INVALID, problem)
        for path, content in [*_targets(project, writes), (project.config_file, text)]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    elif given:
        raise Refusal(INVALID, ".ah/config.yaml exists and answers do not change it. Run: ah init")
    ignore = project.ah / ".gitignore"
    if not ignore.exists():
        ignore.write_text(GITIGNORE, encoding="utf-8")
    if mode == "local":
        _exclude(project)
    write_lock(project, kit.name, checksum, machine.kit()["schema"])
    return findings


def _collect(project: Project, registry: Registry, answers: _Answers) \
        -> tuple[InstallMode, dict[str, Any], list[FileWrite], list[Finding]]:
    modules = registry.release.modules
    questions: Mapping[str, Any] = registry.release.commands["init"]["questions"]
    replies: dict[str, str] = {}
    chosen: list[Extension] = []
    for key, question in questions.items():
        module = modules.get(question.get("module", ""))
        options = question.get("options", [])
        if module:
            options = [*registry.available(module), *([NONE] if question.get("default") == NONE else [])]
        replies[key] = answers.ask(key, question["text"], options, question.get("default"))
        if module and replies[key] != NONE:
            chosen.append(registry.extension(module, replies[key]))
    mode: InstallMode = "local" if replies["mode"] == "local" else "project"
    if mode == "project" and project.is_local():
        raise Refusal(INVALID, f".ah/ is listed in {project.exclude_file}, this is mode local. Delete the line for "
                               "mode project")
    draft: dict[str, Any] = {"schema": machine.kit()["schema"], "language": replies["language"]}
    settings = _workflow_settings(registry, answers)
    # Опечатка в имени вопроса видна до вызова кода модулей; ответы модулей названы <модуль>.<вопрос>.
    answers.refuse([key for key in answers.given
                    if key not in answers.used and key.partition(".")[0] not in modules])
    origin = (git(project.workdir, "remote", "get-url", "origin") or "").strip()
    asked = {question["module"] for question in questions.values() if "module" in question}
    for extension in (*_detected(project, registry, mode, origin, asked),
                      *_from_presets(registry, mode, replies["preset"])):
        if extension.id not in {item.id for item in chosen}:
            chosen.append(extension)
    names: dict[str, list[str]] = {}
    for extension in chosen:
        names.setdefault(extension.module.id, []).append(extension.name)
    draft |= {module: _section(found, modules[module]) for module, found in names.items()}
    # Пароль в адресе origin модулям не нужен, а свое расширение получает вход чужим процессом.
    shown = re.sub(r"//[^/]*@", "//", origin)
    writes, findings = _module_questions(project, draft, chosen, answers, {"origin": shown, "extensions": names}, mode)
    owners = [*(modules[name] for name in names), *chosen]
    checks = {gate: {**({"on": spec["step"]} if "step" in spec else {}), **({"ci": True} if mode == "project" else {})}
              for gate, spec in preset_gates(owners).get(replies["preset"], {}).items()}
    if checks:
        draft["checks"] = checks
    if settings:
        draft["workflows"] = settings
    answers.refuse(sorted(answers.given.keys() - answers.used))
    return mode, draft, writes, findings


def _workflow_settings(registry: Registry, answers: _Answers) -> dict[str, Any]:
    """Asks workflow settings marked ask; returns the ones that differ from defaults."""
    found: dict[str, Any] = {}
    for workflow in registry.workflows():
        for name, setting in workflow.settings.items():
            if setting.get("ask"):
                default = setting.get("default")
                value = answers.ask(f"{workflow.id}.{name}", setting.get("description", name),
                                    default=None if default is None else str(default))
                if value != str(default):
                    found.setdefault(workflow.id, {"settings": {}})["settings"][name] = value
    return found
