from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from installer.archive import archive
from installer.documents import json_text, markers
from installer.resources import INSTALLED_ABSENT, LOADER, LOCK, PROJECT, SETTINGS, sha256
from installer.resources import KIT_ENTRY, KIT_MANIFEST, payload_module, source_of
from installer.resources import msg as installer_msg
from installer.lock_install import archive_build, loader, record_path
from installer.verify import run_gate

from .context import KIT, catalog, msg

from .fixtures import (
    FORGE_ANSWERS,
    TOOL_ANSWERS,
    stack_answers,
    CI_PATHS,
    CILESS,
    DOTNET_FILES,
    EDITED,
    GITLAB_ANSWERS,
    GITLAB_CI,
    GITLAB_PIPELINES,
    IDENTITY,
    MATRIX_VALUES,
    NODE_FILES,
    SMOKE_ANSWERS,
)
from .prompt_checks import uncalled_prompts
from .terminal import ENTER, Dialog, dialog

# Выпуски с другой разметкой архива, с которых проект обновляется установщиком нового архива.
RELEASED: tuple[str, ...] = ()
SELF_TESTS = (("smoke_self_manifest", ["bash", ".harness/tests/manifest.sh"]),
              ("smoke_self_hooks", [sys.executable, ".harness/tests/hooks.py"]),
              ("smoke_self_review_plan", [sys.executable, ".harness/tests/review-plan.py"]),
              ("smoke_self_text_forms", [sys.executable, ".harness/tests/text-forms.py"]))

ENV = {**{key: value for key, value in os.environ.items() if key != "HARNESS_AGENT_RUN"
          and not key.startswith("HARNESS_TASK_")},
       **IDENTITY, "PYTHONIOENCODING": "utf-8"}


def pairs(answers) -> dict[str, str]:
    """Ответы сценария вида ключ=значение - таблицей, как их передают флаги --answer."""
    return dict(pair.split("=", 1) for pair in answers)


def matrix_cases(base: dict[str, str]) -> list[tuple[str, dict[str, str]]]:
    """Варианты матрицы по каталогу поверх базы: каждое расширение модуля, включение модуля без расширений и
    выключение модуля базы. Ответ варианта несет обязательные настройки и модули из requires, которых нет в базе."""
    modules = {**catalog()["modules"], "git": catalog()["git"]}

    def key(name: str) -> str:
        return name if name == "git" else f"modules.{name}"

    def chosen(name: str, value: str) -> bool:
        return base.get(key(name), "off") not in ("off", "") and (not value or value in base[key(name)].split(","))

    def answered(name: str, value: str) -> dict[str, str]:
        module, found = modules[name], {key(name): value}
        if value == "off":
            return found
        for prefix, settings in ((f"{key(name)}.settings", module.get("settings", {})),
                                 (f"{key(name)}.extensions.{value}.settings",
                                  module.get("extensions", {}).get(value, {}).get("settings", {}))):
            found |= {f"{prefix}.{key}": MATRIX_VALUES[key] for key, setting in settings.items()
                      if setting.get("required") or key in MATRIX_VALUES}
        for requirement in module.get("requires", []):
            if not any(chosen(*option.partition("/")[::2]) for option in requirement.split("|")):
                needed, _, extension = requirement.split("|")[0].partition("/")
                found = answered(needed, extension or next(iter(modules[needed].get("extensions", {})), "on")) | found
        return found

    cases = []
    for name, module in catalog()["modules"].items():
        values = [*module.get("extensions", {})] or ["on"]
        values += ["off"] if chosen(name, "") and "off" in module else []
        cases += [(f"{name}={value}", answered(name, value)) for value in values if not chosen(name, value)]
    return cases


def run(command: list[str], cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return run_gate(cwd, command, env={**ENV, **(env or {})})


def following(kit_folder: Path) -> str:
    """Следующий патч собранной версии: сценарий обновления не зависит от номера выпуска."""
    major, minor, patch = json.loads((kit_folder / KIT_MANIFEST).read_text(encoding="utf-8"))["version"].split(".")
    return f"{major}.{minor}.{int(patch) + 1}"


def variant(kit_folder: Path, out: Path, version: str, edit) -> Path:
    """Следующая версия комплекта для проверки обновления: тот же состав, правка одного файла."""
    folder = out / f"kit-{version}"
    shutil.copytree(kit_folder, folder)
    shipped = json.loads((folder / KIT_MANIFEST).read_text(encoding="utf-8"))
    target = folder / "payload" / EDITED
    target.write_text(edit(target.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    shipped["version"] = version
    (folder / KIT_MANIFEST).write_text(json_text(shipped), encoding="utf-8", newline="\n")
    return folder


def isolated(home: Path) -> dict[str, str]:
    """Свой HOME дочерних процессов: ссылки на все каталоги настоящего, а в .cache - на все, кроме версий
    комплекта, поэтому кеш комплекта у прогона свой, а инструменты и их кеши общие."""
    real = Path.home()
    (home / ".cache").mkdir(parents=True)
    for entry in real.iterdir():
        if entry.name != ".cache":
            (home / entry.name).symlink_to(entry)
    for entry in (real / ".cache").iterdir() if (real / ".cache").is_dir() else ():
        if not entry.name.startswith("agent-harness"):
            (home / ".cache" / entry.name).symlink_to(entry)
    return {"HOME": str(home), "USERPROFILE": str(home), "DOTNET_CLI_HOME": str(home / "dotnet-cli")}


def kit_cache() -> Path:
    return Path(ENV["HOME"]) / ".cache"


def dispatcher():
    return payload_module("harness_dispatch", ".harness/hooks/dispatch.py")


GLOSSARY_FILE = ".vale/styles/HumanizedText/Glossary.yml"
AGENT_HOOKS = (".claude/settings.json", ".cursor/hooks.json")
RULES_OFF = ("comment-layer",)
PROVISIONING = ".harness/kit/utils/provisioning/scripts/"
MODULE_FILES = (".vale.ini", ".vale", ".gitleaks.toml", PROVISIONING + "ensure-vale.sh", PROVISIONING + "ensure-gitleaks.sh")
CORE_FILES = (".harness/kit/hooks/comments-file.sh", *(f".agents/skills/{name}/SKILL.md"
                                                       for name in ("ah-code-simplifier", "ah-docs-text", "ah-code-docs", "ah-log-inventory")))
EXTRA_MODULES = ("prose", "secret-scan")


class Smoke:
    """Установка в пустой репозиторий без файлов источника и сценарии против нее: печатаются только отказы."""

    def __init__(self, kit_folder: Path, adapters: list[str], work: Path):
        self.kit, self.adapters, self.work = kit_folder, adapters, work
        self.installed = kit_folder
        self.repo = work / "project"
        self.problems: list[str] = []
        self.steps = self.failed = 0
        self.archives: dict[Path, Path] = {}
        self.owner_answers: dict[str, str] = {}

    def installer(self, kit: Path | None = None) -> list[str]:
        return [sys.executable, str((kit or self.kit) / KIT_ENTRY)]

    def harness(self, *args: str) -> list[str]:
        """Обслуживание установки идет установщиком архива установленной версии: в проекте его нет."""
        return self.installer(self.installed) + [*args, "--target", str(self.repo)]

    def answers(self) -> list[str]:
        """Ответы сценария: форма, стек и приложения фикстур, без них - бэкенд стека без адаптера."""
        return stack_answers(self.adapters) + list(FORGE_ANSWERS) + list(TOOL_ANSWERS) + list(SMOKE_ANSWERS)

    def configure(self, title: str, *answers: str, kit: Path | None = None) -> bool:
        """Установка, как у владельца: ответы сценария флагами --answer, затем ah init в терминале с ответом по
        умолчанию на каждый вопрос."""
        self.seed(pairs(answers))
        return self.answered(title, self.init(kit))

    def terminal(self, command: list[str], env: dict[str, str] | None = None, keys: dict | None = None) -> Dialog:
        return dialog(command, self.repo, {**ENV, **(env or {})}, keys)

    def init(self, kit: Path | None = None, keys: dict | None = None) -> Dialog:
        """ah init архивом сборки в терминале."""
        kit = kit or self.kit
        return self.terminal(self.installer(kit) + ["init", "--archive", str(self.archive_of(kit)), "--target", str(self.repo),
                                                    *self.flags()], keys=keys)

    def flags(self) -> list[str]:
        return [f"--answer={key}={value}" for key, value in self.owner_answers.items()]

    def change(self, kit: Path | None = None) -> Dialog:
        return self.terminal(self.installer(kit or self.kit) + ["change", "--target", str(self.repo), *self.flags()])

    def answered(self, title: str, done: Dialog, code: int = 0, reason: str = "") -> bool:
        passed = done.code == code and reason in done.output
        self.check(title, passed)
        if not passed:
            print(done.output[-4000:], flush=True)
        return passed

    def apply(self, kit: Path | None = None) -> list[str]:
        """Установка идет архивом сборки, как у владельца: lock.json закрепляет его tree."""
        kit = kit or self.kit
        return self.installer(kit) + ["apply", "--target", str(self.repo), "--archive", str(self.archive_of(kit))]

    def archive_of(self, kit: Path) -> Path:
        if kit not in self.archives:
            self.archives[kit] = self.built(kit, str(len(self.archives)))
        return self.archives[kit]

    def upgrade(self, title: str, kit: Path, reason: str = "") -> bool:
        """Обновление: дальше verify и status идут установщиком новой версии."""
        passed = self.expect(title, self.apply(kit), reason=reason)
        if passed:
            self.installed = kit
        return passed

    def expect(self, title: str, command: list[str], code: int = 0, cwd: Path | None = None, reason: str = "",
               env: dict[str, str] | None = None) -> bool:
        """Отказ засчитывается, только если вывод называет ожидаемую причину: иначе отказал бы не тот гейт."""
        done = run(command, cwd or self.repo, env)
        passed = (done.returncode == code if code >= 0 else done.returncode != 0) and reason in done.stdout + done.stderr
        self.steps += 1
        if not passed:
            self.failed += 1
            print("  FAIL  " + title, flush=True)
            self.problems.append(msg("kit_smoke_failed", title, done.returncode))
            print(done.stdout + done.stderr, flush=True)
        return passed

    def check(self, title: str, condition: bool) -> None:
        self.steps += 1
        if not condition:
            self.failed += 1
            print("  FAIL  " + title, flush=True)
            self.problems.append(msg("kit_smoke_failed", title, "-"))

    def settled(self, shape: str) -> None:
        """Повторный apply установленного дерева не меняет ни файлов, ни их прав и индекса."""
        def state() -> tuple[dict[str, str], str]:
            return self.snapshot(), run(["git", "status", "--porcelain"], self.repo).stdout

        tree = state()
        self.expect(msg("smoke_apply_again"), self.apply(self.installed))
        self.check(msg("smoke_idempotent", shape), state() == tree)

    def commit(self, message: str) -> None:
        listed = run(["git", "ls-files", "-z", "--others", "--modified", "--deleted", "--exclude-standard"], self.repo)
        paths = sorted({path for path in listed.stdout.split("\0") if path})
        if paths:
            run(["git", "add", "--", *paths], self.repo)
        run(["git", "commit", "-qm", message, "--allow-empty"], self.repo)

    def clean(self) -> bool:
        return not run(["git", "status", "--porcelain"], self.repo).stdout.strip()

    def write(self, path: str, text: str) -> None:
        (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / path).write_text(text, encoding="utf-8", newline="\n")

    def write_json(self, path: str, data: dict) -> None:
        self.write(path, json_text(data))

    def read_json(self, path: str) -> dict:
        return json.loads(self.read(path))

    def plant(self, violation: str, path: str) -> None:
        """Заведомое нарушение лежит фикстурой: сценарий кладет его в дерево и ждет отказа гейта."""
        self.write(path, (KIT / "tools" / "fixtures" / "violations" / violation).read_text(encoding="utf-8"))

    def read(self, path: str) -> str:
        return (self.repo / path).read_text(encoding="utf-8")

    def restore(self) -> None:
        run(["git", "reset", "-q", "--hard"], self.repo)
        run(["git", "clean", "-fdq", "-e", "node_modules", "-e", "bin", "-e", "obj"], self.repo)
        if (self.repo / LOADER).is_file() and (self.repo / LOCK).is_file():
            run([sys.executable, str(self.repo / LOADER), "install"], self.repo)

    def bootstrap(self, remote: str = "https://github.com/example/smoke.git") -> None:
        self.repo.mkdir(parents=True)
        run(["git", "init", "-q", "-b", "develop"], self.repo)
        run(["git", "remote", "add", "origin", remote], self.repo)
        self.write("README.md", "# smoke\n")
        for adapter in self.adapters:
            shutil.copytree(KIT / "tools" / "fixtures" / adapter, self.repo, dirs_exist_ok=True)
        self.commit("chore: начальное дерево проекта")
        self.base = run(["git", "rev-parse", "HEAD"], self.repo).stdout.strip()
        run(["git", "update-ref", "refs/remotes/origin/develop", self.base], self.repo)

    def install(self) -> bool:
        """Установка в проект без нарушений не выключает гейтов, а verify с гейтами и пробами проходит."""
        self.bootstrap()
        self.seed(pairs(self.answers()))
        if not self.answered(msg("smoke_configure"), self.init()):
            return False
        files = json.loads((self.kit / KIT_MANIFEST).read_text(encoding="utf-8"))["files"]
        rules = [path for path, meta in files.items() if path.startswith(".agents/rules/ah-") and meta.get("module") == "core"]
        excluded = (self.repo / ".git/info/exclude").read_text(encoding="utf-8").splitlines()
        tracked = run(["git", "ls-files", "--cached", "--", ".agents/rules"], self.repo).stdout.splitlines()
        forms = (".harness/kit/templates/change/request.md", ".harness/kit/templates/issue/request.md")
        visible = run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], self.repo).stdout.splitlines()
        platform = (".github/pull_request_template.md", ".github/ISSUE_TEMPLATE.md", ".gitlab/merge_request_templates/")
        self.check(msg("smoke_forms_untracked"), all((self.repo / path).is_file() and path not in visible for path in forms)
                   and not any(path.startswith((*platform, ".harness/templates/", ".harness/kit/templates/")) for path in visible))
        self.check(msg("smoke_forms_read"), self.drafted("ChangeBody"))
        message = self.work / "commit-message.txt"
        render = [sys.executable, ".harness/kit/scripts/text_templates.py", "render", "commit/message",
                  "--set", "CommitSubject=chore: установка комплекта", "--out", str(message), "--set"]
        self.expect(msg("smoke_commit_render_refused"), render + ["CommitBody=" + " ".join(["слово"] * 101)], -1)
        self.check(msg("smoke_commit_render_unwritten"), not message.exists())
        self.expect(msg("smoke_commit_render"), render + ["CommitBody=установка комплекта"])
        self.check(msg("smoke_commit_render_written"), message.is_file())
        refused = run([sys.executable, ".harness/kit/scripts/text_templates.py", "render", "change/description",
                       "--set", "FirstUnknown=1", "--set", "SecondUnknown=2"], self.repo)
        self.check(msg("smoke_render_all_problems"), refused.returncode != 0
                   and all(name in refused.stdout + refused.stderr for name in ("FirstUnknown", "SecondUnknown")))
        self.check(msg("smoke_rules_untracked"), bool(rules) and all((self.repo / path).is_file() and "/" + path in excluded
                                                                     and path not in tracked for path in rules))
        self.commit("chore: установка комплекта")
        self.expect(msg("smoke_stage_gates"), self.apply() + ["--stage-gates"], reason="check-all.py --stage")
        project = self.read_json(PROJECT)
        self.check(msg("smoke_stage_clean"), not any(entry.get("enabled") is False for entry in project.get("rules", {}).values()))
        self.commit("chore: гейты на коде проекта")
        self.installed_head = run(["git", "rev-parse", "HEAD"], self.repo).stdout.strip()
        return self.expect(msg("smoke_verify"), self.harness("verify"))

    def gates(self) -> None:
        """Повторный apply ничего не меняет, гейты установленного проекта зеленые, а самопроверки слоя платформы
        проходят в установленном дереве."""
        self.settled("gates")
        self.expect(msg("smoke_check_all"), [sys.executable, ".harness/kit/scripts/check/check-all.py", "--base", self.base])
        self.expect(msg("smoke_kit_anchors"), [sys.executable, ".harness/kit/scripts/check/check-docs.py", "--anchors", "--kit-files"])
        where = [sys.executable, "-c", "import sys; from pathlib import Path; sys.path.insert(0, '.harness/kit/lib'); "
                                       "import agent_hook; print(agent_hook.sessions_dir(Path(sys.argv[1])))"]
        copy = self.work / "sessions-copy"
        run(["git", "worktree", "add", "-q", "-b", "smoke-sessions", str(copy)], self.repo)
        folders = {run(where + [str(tree)], self.repo).stdout.strip() for tree in (self.repo, copy)}
        kept = Path(next(iter(folders))) / "smoke-kept.txt"
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text("kept\n", encoding="utf-8")
        trimmed = self.read_json(PROJECT)
        del trimmed["modules"]["agents"]["settings"]["rounds"], trimmed["rules"]["pr-size"]["settings"]["lines"]
        trimmed["rules"]["pr-size"]["settings"]["files"] = 77
        self.write_json(PROJECT, trimmed)
        self.expect(msg("smoke_sessions_reinstall"), self.apply())
        refilled = self.read_json(PROJECT)
        self.check(msg("smoke_defaults_refilled"), "rounds" in refilled["modules"]["agents"]["settings"]
                   and "lines" in refilled["rules"]["pr-size"]["settings"] and refilled["rules"]["pr-size"]["settings"]["files"] == 77)
        run(["git", "checkout", "-q", "--", PROJECT], self.repo)
        self.check(msg("smoke_sessions_shared"), len(folders) == 1 and kept.is_file() and not kept.is_relative_to(self.repo)
                   and "/sessions/" in kept.as_posix())
        lock = self.read_json(LOCK)["kit"]
        allowed = f"~/.cache/{lock['name']}-{lock['version']}/sessions"
        self.check(msg("smoke_sessions_allowed"), all(allowed in self.read(path) for path in
                                                      (".claude/settings.json", ".cursor/cli.json", ".codex/config.toml")))
        run(["git", "worktree", "remove", "--force", str(copy)], self.repo)
        run(["git", "branch", "-q", "-D", "smoke-sessions"], self.repo)
        tracked = run(["git", "ls-files", "--", ".harness"], self.repo).stdout.split()
        self.check(msg("smoke_reference_local"), (self.repo / ".harness/kit/reference/gates.md").is_file()
                   and not any(path.startswith(".harness/kit/") for path in tracked)
                   and "](reference/" in self.read(".harness/kit/process.md"))
        saved = (self.repo / PROJECT).read_text(encoding="utf-8")
        limited = self.read_json(PROJECT)
        limited.setdefault("rules", {})["pr-size"] = {"enabled": True, "settings": {"files": 1, "lines": 1}}
        limited["docs"]["features"] = "docs/absent-features"
        self.write_json(PROJECT, limited)
        self.expect(msg("smoke_symbols_scope_empty"), [sys.executable, ".harness/kit/scripts/check/check-doc-symbols.py"])
        self.expect(msg("smoke_assume_empty"), [sys.executable, ".harness/kit/scripts/pipeline/pipeline-run.py", "next", "change",
                                                "--assume", " "], -1, reason="--assume")
        self.expect(msg("smoke_pr_size_over"), [sys.executable, ".harness/kit/scripts/check/check-pr-size.py", "--base", self.base],
                    1, reason=".harness/kit/process.md#3-pull-requests")
        (self.repo / PROJECT).write_text(saved, encoding="utf-8")
        listed = run([sys.executable, ".harness/kit/scripts/check/check-pr-size.py", "--files", "--base", self.base],
                     self.repo).stdout.splitlines()
        self.check(msg("smoke_pr_size_files"), "docs/README.md" in listed and LOCK not in listed
                   and not any(path.startswith(".harness/hooks/") for path in listed))
        uncalled = uncalled_prompts(self.repo, run)
        self.problems += uncalled
        self.check(msg("smoke_prompts_called"), not uncalled)
        shutil.copytree(KIT / "tests" / "platform", self.repo / ".harness" / "tests", dirs_exist_ok=True)
        for key, command in SELF_TESTS:
            self.expect(msg(key), command)
        self.restore()

    def interpreter(self) -> None:
        """Обертка Python находит интерпретатор сама: python3 на POSIX, на Windows - py -3, а без лаунчера первый
        python из PATH вне WindowsApps."""
        stubs = self.work / "python-stubs"
        for folder, name in (("launcher", "py"), ("WindowsApps", "python"), ("installed", "python")):
            (stubs / folder).mkdir(parents=True, exist_ok=True)
            (stubs / folder / name).write_text(f'#!/bin/sh\necho "{folder} $*"\n', encoding="utf-8")
            (stubs / folder / name).chmod(0o755)
        system = os.path.dirname(shutil.which("bash"))
        probe = ". .harness/kit/lib/python.sh && harness_python -c pass"
        cases = (("posix", {}, sys.executable.rsplit("/", 1)[0], "", 0),
                 ("windows-py", {"OS": "Windows_NT"}, f"{stubs / 'launcher'}{os.pathsep}{system}", "launcher -3 -c pass", 0),
                 ("windows-path", {"OS": "Windows_NT"},
                  f"{stubs / 'WindowsApps'}{os.pathsep}{stubs / 'installed'}{os.pathsep}{system}", "installed -c pass", 0))
        for name, env, path, said, code in cases:
            self.expect(msg("smoke_python_search", name), ["bash", "-c", probe], code, reason=said,
                        env={**env, "PATH": f"{path}{os.pathsep}{system}"})

    def refusals(self) -> None:
        """Каждый класс гейта отказывает на заведомом нарушении и называет его."""
        check = ".harness/kit/scripts/check/"
        self.write(".agents/skills/demo/SKILL.md", "token = ghp_" + "Zx8Kq2Lm4Np6Rs8Tv0Wy2Ab4Cd6Ef8Gh0Ij2\n")
        self.expect(msg("smoke_skill_secret"), [sys.executable, check + "check-all.py", "--base", self.base, "--tree"],
                    1, reason="FAIL secret-scan")
        self.restore()
        self.write("scripts/smoke/messages.env", "MSG_smoke_dash='Строка — с тире'\n")
        self.expect(msg("smoke_prose_registry"), [sys.executable, check + "vale-lint.py", "--files", "scripts/smoke/messages.env"],
                    -1, reason="smoke_dash")
        self.restore()
        self.write("docs/broken.md", "# Ссылка\n\n[Битая](gone.md).\n")
        run(["git", "add", "--", "docs/broken.md"], self.repo)
        self.expect(msg("smoke_broken_link"), [sys.executable, check + "check-docs.py", "--anchors"], -1, reason="gone.md")
        self.restore()
        self.write("docs/kit-link.md", "# Ссылка\n\n[Правила](../.harness/kit/AGENTS.md).\n")
        run(["git", "add", "--", "docs/kit-link.md"], self.repo)
        self.expect(msg("smoke_kit_link"), [sys.executable, check + "check-docs.py", "--anchors"], -1, reason="docs/kit-link.md")
        self.restore()
        self.write("tools/labels.ts", 'export const label = "Общий";\n')
        run(["git", "add", "--", "tools/labels.ts"], self.repo)
        self.expect(msg("smoke_registry_literal"), [sys.executable, check + "check-text-registry.py"], -1, reason="tools/labels.ts")
        self.restore()
        workflow = ".github/workflows/check.yml"
        self.write(workflow, self.read(workflow) + "# smoke-managed-edit\n")
        self.expect(msg("smoke_managed_gate"), [sys.executable, check + "check-harness-files.py"], -1, reason=workflow)
        self.restore()
        rule = self.repo / ".agents/rules/ah-text.md"
        text = rule.read_bytes()
        rule.write_bytes(text + b"\n# smoke-lock-edit\n")
        self.expect(msg("smoke_lock_extend"), [sys.executable, check + "check-harness-files.py"], -1, reason=".agents/rules/text.md")
        rule.write_bytes(text)
        variant = ".harness/kit/prompts/steps/develop/claim/claim.md"
        claim = self.read(variant)
        (self.repo / variant).unlink()
        self.expect(msg("smoke_variant_missing"), [sys.executable, check + "check-pipeline.py"], -1, reason=variant)
        self.write(variant, claim)
        self.write(".agents/rules/legacy.mdc", "# smoke\n")
        self.expect(msg("smoke_cursor_agents_rule"), [sys.executable, check + "check-agent-files.py"], -1,
                    reason=".agents/rules/legacy.mdc")
        self.restore()
        manifest = self.read_json(PROJECT)
        manifest["rules"] = {"adr-reference": {"enabled": "false"}}
        self.write_json(PROJECT, manifest)
        self.expect(msg("smoke_silent_disable"), self.harness("verify", "--no-gates"), -1, reason="adr-reference")
        self.restore()
        payload = json.dumps({"tool_name": "Read", "tool_input": {"file_path": SETTINGS}})
        done = run(["bash", "-c", f"printf '%s' '{payload}' | .harness/hooks/python.cmd .harness/hooks/dispatch.py agent-gate claude tool"],
                   self.repo)
        self.check(msg("smoke_settings_denied"), done.returncode == 2 and dispatcher().MSG_settings_read in done.stderr)
        self.write("smoke.cs", "class Smoke \n{\n}\n")
        self.commit("chore: пробел в конце строки")
        self.expect(msg("smoke_push_blank"), ["bash", "-c", "bash .harness/kit/githooks/run/pre-push origin url </dev/null"], -1,
                    reason="trailing whitespace")
        run(["git", "reset", "-q", "--hard", "HEAD~1"], self.repo)

    def drafted(self, name: str) -> bool:
        done = run([sys.executable, ".harness/kit/scripts/text_templates.py", "form", name], self.repo)
        draft = Path(done.stdout.strip())
        return done.returncode == 0 and draft.is_file() and "<!-- fill -->" in draft.read_text(encoding="utf-8") \
            and "/sessions/" in draft.as_posix() and not draft.is_relative_to(self.repo)

    def templated(self) -> None:
        """Шаблон проекта заменяет шаблон комплекта в собранном тексте, а шаблон не из списка или с переменной, которой
        комплект ему не дает, verify отклоняет."""
        folder = ".harness/project/templates/"
        templates = [sys.executable, ".harness/kit/scripts/text_templates.py"]
        form, body, text = (self.work / name for name in ("form.md", "body.md", "description.md"))
        self.write(folder + "change/request.md", "## Суть\n\n<!-- fill -->\n")
        self.expect(msg("smoke_project_form"), templates + ["form", "ChangeBody", "--out", str(form)])
        body.write_text(form.read_text(encoding="utf-8").replace("<!-- fill -->", "Суть изменения"), encoding="utf-8")
        self.expect(msg("smoke_project_description"), templates + ["render", "change/description", "--set-file",
                                                                   f"ChangeBody={body}", "--out", str(text)])
        self.check(msg("smoke_project_description_form"), text.is_file() and "## Суть" in text.read_text(encoding="utf-8"))
        self.restore()
        self.write(folder + "comment/note.md", "${AgentReply}\n")
        self.expect(msg("smoke_project_template_path"), self.harness("verify", "--no-probes"), -1, reason=folder + "comment/note.md")
        self.restore()
        self.write(folder + "commit/message.md", "${CommitSubject}\n\n${AgentReply}\n")
        self.expect(msg("smoke_project_template_variable"), self.harness("verify", "--no-probes"), -1, reason="AgentReply")
        self.restore()

    def update(self) -> None:
        """Обновление до следующей версии ставит ее файлы, а повторный apply ничего не меняет."""
        version = following(self.kit)
        newer = variant(self.kit, self.work, version, lambda text: text + "\nsmoke-kit-line\n")
        self.upgrade(msg("smoke_update"), newer)
        self.check(msg("smoke_update_kit_version"), self.read(EDITED) == (newer / "payload" / EDITED).read_text(encoding="utf-8"))
        self.commit(f"chore: установка комплекта {version}")
        self.settled("update")

    def from_release(self, tag: str) -> None:
        """Проект, поставленный выпуском tag, обновляет установщик собранного архива командой upgrade --target, а
        не загрузчик проекта: установщик прежней версии разметку нового архива не знает. После обновления verify
        без ошибок, а повторный apply ничего не меняет. Дальше загрузчик проекта передает upgrade установщику
        архива другой сборки: его метка в выводе и дерево архива в lock."""
        source, out, before = self.work / "source", self.work / "released", self.work / "before"
        source.mkdir(parents=True)
        exported = subprocess.run(["git", "archive", "--format=tar", tag], cwd=KIT, capture_output=True, check=False)
        if exported.returncode == 0:
            with tarfile.open(fileobj=io.BytesIO(exported.stdout)) as tar:
                tar.extractall(source, filter="data")
            run(["git", "init", "-q"], source)
            run(["git", "add", "-A"], source)
            run(["git", "commit", "-qm", tag], source)
            run([sys.executable, "tools/kit.py", "build", "--out", str(out)], source)
        old = next((path for path in out.iterdir() if path.is_dir()), None) if out.is_dir() else None
        script = ("import sys; from pathlib import Path; sys.path.insert(0, '.'); from tools.kit_support import smoke; "
                  "scenario = smoke.Smoke(Path(sys.argv[1]), [], Path(sys.argv[2])); "
                  "scenario.bootstrap(); sys.exit(0 if scenario.configure('init', *scenario.answers()) else 1)")
        installed = run([sys.executable, "-c", script, str(old), str(before)], source) if old else None
        self.check(msg("smoke_released_installed", tag), bool(installed) and installed.returncode == 0)
        if not installed or installed.returncode:
            print(exported.stderr.decode("utf-8", "replace") + (installed.stdout + installed.stderr if installed else ""), flush=True)
            return
        self.repo = before / "project"
        self.commit(f"chore: harness {tag}")
        newer = variant(self.kit, self.work, following(self.kit), lambda text: text)
        upgrade = [*self.installer(newer), "upgrade", "--target", str(self.repo), "--new-archive", str(self.archive_of(newer))]
        if not self.expect(msg("smoke_released_upgrade", tag), upgrade):
            return
        self.installed = newer
        self.expect(msg("smoke_released_verify", tag), self.harness("verify", "--no-gates"))
        self.commit(f"chore: обновление harness с {tag}")
        self.expect(msg("smoke_apply_again"), self.apply(newer))
        self.check(msg("smoke_released_settled", tag), self.clean())
        marked = variant(newer, self.work / "marked", following(self.kit), lambda text: text)
        entry = marked / KIT_ENTRY
        entry.write_text(entry.read_text(encoding="utf-8").replace("\nimport sys\n", "\nimport sys\nif sys.argv[1:2] == ['upgrade']:\n    print('smoke-handed')\n", 1),
                         encoding="utf-8", newline="\n")
        handed = run([sys.executable, str(self.repo / LOADER), "upgrade", "--new-archive", str(self.archive_of(marked))], self.repo)
        self.check(msg("smoke_released_handed", tag), handed.returncode == 0 and "smoke-handed" in handed.stdout
                   and self.read_json(LOCK)["kit"]["tree"] == archive_build(self.archive_of(marked))[2])

    def node(self) -> None:
        """Граница слоев ESLint отказывает на импорте из домена, а гейт адаптера - на конфиге без слоев."""
        config_path = "apps/web/eslint.config.js"
        self.plant("leak.ts", "apps/web/src/domain/leak.ts")
        self.expect(msg("smoke_node_boundary"), ["npm", "run", "check"], -1, self.repo / "apps/web", "no-restricted-imports")
        self.restore()
        self.write(config_path, self.read(config_path).replace("...layerBoundaries(", "...((_) => [])("))
        self.expect(msg("smoke_node_wiring"), [sys.executable, ".harness/kit/scripts/check/check-node-adapter.py"], -1,
                    reason="layerBoundaries")
        self.restore()

    def dotnet(self) -> None:
        """Журнал SARIF блока комплекта ловит предупреждение компилятора, а гейт целостности диагностики - ослабление
        severity в блоке комплекта."""
        apps = [app for app in self.read_json(PROJECT)["apps"] if app["stack"] == "dotnet"]
        self.check(msg("smoke_dotnet_architecture_off"), bool(apps) and all(app["entries"].get("architecture") == {"enabled": False}
                                                                           for app in apps))
        self.plant("Unused.cs", "src/Modules/Sample/Sample.Domain/Shared/Services/Unused.cs")
        run(["dotnet", "build", "Sample.slnx", "-c", "Release"], self.repo / "src")
        self.expect(msg("smoke_dotnet_diagnostics"), [sys.executable, ".harness/kit/scripts/check/check-build-diagnostics.py",
                                                       "--configuration", "Release", "--solution", "src/Sample.slnx"], -1, reason="CS0168")
        self.restore()
        end = markers(".editorconfig", "dotnet")[1]
        text = self.read("src/.editorconfig")
        stop = text.index(end)
        self.write("src/.editorconfig", text[:stop] + "dotnet_diagnostic.CA1000.severity = none\n" + text[stop:])
        self.expect(msg("smoke_kit_weakening"), [sys.executable, ".harness/kit/scripts/check/check-diagnostic-integrity.py",
                                                 "--base", self.installed_head], -1, reason="CA1000")
        self.restore()
        seed = "src/.csharpierignore"
        placed = (self.repo / seed).is_file()
        project = self.read_json(PROJECT)
        for app in project["apps"]:
            if app["stack"] == "dotnet":
                app["entries"]["format"] = {**app["entries"].get("format", {}), "enabled": False}
        self.write_json(PROJECT, project)
        self.expect(msg("smoke_dotnet_format_off"), self.apply())
        self.check(msg("smoke_seed_kept"), placed and (self.repo / seed).is_file())
        self.restore()

    def gitlab_jira(self) -> None:
        """Код и CI в GitLab, задачи в Jira: файлы GitHub не ставятся, verify проходит, повторный apply ничего не
        меняет, а самопроверки адаптеров GitLab и Jira проходят в установленном дереве."""
        self.bootstrap("git@gitlab.example.com:acme/platform/smoke.git")
        answers = (SMOKE_ANSWERS[0], "git=gitlab",
                   "git.extensions.gitlab.settings.project=acme/platform/smoke",
                   "git.extensions.gitlab.settings.url=https://gitlab.example.com", "modules.tracker=jira",
                   "modules.tracker.extensions.jira.settings.url=https://example.atlassian.net",
                   "modules.tracker.extensions.jira.settings.projects=PROJ", *GITLAB_ANSWERS)
        if not self.configure(msg("smoke_gitlab_configure"), *answers):
            return
        include = self.read(".gitlab-ci.yml")
        self.check(msg("smoke_gitlab_files"), (self.repo / GITLAB_CI).is_file()
                   and not (self.repo / ".github" / "workflows").exists()
                   and all(f"local: .gitlab/ci/{name}.yml" in include for name in GITLAB_PIPELINES))
        form = ".harness/kit/templates/issue/request.md"
        tracked = run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], self.repo).stdout.splitlines()
        self.check(msg("smoke_jira_form"), (self.repo / form).is_file() and form not in tracked
                   and not (self.repo / ".harness/issue-template.md").exists())
        self.check(msg("smoke_jira_form_read"), self.drafted("IssueText"))
        self.commit("chore: установка комплекта")
        self.expect(msg("smoke_gitlab_verify"), self.harness("verify"))
        command = self.read(".harness/kit/prompts/session/command.md")
        self.check(msg("smoke_command_foreground"), "timeout_ms" in command and "фоновой задачей" not in command)
        self.titled()
        doctor = run(self.harness("doctor"), self.repo, {"CI": ""}).stdout.splitlines()
        fake = self.work / "versions"
        fake.mkdir()
        levels_of = {}
        for version in ("99.0.0", "0.0.1"):
            (fake / "claude").write_text(f"#!/bin/sh\necho '{version} (Claude Code)'\n", encoding="utf-8")
            (fake / "claude").chmod(0o755)
            lines = run(self.harness("doctor"), self.repo, {"CI": "", "PATH": f"{fake}{os.pathsep}{ENV['PATH']}"}).stdout.splitlines()
            levels_of[version] = next((words[0] for words in map(str.split, lines) if words[1:2] == ["claude"]), "")
        self.check(msg("smoke_doctor_newer"), levels_of == {"99.0.0": "ok", "0.0.1": "warning"})
        levels = {words[1]: words[0] for words in map(str.split, doctor) if words[1:2] in (["JIRA_TOKEN"], ["GITLAB_TOKEN"])}
        self.check(msg("smoke_tracker_token_optional"), levels == {"JIRA_TOKEN": "warning", "GITLAB_TOKEN": "error"})
        read = run([sys.executable, ".harness/kit/lib/tracker.py", "issue", "PROJ-1"], self.repo, {"CI": ""})
        said = read.stderr.strip().splitlines()
        self.check(msg("smoke_tracker_unreadable"), read.returncode == 0 and len(said) == 1
                   and said[0].startswith("задачу PROJ-1 не прочитать (") and said[0].endswith("опишите постановку словами"))
        self.token_source()
        self.settled("gitlab+jira")
        shutil.copytree(KIT / "tests" / "platform", self.repo / ".harness" / "tests", dirs_exist_ok=True)
        self.expect(msg("smoke_gitlab_change"), [sys.executable, ".harness/tests/gitlab-change.py"])

    def linted(self, tool: str, title: str) -> str:
        payload = json.dumps({"tool_name": "mcp__gitlab__" + tool, "tool_input": {"title": title}}, ensure_ascii=False)
        done = run(["bash", "-c", f"printf '%s' '{payload}' | {sys.executable} .harness/kit/hooks/forge-text-lint.py"], self.repo)
        return done.stdout.strip() if done.returncode == 0 else "-"

    def titled(self) -> None:
        """Заголовок коммита и задачи сверяется с шаблоном проекта: ключ задачи ветки обязателен, если шаблон его
        берет, а задача без префикса шаблона отклоняется."""
        folder = ".harness/project/templates/"
        self.write(folder + "commit/title.md", "${IssueKey} ${Type}(${Scope}): ${Summary}\n")
        self.write(folder + "issue/title.md", "[${Type}] ${Summary}\n")
        run(["git", "switch", "-qc", "feat/PROJ-1-smoke"], self.repo)
        templates = [sys.executable, ".harness/kit/scripts/text_templates.py", "render"]
        message, title = self.work / "titled-message.txt", self.work / "titled-title.txt"
        self.expect(msg("smoke_title_render"), templates + ["commit/title", "--set", "Type=feat", "--set", "Scope=pms",
                                                            "--set", "Summary=проверка", "--out", str(title)])
        self.check(msg("smoke_title_issue_key"), title.is_file() and title.read_text(encoding="utf-8").startswith("PROJ-1 feat(pms)"))
        printed = run(templates + ["commit/title", "--set", "Type=feat", "--set", "Summary=проверка"], self.repo).stdout.strip()
        self.check(msg("smoke_title_printed"), printed == "PROJ-1 feat: проверка")
        for subject, code in (("PROJ-1 feat(pms): проверка", 0), ("feat: проверка", -1)):
            render = templates + ["commit/message", "--set", f"CommitSubject={subject}", "--set", "CommitBody=", "--out", str(message)]
            self.expect(msg("smoke_title_message", subject), render, code)
            message.write_text(subject + "\n", encoding="utf-8")
            self.expect(msg("smoke_title_format", subject), ["bash", ".harness/kit/scripts/check/commit-format.sh", str(message)], code)
            said = self.linted("update_merge_request", subject)
            self.check(msg("smoke_title_lint", subject), not said if code == 0 else "commit/title" in said)
        self.check(msg("smoke_issue_title", "[feat] проверка"), not self.linted("create_issue", "[feat] проверка"))
        self.check(msg("smoke_issue_title_bare"), "issue/title" in self.linted("create_issue", "проверка"))
        run(["git", "switch", "-q", "-"], self.repo)
        self.write(folder + "branch/name.md", "${IssueKey}_${Slug}\n")
        tracker = [sys.executable, ".harness/kit/lib/tracker.py"]
        probe = run(tracker + ["probe-branch"], self.repo).stdout.strip()
        parsed = run(tracker + ["branch-issue", "PROJ-7_smoke-branch"], self.repo).stdout.strip()
        named = run(templates + ["branch/name", "--set", "Type=feat", "--set", "IssueKey=PROJ-7", "--set", "Slug=smoke-branch",
                                 "--out", str(title)], self.repo)
        created = title.read_text(encoding="utf-8").strip() if named.returncode == 0 else ""
        run(["git", "switch", "-qc", "PROJ-7_smoke-branch"], self.repo)
        self.expect(msg("smoke_branch_title"), templates + ["commit/title", "--set", "Type=feat", "--set", "Summary=ветка",
                                                            "--out", str(title)])
        self.check(msg("smoke_branch_template"), probe == "PROJ-1_probe" and parsed == "PROJ-7" and created == "PROJ-7_smoke-branch"
                   and title.read_text(encoding="utf-8").startswith("PROJ-7 feat"))
        run(["git", "switch", "-q", "-"], self.repo)
        self.restore()

    def token_source(self) -> None:
        """Токен площадки локально берется только из .harness/settings.env, а в CI - только из переменной окружения."""
        read = [sys.executable, "-c", "import sys; sys.path.insert(0, '.harness/kit/lib'); import manifest; "
                                      "print(manifest.environ('GITLAB_TOKEN') or '-')"]
        settings = self.repo / SETTINGS
        kept = settings.read_text(encoding="utf-8")
        settings.write_text(kept + "GITLAB_TOKEN=from-settings\n", encoding="utf-8")
        copy = self.work / "settings-copy"
        run(["git", "worktree", "add", "-q", "--detach", str(copy)], self.repo)
        lib = str(self.repo / ".harness/kit/lib")
        seen = run([sys.executable, "-c", f"import sys; sys.path.insert(0, {lib!r}); import manifest; "
                                          f"manifest.set_root({str(copy)!r}); print(manifest.environ('GITLAB_TOKEN') or '-')"],
                   copy, {"GITLAB_TOKEN": "", "CI": ""}).stdout.strip()
        run(["git", "worktree", "remove", "--force", str(copy)], self.repo)
        self.check(msg("smoke_settings_main_clone"), seen == "from-settings" and not (copy / SETTINGS).exists())
        for name, env, said in (("local", {"GITLAB_TOKEN": "from-os", "CI": ""}, "from-settings"),
                                ("ci", {"GITLAB_TOKEN": "from-os", "CI": "true"}, "from-os")):
            done = run(read, self.repo, env)
            self.check(msg("smoke_token_source", name), done.stdout.strip() == said)
        settings.write_text(kept, encoding="utf-8")

    def stacked(self, stack: str, absent: tuple[str, ...]) -> None:
        """Проект одного стека: адаптер и гейты другого стека не ставятся, verify проходит, повторный apply ничего
        не меняет."""
        self.bootstrap()
        agents = "cursor" if stack == "node" else "claude-code,codex"
        if not self.configure(msg("smoke_stack_configure", stack), "modules.agents=" + agents, *stack_answers(self.adapters),
                              *FORGE_ANSWERS, *TOOL_ANSWERS):
            return
        if stack == "node":
            analyze = next(app for app in self.read_json(PROJECT)["apps"] if app["id"] == "web")["entries"]["analyze"]
            self.check(msg("smoke_node_build"), analyze == {"enabled": True, "command": "npm run build:all"})
        unplaced = self.read_json(INSTALLED_ABSENT)
        self.check(msg("smoke_stack_absent", stack), all(not (self.repo / path).exists() and source_of(path) in unplaced
                                                         for path in absent))
        self.commit("chore: установка комплекта")
        self.expect(msg("smoke_stack_verify", stack), self.harness("verify"))
        self.settled(stack)

    def built(self, kit: Path, name: str) -> Path:
        """Архив сборки, как его собирает kit.py build: каталог комплекта и tar.gz рядом."""
        folder = self.work / "archives" / name / f"agent-harness-{name}"
        shutil.copytree(kit, folder)
        return archive(folder)

    def ciless(self, forge: str) -> None:
        """Без гейтов и ревью в CI и без других модулей с CI комплект не ставит ни одного файла CI."""
        remote, answers = CILESS[forge]
        self.bootstrap(remote)
        if not self.configure(msg("smoke_ciless_init", forge), "modules.ci=off", "modules.review=off", *answers):
            return
        self.check(msg("smoke_ciless_files", forge), not any((self.repo / path).exists() for path in CI_PATHS))
        self.commit("chore: установка комплекта")
        self.expect(msg("smoke_ciless_verify", forge), self.harness("verify"))

    def bare(self) -> None:
        """Голая установка: ah init на пустом репозитории без ответов ставит только ядро, verify - без ошибок."""
        self.bootstrap()
        if not self.answered(msg("smoke_bare_init"), self.init()):
            return
        self.commit("chore: установка комплекта")
        self.expect(msg("smoke_bare_verify"), self.harness("verify"))

    def relocated(self) -> None:
        """Пути docs манифеста переносят документы проекта: init кладет заготовки по ним, а гейты и verify читают их."""
        self.bootstrap()
        self.owner_answers["docs"] = json.dumps({key: "handbook/" + value.removeprefix("docs/") for key, value in catalog()["docs"].items()})
        if not self.answered(msg("smoke_docs_init"), self.init()):
            return
        self.check(msg("smoke_docs_placed"), (self.repo / "handbook" / "README.md").is_file()
                   and not (self.repo / "docs" / "README.md").exists())
        self.commit("chore: установка комплекта")
        self.expect(msg("smoke_docs_verify"), self.harness("verify"))

    def fresh(self) -> None:
        self.repo.mkdir(parents=True)
        run(["git", "init", "-q", "-b", "develop"], self.repo)
        run(["git", "remote", "add", "origin", "https://github.com/example/smoke.git"], self.repo)
        self.write("README.md", "# smoke\n")
        stray = self.terminal(self.installer(self.kit) + ["init", "--archive", str(self.archive_of(self.kit)), "--target", str(self.repo),
                                                          *self.flags(), '--answer=apps.cream.entries={"architecture": {"enabled": false}}'])
        self.check(msg("smoke_app_stray"), stray.code != 0 and "apps.cream.path" in stray.output and not (self.repo / PROJECT).exists())
        done = self.init()
        passed = done.code == 0 and "check-all.py --stage" not in done.output
        self.check(msg("smoke_fresh_init"), passed)
        if not passed:
            print(done.output[-4000:], flush=True)
        self.expect(msg("smoke_fresh_hint"), self.apply() + ["--stage-gates"], reason="apply --stage-gates")
        self.check(msg("smoke_fresh_unstaged"), not any(entry.get("enabled") is False for entry in self.read_json(PROJECT).get("rules", {}).values()))
        self.write("docs/broken.md", "# Ссылка\n\n[Битая](gone.md).\n")
        manifest = self.read_json(PROJECT)
        manifest["apps"] = [{"id": "svc", "path": ".", "stack": "other",
                             "entries": {"architecture": {"enabled": True, "command": "echo SMOKE_TAIL_MARK; exit 1"}}}]
        self.write_json(PROJECT, manifest)
        self.commit("chore: установка комплекта")
        self.write("tsconfig.tsbuildinfo", "{}\n")
        self.expect(msg("smoke_stage_gates"), self.apply() + ["--stage-gates"], reason="SMOKE_TAIL_MARK")
        self.check(msg("smoke_stage_role_off"), any(entry.get("enabled") is False
                                                    for app in self.read_json(PROJECT).get("apps", [])
                                                    for entry in app.get("entries", {}).values()))
        rules = self.read_json(PROJECT).get("rules", {})
        staged = run(["git", "diff", "--cached", "--name-only"], self.repo).stdout.split()
        self.check(msg("smoke_stage_off"), any(entry.get("enabled") is False for entry in rules.values())
                   and PROJECT in staged and set(staged) <= {PROJECT, ".harness/project/lock.json"})

    def reported(self) -> None:
        self.bootstrap()
        self.write("scripts/smoke/messages.env", "MSG_smoke_dash='Строка — с тире'\n")
        self.write(".cursor/rules/bare.mdc", "---\ndescription: bare\nalwaysApply: false\n---\n\n# Bare\n")
        template = "src/Template/content/Generated"
        rule = "---\ndescription: map\nglobs: src/**\nalwaysApply: false\n---\n\n# Map\n\nСм. `.cursor/rules/bare.mdc`.\n"
        self.write(f"{template}/.template.config/template.json", "{}\n")
        self.write(f"{template}/.cursor/rules/map.mdc", rule)
        self.commit("chore: дерево")
        done = self.init()
        listed = [line.split()[-1] for line in done.output.splitlines() if line[:2] == "  " and line[2:3] not in (" ", "-")]
        self.check(msg("smoke_report_once"), done.code == 0 and len(listed) == len(set(listed)) and ".vale.ini" not in listed)
        self.check(msg("smoke_template_untouched"), self.read(f"{template}/.cursor/rules/map.mdc") == rule)
        self.check(msg("smoke_report_unmatched"), ".agents/rules/bare.md: у правила нет матчеров" in done.output)
        if done.code:
            print(done.output[-4000:], flush=True)
        self.commit("chore: установка комплекта")
        staged = run(self.apply() + ["--stage-gates"], self.repo)
        self.check(msg("smoke_report_reasons"), "правила без матчеров" in staged.stdout and "doc-symbols" not in staged.stdout)

    def relinked(self) -> None:
        self.bootstrap()
        rule = "---\ndescription: coding\nglobs: README.md\npaths: README.md\nalwaysApply: false\n---\n\n# Coding\n"
        self.write(".cursor/rules/backend/coding.mdc", rule)
        self.write(".cursor/rules/backend/style.mdc", "---\ndescription: style\nglobs: \"**/coding*.mdc\"\nalwaysApply: false\n---\n\n"
                                                      "# Style\n\nПравила лежат в .cursor/rules/ рядом.\n\n[Нет](../shared/gone.md)\n")
        self.commit("chore: правило Cursor")
        self.write("notes.txt", "own\n")
        self.write("README.md", "# smoke own\n")
        done = self.init()
        if not self.answered(msg("smoke_rule_init"), done):
            return
        style = self.read(".agents/rules/backend/style.md")
        head = style.split("\n---\n", 1)[0]
        self.check(msg("smoke_rule_unresolved"), any(line.startswith(".agents/rules/backend/style.md:") and "/shared/gone.md)" in line
                                                     for line in done.output.splitlines()))
        self.check(msg("smoke_rule_matchers_kept"), "**/coding*.mdc" in head and "**/coding*.md\"" in head.replace("'", '"')
                   and "в .cursor/rules/ рядом" in style
                   and any(line.startswith(".agents/rules/backend/style.md:") and "(.cursor/rules/)" in line for line in done.output.splitlines()))
        listed = run(["git", "status", "--porcelain", "--no-renames", "--untracked-files=all"], self.repo).stdout.splitlines()
        self.check(msg("smoke_index_staged"), sorted(line for line in listed if line[1] != " ") == [" M README.md", "?? notes.txt"]
                   and {"A  .agents/rules/backend/coding.md", "A  " + PROJECT, "A  " + LOCK} <= set(listed))
        (self.repo / "notes.txt").unlink()
        run(["git", "checkout", "-q", "--", "README.md"], self.repo)
        moved, link = self.repo / ".agents/rules/backend/coding.md", self.repo / ".cursor/rules/backend/coding.mdc"
        status = run(["git", "status", "--porcelain", "--", ".cursor/rules"], self.repo).stdout.splitlines()
        self.check(msg("smoke_rule_linked"), moved.is_file() and link.is_file() and link.read_bytes() == moved.read_bytes()
                   and sorted(path.name for path in link.parent.iterdir()) == ["coding.mdc", "style.mdc"]
                   and sorted(status) == ["D  .cursor/rules/backend/coding.mdc", "D  .cursor/rules/backend/style.mdc"])
        for key, path, text, reason in (
                ("smoke_rule_clash", ".cursor/rules/backend/Coding.mdc", rule,
                 ".cursor/rules/backend/Coding.mdc и .agents/rules/backend/coding.md"),
                ("smoke_rule_kit_name", ".cursor/rules/ah-specs.mdc", rule, ".cursor/rules/ah-specs.mdc и .agents/rules/ah-specs.md"),
                ("smoke_rule_cursor_md", ".cursor/rules/notes.md", "# Notes\n", ".cursor/rules/notes.md: Cursor")):
            self.write(path, text)
            run(["git", "add", "-f", "--", path], self.repo)
            self.expect(msg(key), self.apply(), -1, reason=reason)
            run(["git", "rm", "-q", "-f", "--", path], self.repo)
        copied = link.read_bytes()
        link.unlink()
        link.write_bytes(copied)
        moved.unlink()
        self.expect(msg("smoke_rule_copy_apply"), self.apply())
        self.check(msg("smoke_rule_copy_retired"), not moved.exists() and not link.exists())

    def drifted(self) -> None:
        """init пишет умолчания правил, а upgrade сохраняет значение проекта, называет расхождение с новым умолчанием,
        дописывает новую настройку и снимает убранную."""
        self.bootstrap()
        up, down = b"\x1b[A", b"\x1b[B"
        done = self.init(keys={installer_msg("q_extras"): [up, b" ", down, b" ", ENTER, b" ", ENTER]})
        alone = installer_msg("answer_alone", installer_msg("option_nothing"))
        self.check(msg("smoke_extras_alone"), alone in done.output)
        if not self.answered(msg("smoke_defaults_init"), done):
            return
        written = self.read_json(PROJECT)["rules"]["pr-size"].get("settings", {})
        self.check(msg("smoke_defaults_written"), {"files", "lines", "exclude"} <= set(written))
        self.commit("chore: установка комплекта")

        def edited(text: str) -> str:
            data = json.loads(text)
            rule = next(rule for rule in data["rules"] if rule["id"] == "pr-size")
            rule["settings"]["files"]["default"] = written["files"] + 10
            rule["settings"]["extra"] = {"shape": "number", "default": 7}
            del rule["settings"]["exclude"]
            return json_text(data)

        newer = variant(self.kit, self.work, following(self.kit), lambda text: text)
        methodology = newer / "payload" / ".harness" / "methodology.json"
        methodology.write_text(edited(methodology.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
        done = run([*self.installer(newer), "upgrade", "--target", str(self.repo), "--new-archive", str(self.archive_of(newer))],
                   self.repo)
        after = self.read_json(PROJECT)["rules"]["pr-size"].get("settings", {})
        output = done.stdout + done.stderr
        self.check(msg("smoke_defaults_upgrade"), done.returncode == 0 and after.get("files") == written["files"]
                   and after.get("extra") == 7 and "exclude" not in after
                   and f"rules.pr-size.settings.files: {written['files']} -> {written['files'] + 10}" in output
                   and "rules.pr-size.settings.exclude" in output)
        if done.returncode:
            print(output[-3000:], flush=True)

    def foreign(self) -> None:
        """Каталог правил невыбранного агента установка не трогает и в .gitignore не вносит."""
        self.bootstrap()
        rule = "---\ndescription: ide\nglobs: README.md\nalwaysApply: false\n---\n\n# IDE\n"
        self.write(".cursor/rules/ide.mdc", rule)
        self.commit("chore: правило Cursor IDE")
        if not self.configure(msg("smoke_foreign_init"), "modules.agents=claude-code"):
            return
        tracked = run(["git", "ls-files", "--", ".cursor/rules"], self.repo).stdout.split()
        self.check(msg("smoke_foreign_kept"), tracked == [".cursor/rules/ide.mdc"] and self.read(".cursor/rules/ide.mdc") == rule
                   and not (self.repo / ".agents/rules/ide.md").exists() and "/.cursor/rules/" not in self.read(".gitignore"))
        done = run([sys.executable, ".harness/kit/scripts/check/check-agent-files.py"], self.repo)
        self.check(msg("smoke_foreign_gate"), "Traceback" not in done.stderr and ".cursor/rules/ide.mdc" not in done.stdout + done.stderr)

    def ruled(self) -> None:
        self.bootstrap()
        if not self.answered(msg("smoke_bare_init"), self.init()):
            return
        self.commit("chore: установка комплекта")
        self.check(msg("smoke_modules_unpicked"), not any((self.repo / path).exists() for path in MODULE_FILES)
                   and all((self.repo / path).is_file() for path in CORE_FILES))
        project = self.read_json(PROJECT)
        project["rules"] = {rule: {"enabled": False} for rule in RULES_OFF}
        self.write_json(PROJECT, project)
        if not self.expect(msg("smoke_rules_off"), self.apply()):
            return
        prompt = self.read(".harness/kit/prompts/steps/simplification/simplify.md")
        self.check(msg("smoke_rules_kept"), all((self.repo / path).is_file() for path in CORE_FILES) and "ah-code-simplifier" in prompt
                   and all("comments-file" in self.read(path) for path in AGENT_HOOKS if (self.repo / path).is_file()))
        self.commit("chore: правила выключены")
        self.expect(msg("smoke_rules_verify"), self.harness("verify"))
        self.owner_answers.update({f"modules.{name}": "on" for name in EXTRA_MODULES})
        if not self.answered(msg("smoke_modules_on"), self.change()):
            return
        written = self.read_json(PROJECT)["modules"]["agents"].get("settings") or {}
        self.check(msg("smoke_change_defaults"), all(key in written for key, meta in catalog()["modules"]["agents"]["settings"].items()
                                                     if meta["kind"] == "decision"))
        self.check(msg("smoke_modules_placed"), all((self.repo / path).exists() for path in (*MODULE_FILES, GLOSSARY_FILE))
                   and ".vale-work/" in self.read(".gitignore") and ".vale/**" in self.read(".gitattributes"))
        gates = run([sys.executable, ".harness/kit/scripts/check/check-all.py", "--list"], self.repo).stdout
        self.check(msg("smoke_shellcheck_absent"), "shell-scripts" not in gates and "shellcheck" not in gates
                   and not any((self.repo / path).exists() for path in (PROVISIONING + "ensure-shellcheck.sh",
                                                                        ".harness/kit/scripts/check/check-shell.sh")))

    def scripted(self) -> None:
        """install.sh выпуска: архив с чужим sha256 отклоняет, а с верным ставит проект через ah init."""
        self.bootstrap()
        shipped = json.loads((self.kit / KIT_MANIFEST).read_text(encoding="utf-8"))
        releases = (self.work / "script-releases").as_uri()
        published = Path(loader().release({**shipped, "repository": releases}).removeprefix("file://"))
        published.parent.mkdir(parents=True, exist_ok=True)
        data = self.archive_of(self.kit).read_bytes()
        published.write_bytes(data)
        checksum = published.with_name(published.name + ".sha256")
        env = {"AGENT_HARNESS_NAME": shipped["name"], "AGENT_HARNESS_VERSION": shipped["version"],
               "AGENT_HARNESS_REPOSITORY": releases}
        script = ["bash", str(KIT / "installer" / "install.sh")]
        checksum.write_text(f"{'0' * 64}  {published.name}\n")
        self.answered(msg("smoke_script_sha"), self.terminal(script, env=env), 1, "sha256")
        checksum.write_text(f"{sha256(data)}  {published.name}\n")
        self.seed(pairs(self.answers()))
        self.write(".cursor/rules/bare.mdc", "---\ndescription: bare\nalwaysApply: false\n---\n\n# Bare\n")
        self.write(".harness/own.txt", "own\n")
        self.commit("chore: правило без матчеров и файл проекта в папке комплекта")
        traced = self.work / "bin"
        traced.mkdir()
        (traced / "bash").write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{self.work / "bash.log"}"\nexec "{shutil.which("bash")}" "$@"\n')
        (traced / "bash").chmod(0o755)
        traced_env = {**env, "PATH": f"{traced}{os.pathsep}{ENV['PATH']}", "CI": ""}
        refused = self.terminal(script, env=traced_env)
        asked = [title for title in refused.asked if title.startswith("Введите GH_TOKEN")]
        self.check(msg("smoke_token_required"), refused.code == 1 and len(asked) == 2 and "не введен" in refused.output
                   and "Установка прервана" in refused.output
                   and not any((self.repo / path).exists() for path in (PROJECT, LOCK, ".harness/kit", SETTINGS)))
        kept = kit_cache() / f"{shipped['name']}-{shipped['version']}" / published.name
        retry = next((line for line in refused.output.splitlines() if str(kept) in line and " init " in line), "")
        self.check(msg("smoke_script_retry"), kept.is_file() and sha256(kept.read_bytes()) == sha256(data) and bool(retry))
        secret = "smoke-token-value"
        done = dialog(script, self.repo, {**ENV, **traced_env, "HTTPS_PROXY": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9"},
                      keys={"Введите GH_TOKEN": (secret + "\r").encode()})
        if self.answered(msg("smoke_script"), done):
            self.check(msg("smoke_script_state"), self.linked() and (self.repo / PROJECT).is_file())
            calls = (self.work / "bash.log").read_text(encoding="utf-8")
            self.check(msg("smoke_script_no_gates"), "install.sh" in calls and "ensure-stack.sh" not in calls and "check-all.py" not in calls)
            self.check(msg("smoke_script_quiet"), "перенесен: .cursor/rules/bare.mdc" in done.output
                       and "у правила нет матчеров" not in done.output and "Установка не готова" not in done.output
                       and "Файлов:" not in done.output and ".harness/settings.env" not in done.output)
            last = [line.strip() for line in done.output.splitlines() if line.strip()][-1]
            wanted = f"Теперь попросите агента: Выполни инструкцию из ~/.cache/{shipped['name']}-{shipped['version']}/kit/skills/harness-init/SKILL.md"
            self.check(msg("smoke_script_next"), last == wanted and "Дальше:" not in done.output)
            skill = (kit_cache() / f"{shipped['name']}-{shipped['version']}" / "kit/skills/harness-init/SKILL.md").read_text(encoding="utf-8")
            self.check(msg("smoke_skill_reference_links"), f"/blob/v{shipped['version']}/docs/reference/gates.md#" in skill
                       and "по .harness/kit/reference/gates.md#" in skill and "{{harness" not in skill)
            if last != wanted:
                print(done.output[-2000:], flush=True)
            self.expect(msg("smoke_script_manual"), self.apply(), reason="Установка не готова")
            cached = kit_cache() / f"{shipped['name']}-{shipped['version']}" / published.name
            sums = cached.with_name(cached.name + ".sha256")
            self.check(msg("smoke_script_archive"), cached.is_file() and sums.is_file()
                       and sums.read_text(encoding="utf-8").split()[0] == sha256(cached.read_bytes()) == sha256(data))
            self.check(msg("smoke_token_stored"), f"GH_TOKEN={secret}" in self.read(SETTINGS).splitlines()
                       and secret not in done.output and "GH_TOKEN: " in done.output)
            self.write(SETTINGS, "GH_TOKEN=\n")
            self.expect(msg("smoke_token_doctor"), self.harness("doctor"), 1, reason="GH_TOKEN", env={"CI": ""})

    def linked(self) -> bool:
        """Каталог комплекта ведет на сборку в кеше версии, которую называет lock.json текущей ветки."""
        kit = self.read_json(LOCK)["kit"]
        builds = kit_cache() / f"{kit['name']}-{kit['version']}" / "builds"
        return (self.repo / ".harness/kit").resolve().parent == builds.resolve()

    def forget(self) -> None:
        """Установка с нуля: без манифеста, записи прошлой установки в .git и ссылки на ее слой - ссылку git
        clean не снимает, а состояние слоя назвало бы заготовки поставленными."""
        (self.repo / PROJECT).unlink(missing_ok=True)
        record_path(self.repo).unlink(missing_ok=True)
        (self.repo / ".harness/kit").unlink(missing_ok=True)
        self.owner_answers.clear()

    def seed(self, scripted: dict) -> None:
        """Ответы сценария владелец передает флагами --answer: init их не спрашивает."""
        self.owner_answers.update(scripted)

    def walk(self, scripted: dict) -> bool:
        """Установка с нуля: дерево без слоя, ответы сценария флагами --answer, ah init в терминале."""
        self.restore()
        self.forget()
        self.seed(scripted)
        done = self.init()
        if done.code:
            print(done.output[-4000:], flush=True)
        return done.code == 0

    def snapshot(self) -> dict[str, str]:
        listed = run(["git", "ls-files", "-coz", "--exclude-standard"], self.repo).stdout.split("\0")
        return {path: sha256((self.repo / path).read_bytes()) for path in listed if path and (self.repo / path).is_file()}

    def matrix(self, full: bool) -> None:
        """Матрица модулей: вариант каталога ставится с нуля, проходит verify и повторный apply без изменений, а
        change его выключения и включения дает то же дерево, что установка с нуля: заготовку без правок проекта
        выключение снимает.
        Без full все модули вне базы идут одним вариантом с первым расширением."""
        self.bootstrap()
        base = pairs(("modules.agents=cursor", *FORGE_ANSWERS))
        if not self.walk(base):
            return
        trees = {"off": self.snapshot()}
        cases = matrix_cases(base)
        if not full:
            cases = [("all", {key: value for _, on in reversed(cases) if not on.keys() & base.keys() for key, value in on.items()})]
        for name, on in cases:
            off = {key: base.get(key, "off") for key in on if key.count(".") == 1}
            installed = self.walk({**base, **on})
            self.check(msg("smoke_matrix_install", name), installed)
            if not installed:
                continue
            trees["on"] = self.snapshot()
            self.expect(msg("smoke_matrix_verify", name), self.harness("verify"))
            self.settled(name)
            for state, answers in (("off", off), ("on", on)):
                self.owner_answers = answers
                self.answered(msg("smoke_matrix_change", f"{name} {state}"), self.change())
                tree, wanted = self.snapshot(), trees[state]
                self.check(msg("smoke_matrix_tree", f"{name} {state}"), tree == wanted)
                if tree != wanted:
                    print(sorted(set(tree.items()) ^ set(wanted.items())), flush=True)


def smoke(kit_folder: Path, adapters: list[str], full: bool = False) -> list[str]:
    with tempfile.TemporaryDirectory() as folder:
        ENV.update(isolated(Path(folder) / "home"))
        scenario = Smoke(kit_folder, adapters, Path(folder))
        if scenario.install():
            scenario.gates()
            scenario.interpreter()
            scenario.refusals()
            scenario.templated()
            scenario.update()
            for adapter in adapters:
                getattr(scenario, adapter)()
        root = Path(folder)
        bare = Smoke(kit_folder, [], root / "bare")
        bare.bare()
        ciless = [Smoke(kit_folder, [], root / f"ciless-{forge}") for forge in CILESS]
        for each, forge in zip(ciless, CILESS):
            each.ciless(forge)
        report = Smoke(kit_folder, [], root / "reported")
        report.reported()
        fresh = Smoke(kit_folder, [], root / "fresh")
        fresh.fresh()
        relocated = Smoke(kit_folder, [], root / "relocated")
        relocated.relocated()
        ruled = Smoke(kit_folder, [], root / "ruled")
        ruled.ruled()
        foreign = Smoke(kit_folder, [], root / "foreign")
        foreign.foreign()
        relinked = Smoke(kit_folder, [], root / "relinked")
        relinked.relinked()
        drifted = Smoke(kit_folder, [], root / "drifted")
        drifted.drifted()
        script = Smoke(kit_folder, [], root / "script")
        script.scripted()
        matrix = Smoke(kit_folder, [], root / "matrix")
        matrix.matrix(full)
        hosted = Smoke(kit_folder, [], root / "gitlab")
        hosted.gitlab_jira()
        released = []
        for tag in RELEASED:
            released.append(Smoke(kit_folder, [], root / tag))
            released[-1].from_release(tag)
        sides = []
        for stack, absent in (("dotnet", NODE_FILES), ("node", DOTNET_FILES))[:2 * bool(adapters)]:
            sides.append(Smoke(kit_folder, [stack], root / stack))
            sides[-1].stacked(stack, absent)
        runs = (scenario, bare, *ciless, report, fresh, relocated, ruled, foreign, relinked, drifted, script, matrix, hosted, *released, *sides)
        print(msg("kit_smoke_done", sum(each.steps for each in runs), sum(each.failed for each in runs)), flush=True)
        return [problem for each in runs for problem in each.problems]
