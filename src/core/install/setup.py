"""ah init: answers, detection of extensions and the files of .ah/."""

import re
import sys
from collections.abc import Container, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..api.types import FileWrite, Finding, InitIn, InstallMode, Question
from ..config import current, machine
from ..config.edit import write_whole
from ..config.effective import Values
from ..config.project import Project, write_lock
from ..context.git import files, git
from ..context.masks import matching
from ..lib import yaml
from ..messages import msg
from ..refusal import INVALID, UNAVAILABLE, Refusal
from ..registry.calls import invoke
from ..registry.declarations import Extension, Module, Registry
from . import release
from .checks import preset_gates

_NONE = "none"
_GITIGNORE = "# agent-harness: the personal config stays out of git\nconfig.local.yaml\n"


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
            raise Refusal(INVALID, msg("answer_missing", key, key, "|".join(options) or msg("answer_value")))
        if options and value not in options:
            raise Refusal(INVALID, f"{key} {msg('must_be_one_of', ', '.join(options))}")
        return value

    @staticmethod
    def _prompt(text: str, options: Sequence[str], default: str | None) -> str | None:
        hint = f" ({', '.join(options)})" if options else ""
        print(f"{text}{hint}{f' [{default}]' if default is not None else ''}: ", end="", file=sys.stderr, flush=True)
        return sys.stdin.readline().strip() or None

    def refuse(self, unknown: Sequence[str]) -> None:
        if unknown:
            raise Refusal(INVALID, msg("question_unknown", unknown[0], ", ".join(sorted(self.used))))


def parse_answers(pairs: Sequence[str]) -> dict[str, str]:
    """Parses <question>=<answer> arguments."""
    answers = {}
    for pair in pairs:
        key, equals, value = pair.partition("=")
        if not equals or not key:
            raise Refusal(INVALID, msg("answer_form", pair))
        answers[key] = value
    return answers


def _host(origin: str) -> str:
    """Returns the host of a URL or of an scp-like address user@host:path."""
    return urlsplit(origin).hostname or origin.partition(":")[0].rpartition("@")[2]


def _detected(project: Project, registry: Registry, mode: InstallMode, origin: str,
              asked: Container[str]) -> Iterator[Extension]:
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
            if not origin:
                raise Refusal(INVALID, msg("origin_missing", module.id))
            raise Refusal(INVALID, msg("origin_no_extension", module.id, _host(origin) or origin,
                                       machine.kit()["schema"], module.id, " | ".join(registry.available(module))))
        yield from found[:module.limit]


def _from_presets(registry: Registry, mode: InstallMode, preset: str) -> Iterator[Extension]:
    """Returns extensions whose own presets list puts their gates into the preset."""
    for module in registry.release.modules.values():
        if module.works_in(mode):
            yield from (extension for extension in registry.available(module).values()
                        if preset in extension.data.get("presets", {}))


def _section(names: Sequence[str], module: Module) -> Any:
    return names[0] if module.single or (len(names) == 1 and not module.merges) else list(names)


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
                raise Refusal(UNAVAILABLE, f"{extension.id}: {result['cause']}" if result["status"] == "error" else
                              msg("action_no_result", extension.id, "init", result["status"]))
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


def _holds(file: Path, text: str) -> bool:
    try:
        return file.read_bytes() == text.encode()
    except (OSError, ValueError):
        return False


def _targets(project: Project, writes: Sequence[FileWrite]) -> list[tuple[Path, str]]:
    """Resolves files of modules; a path outside of the project and a file that is already there are refused."""
    found: dict[Path, str] = {}
    for item in writes:
        target = (project.workdir / item["path"]).resolve()
        if not target.is_relative_to(project.workdir.resolve()):
            raise Refusal(INVALID, msg("init_outside", item["path"]))
        # Такой же файл оставила прерванная установка: повтор пишет его снова.
        if target in found or target.exists() and not _holds(target, item["content"]):
            raise Refusal(INVALID, msg("init_file_exists", item["path"]))
        found[target] = item["content"]
    return list(found.items())


def _exclude(project: Project) -> None:
    if not project.is_local():
        project.exclude_file.parent.mkdir(parents=True, exist_ok=True)
        old = project.exclude_file.read_bytes() if project.exclude_file.exists() else b""
        gap = b"\n" if old and not old.endswith(b"\n") else b""
        project.exclude_file.write_bytes(old + gap + b".ah/\n")


def set_up(project: Project, registry: Registry, given: dict[str, str]) -> list[Finding]:
    """Asks the questions and writes .ah/; nothing is written before the last answer. Returns module findings."""
    kit = registry.release.dir
    checksum = release.checksum(kit)
    if not checksum:
        raise Refusal(UNAVAILABLE, msg("release_no_sum", kit.name, kit, "init"))
    findings: list[Finding] = []
    if not project.config_file.exists():
        mode, draft, writes, findings = _collect(project, registry, _Answers(given))
        text = yaml.dump(draft)
        config = current.load({project.config_file: text}, mode)
        # Нарушения своих слоев разработчика видит doctor, а в новом файле их быть не может: там бывает секрет.
        own = [problem for problem in config.violations if problem.startswith(f"{project.config_file}:")]
        for problem in (*config.problems, *own):
            raise Refusal(INVALID, problem)
        targets = [*_targets(project, writes), (project.config_file, text)]
        # Повтор прерванной установки узнает режим по этой записи, поэтому она появляется раньше конфига.
        if mode == "local":
            _exclude(project)
        for path, content in targets:
            write_whole(path, content)
    elif given:
        raise Refusal(INVALID, msg("init_done"))
    ignore = project.ah / ".gitignore"
    if not ignore.exists():
        ignore.write_text(_GITIGNORE, encoding="utf-8")
    write_lock(project, kit.name, checksum, machine.kit()["schema"])
    return findings


def _collect(project: Project, registry: Registry, answers: _Answers) \
        -> tuple[InstallMode, dict[str, Any], list[FileWrite], list[Finding]]:
    modules = registry.release.modules
    questions: Mapping[str, Any] = registry.release.core.data["commands"]["init"]["questions"]
    replies: dict[str, str] = {}
    chosen: list[Extension] = []
    for key, question in questions.items():
        replies[key] = answers.ask(key, question["text"], question.get("options", []), question.get("default"))
    asked = {name: module for name, module in modules.items() if "ask" in module.data}
    for name, module in asked.items():
        others = [] if module.data.get("required") else [_NONE]
        answer = answers.ask(name, module.data["ask"], [*registry.available(module), *others], next(iter(others), None))
        if answer != _NONE:
            chosen.append(registry.extension(module, answer))
    mode: InstallMode = "local" if replies["mode"] == "local" else "project"
    if mode == "project" and project.is_local():
        raise Refusal(INVALID, msg("init_mode_local", project.exclude_file))
    draft: dict[str, Any] = {"schema": machine.kit()["schema"], "language": replies["language"]}
    settings = _owner_settings(registry, answers)
    # Опечатка в имени вопроса видна до вызова кода модулей; ответы модулей названы <модуль>.<вопрос>.
    answers.refuse([key for key in answers.given
                    if key not in answers.used and key.partition(".")[0] not in modules])
    origin = (git(project.workdir, "remote", "get-url", "origin") or "").strip()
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
    labels = [label for name in names if modules[name].works_in(mode) for label in modules[name].data.get("labels", [])]
    checks = {gate: {"on": labels} if labels else {} for gate in preset_gates(owners).get(replies["preset"], {})}
    if checks:
        draft["checks"] = checks
    draft |= settings
    answers.refuse(sorted(answers.given.keys() - answers.used))
    return mode, draft, writes, findings


def _owner_settings(registry: Registry, answers: _Answers) -> dict[str, Any]:
    """Asks settings of owners of parts marked ask; returns the ones that differ from defaults."""
    found = Values()
    for owner in registry.owners({}).values():
        for key, setting in owner.data["config"].items():
            if setting.get("ask"):
                name, default = key.rpartition(".")[2], setting.get("default")
                value = answers.ask(f"{owner.id}.{name}", setting.get("description", name),
                                    default=None if default is None else str(default))
                if value != str(default):
                    found.put(tuple(key.split(".")), value, "project")
    return found.tree
