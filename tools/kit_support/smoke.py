from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from pathlib import Path

from installer.archive import archive
from installer.cli import parser
from installer.documents import block_of, compose, json_text, markers
from installer.resources import (INSTALLED_ABSENT, INSTALLED_FILES, LOADER, CONFIG, LOCK, POSIX_MODES,
                                 PROJECT, PROJECT_BLOCK, SETTINGS, SETTINGS_DEFAULTS, index_modes, sha256)
from installer.resources import msg as kit_msg
from installer.resources import KIT_ENTRY, GITHOOKS, KIT_MANIFEST, kit_path, payload_module, source_of, unpack
from installer.lock_install import archive_build, git_file, loader, record_path
from installer.verify import run_gate

from .context import KIT, catalog, msg

from .fixtures import (
    DECISIONS,
    FORGE_ANSWERS,
    STACK_ANSWERS,
    TOOL_ANSWERS,
    stack_answers,
    DOTNET_FILES,
    EDITED,
    HOOK_CALL,
    SMOKE_SESSION,
    HOOKED,
    GITLAB_ANSWERS,
    GITLAB_CI,
    GITLAB_PIPELINES,
    IDENTITY,
    LSP_CONFIG,
    MATRIX_VALUES,
    NODE_APP_ANSWERS,
    MATRIX_REFUSALS,
    NODE_FILES,
    STACK_LSP,
    SMOKE_ANSWERS,
    SMOKE_APP_PATHS,
    SMOKE_STAND_URL,
)
from .source import leak_rules, leaks
from .terminal import Dialog, dialog

# Выпуски с другой разметкой архива, с которых проект обновляется установщиком нового архива.
RELEASED = ("v1.1.0", "v1.1.1-rc.3")
INSTALLER_PATHS = (".harness/kit/installer",
                   *(f"{folder}/skills/{name}" for folder in (".agents", ".claude", ".cursor", ".codex")
                     for name in ("harness-init", "harness-sync")))

ENV = {**{key: value for key, value in os.environ.items() if key != "HARNESS_AGENT_RUN"
          and not key.startswith("HARNESS_TASK_")},
       **IDENTITY, "PYTHONIOENCODING": "utf-8"}


WINDOWS_REASON = "буквой диска"
ALWAYS_SHIPPED = tuple(".harness/kit/scripts/check/" + name for name in (
    "check-docs.py", "check-doc-symbols.py", "check-adr-refs.py", "check-text-registry.py", "check-comments.py",
    "check-test-budget.py", "vale-lint.py", "check-shell.sh")) + (".harness/kit/hooks/comments-file.sh", ".gitleaks.toml", ".vale.ini")
TEAM_NOTES = ".agents/skills/ah-review/smoke-team-notes.md"
JUNCTION = """import os, runpy, stat, sys
real, junction = os.lstat, os.path.abspath(sys.argv[1])
class Reparse:
    st_file_attributes = stat.FILE_ATTRIBUTE_REPARSE_POINT
    def __init__(self, found):
        self.found = found
    def __getattr__(self, name):
        return getattr(self.found, name)
os.lstat = lambda path, *args, **kwargs: (Reparse if os.path.abspath(path) == junction else lambda found: found)(real(path, *args, **kwargs))
sys.argv = sys.argv[2:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
UP = b"\x1b[A"
TREE_QUESTIONS = {"project.name": "q_project_name", "git.baseBranch": "q_base_branch", "git.releaseBranch": "q_release_branch",
                  "extras": "q_extras", "solutions": "q_solutions", "packages": "q_packages"}
STAND_QUESTIONS = {"name": "q_stand_name", "url": "q_stand_url", "more": "q_stand_more"}


def pairs(answers) -> dict[str, str]:
    """Ответы сценария вида ключ=значение - таблицей, как их передают флаги --answer."""
    return dict(pair.split("=", 1) for pair in answers)


def matrix_cases(base: dict[str, str]) -> list[tuple[str, dict[str, str]]]:
    """Варианты матрицы по каталогу поверх базы: каждое расширение модуля, включение модуля без расширений и
    выключение модуля базы. Ответ варианта несет обязательные настройки и модули из requires, которых нет в базе."""
    modules = catalog()["modules"]

    def chosen(name: str, value: str) -> bool:
        return base.get(f"modules.{name}", "off") not in ("off", "") and (not value or value in base[f"modules.{name}"].split(","))

    def answered(name: str, value: str) -> dict[str, str]:
        module, found = modules[name], {f"modules.{name}": value}
        if value == "off":
            return found
        for prefix, settings in ((f"modules.{name}.settings", module.get("settings", {})),
                                 (f"modules.{name}.extensions.{value}.settings",
                                  module.get("extensions", {}).get(value, {}).get("settings", {}))):
            found |= {f"{prefix}.{key}": MATRIX_VALUES[key] for key, setting in settings.items()
                      if setting.get("required") or key in MATRIX_VALUES}
        for requirement in module.get("requires", []):
            if not any(chosen(*option.partition("/")[::2]) for option in requirement.split("|")):
                needed, _, extension = requirement.split("|")[0].partition("/")
                found = answered(needed, extension or next(iter(modules[needed].get("extensions", {})), "on")) | found
        return found

    cases = []
    for name, module in modules.items():
        values = [*module.get("extensions", {})] or ["on"]
        values += ["off"] if chosen(name, "") and "off" in module else []
        cases += [(f"{name}={value}", answered(name, value)) for value in values if not chosen(name, value)]
    return cases


def question_text(key: str) -> str:
    if key in TREE_QUESTIONS:
        return kit_msg(TREE_QUESTIONS[key])
    parts = key.split(".")
    if parts[0] == "stand":
        return kit_msg(STAND_QUESTIONS[parts[2]])
    if parts[0] == "apps":
        return kit_msg("q_app_check", "\0").partition("\0")[0]
    spec = catalog()["modules"][parts[1]]
    if len(parts) == 2:
        return spec.get("question", "\0")
    if parts[2] == "settings":
        return spec["settings"][parts[3]]["question"]
    return spec["extensions"][parts[3]]["settings"][parts[5]]["question"]


def tree_texts() -> list[str]:
    texts = [kit_msg(key) for key in (*TREE_QUESTIONS.values(), *STAND_QUESTIONS.values())]
    texts.append(question_text("apps.web.check"))
    for spec in catalog()["modules"].values():
        texts += [spec["question"]] if "question" in spec else []
        holders = [spec.get("settings", {})] + [meta.get("settings", {}) for meta in spec.get("extensions", {}).values()]
        texts += [meta["question"] for settings in holders for meta in settings.values() if "question" in meta]
    return texts


def labelled(done: Dialog) -> bool:
    kinds = tuple(f"({kit_msg(key)})" for key in ("kind_single", "kind_multi", "kind_text", "kind_yesno"))
    texts = tree_texts()
    return bool(done.asked) and all(any(line.startswith(text) and line[len(text):].lstrip().startswith(kinds) for text in texts)
                                    for line in done.asked)


def asked(done: Dialog, key: str) -> bool:
    return frame_of(done, key) is not None


def frame_of(done: Dialog, key: str) -> str | None:
    return next((frame for line, frame in zip(done.asked, done.frames) if line.startswith(question_text(key))), None)


def run(command: list[str], cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return run_gate(cwd, command, env={**ENV, **(env or {})})


def retitle(text: str, mark: str) -> str:
    """Правка проекта в первой строке файла комплекта."""
    first, _, rest = text.partition("\n")
    return f"{first} - {mark}\n{rest}"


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
    return {"HOME": str(home), "USERPROFILE": str(home)}


def kit_cache() -> Path:
    return Path(ENV["HOME"]) / ".cache"


def dispatcher():
    return payload_module("harness_dispatch", ".harness/hooks/dispatch.py")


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

    def terminal(self, command: list[str], keys: dict | None = None, env: dict[str, str] | None = None) -> Dialog:
        """Команда в псевдотерминале: вопрос с id из keys получает свои клавиши, остальные - Enter."""
        return dialog(command, self.repo, {**ENV, **(env or {})},
                      {question_text(key): value for key, value in (keys or {}).items()})

    def init(self, kit: Path | None = None, keys: dict | None = None) -> Dialog:
        """ah init архивом сборки в терминале."""
        kit = kit or self.kit
        return self.terminal(self.installer(kit) + ["init", "--archive", str(self.archive_of(kit)), "--target", str(self.repo),
                                                    *self.flags()], keys)

    def flags(self) -> list[str]:
        return [f"--answer={key}={value}" for key, value in self.owner_answers.items()]

    def change(self, kit: Path | None = None, keys: dict | None = None) -> Dialog:
        return self.terminal(self.installer(kit or self.kit) + ["change", "--target", str(self.repo), *self.flags()], keys)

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

    def agent_mcp(self, name: str, every: bool = True, url: str | None = None) -> bool:
        """Сервер MCP подключен у каждого установленного агента разработки (every) или хотя бы у одного;
        url сверяет адрес найденной записи."""
        entries = []
        if (self.repo / ".codex" / "config.toml").is_file():
            entries.append(tomllib.loads(self.read(".codex/config.toml")).get("mcp_servers", {}).get(name))
        if (self.repo / ".cursor" / "mcp.json").is_file():
            entries.append(self.read_json(".cursor/mcp.json").get("mcpServers", {}).get(name))
        if (self.repo / ".claude" / "settings.json").is_file():
            config = self.read_json(".mcp.json") if (self.repo / ".mcp.json").is_file() else {}
            enabled = name in self.read_json(".claude/settings.json").get("enabledMcpjsonServers", [])
            entries.append(config.get("mcpServers", {}).get(name) if enabled else None)
        found = [entry is not None and (url is None or entry.get("url") == url) for entry in entries]
        return bool(found) and (all(found) if every else any(found))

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
        """Первый ah init ставит комплект рядом с чужим файлом в каталоге скилла комплекта и оставляет его на месте.
        Отказ apply на испорченном манифесте ничего не пишет."""
        self.bootstrap()
        self.write(TEAM_NOTES, "# smoke-team-skill\n")
        self.seed(pairs(self.answers()))
        if not self.answered(msg("smoke_configure"), self.init()):
            return False
        self.check(msg("smoke_skill_kept"), (self.repo / TEAM_NOTES).is_file() and (self.repo / LOCK).is_file())
        project, lock = self.read_json(PROJECT), self.read(LOCK)
        self.check(msg("smoke_stage_clean"), not any("off" in entry for entry in project.get("rules", {}).values()))
        self.check(msg("smoke_apps_detected"), sorted(app["path"] for app in project.get("apps", []))
                   == sorted(SMOKE_APP_PATHS[name] for name in self.adapters))
        broken = json.loads(json.dumps(project))
        broken["modules"]["forge"]["extensions"]["github"]["settings"]["repo"] = ""
        self.write_json(PROJECT, broken)
        self.expect(msg("smoke_bad_manifest"), self.apply(), 1, reason="modules.forge.extensions.github.settings.repo")
        self.check(msg("smoke_bad_manifest_untouched"), self.read(LOCK) == lock)
        self.write_json(PROJECT, project)
        (self.repo / TEAM_NOTES).unlink()
        if not self.expect(msg("smoke_apply"), self.apply()):
            return False
        self.check(msg("smoke_no_installer"), not any((self.repo / path).exists() for path in INSTALLER_PATHS))
        self.commit("chore: установка комплекта")
        self.installed_head = run(["git", "rev-parse", "HEAD"], self.repo).stdout.strip()
        if self.adapters:
            saved = self.read(PROJECT)
            bare = json.loads(saved)
            bare["apps"][0]["entries"].pop("test")
            self.write_json(PROJECT, bare)
            self.expect(msg("smoke_entries_unset"), self.harness("verify", "--no-gates"), 1,
                        reason=kit_msg("verify_entries_unset", bare["apps"][0]["id"], "test"))
            self.write(PROJECT, saved)
        saved = self.read(PROJECT)
        project = json.loads(saved)
        project["modules"]["agents"]["settings"] = {"cli": catalog()["modules"]["agents"]["settings"]["cli"]["default"]}
        self.write_json(PROJECT, project)
        self.expect(msg("smoke_manifest_default"), self.harness("verify", "--no-gates"), 1,
                    reason=kit_msg("verify_manifest_default", PROJECT, "modules.agents.settings"))
        self.write(PROJECT, saved)
        return self.expect(msg("smoke_verify"), self.harness("verify"))

    def helped(self) -> None:
        """--help каждой точки входа Python комплекта печатает справку с кодом 0 и ничего не запускает; справка
        загрузчика называет все команды установщика."""
        scripts = sorted(path for folder in ("scripts", "lib", "utils") for path in (self.repo / ".harness/kit" / folder).rglob("*.py")
                         if '__name__ == "__main__"' in path.read_text(encoding="utf-8"))
        wrong = [path.relative_to(self.repo).as_posix() for path in scripts
                 if (done := run([sys.executable, str(path), "--help"], self.repo)).returncode or "usage:" not in done.stdout]
        self.check(msg("smoke_help_only"), bool(scripts) and not wrong and self.clean())
        if wrong:
            print("\n".join(wrong), flush=True)
        commands = next(action for action in parser()._actions if action.dest == "command").choices
        shown = run([sys.executable, LOADER, "--help"], self.repo)
        self.check(msg("smoke_loader_help"), shown.returncode == 0 and all(name in shown.stdout for name in commands))

    def check_all(self) -> None:
        """Гейты проекта зеленые, и команда своего правила проекта импортирует библиотеки комплекта без пути к ним."""
        head = run(["git", "rev-parse", "HEAD"], self.repo).stdout.strip()
        self.write("tools/own.py", "import os\nimport ci_common\nimport manifest\nos.environ['HARNESS_BASE']\n")
        manifest = self.read_json(PROJECT)
        manifest["rules"] = {**manifest.get("rules", {}), "own-entry": {"doc": "README.md", "command": [sys.executable, "tools/own.py"]}}
        self.write_json(PROJECT, manifest)
        run(self.apply(), self.repo)
        self.commit("chore: свое правило проекта")
        self.expect(msg("smoke_check_all"), [sys.executable, ".harness/kit/scripts/check/check-all.py", "--base", self.base],
                    reason="own-entry")
        run(["git", "reset", "-q", "--hard", head], self.repo)
        self.restore()

    def isolated(self, kit: dict) -> None:
        """Установленное дерево не знает каталога комплекта на машине сборки и следов проектов."""
        found = leaks(leak_rules(kit, installed=True), self.repo, run(["git", "ls-files"], self.repo).stdout.splitlines())
        self.check(msg("smoke_no_source_refs"), not found)
        self.problems += found[:20]

    def gates(self) -> None:
        self.settled("gates")
        self.check_all()
        self.expect(msg("smoke_kit_anchors"), [sys.executable, ".harness/kit/scripts/check/check-docs.py", "--anchors", "--kit-files"])
        self.write(".agents/skills/demo/SKILL.md", "token = ghp_" + "Zx8Kq2Lm4Np6Rs8Tv0Wy2Ab4Cd6Ef8Gh0Ij2\n")
        self.expect(msg("smoke_skill_secret"), [sys.executable, ".harness/kit/scripts/check/check-all.py", "--base", self.base, "--tree"],
                    1, reason="FAIL secret-scan")
        shutil.rmtree(self.repo / ".agents/skills/demo")
        self.prose_registries()
        self.write("vendor/src/.gitignore", "Lib\n")
        self.write("docs/vendored.md", "# Внешние исходники\n\n[Код](../vendor/src/Lib/Main.cs), [в скобках](<../vendor/src/Lib/A B.cs>),"
                   " [от корня](vendor/src/Lib/Main.cs) и [битая](../vendor/gone/Main.cs).\n")
        run(["git", "add", "--", "vendor/src/.gitignore", "docs/vendored.md"], self.repo)
        done = run([sys.executable, ".harness/kit/scripts/check/check-docs.py", "--anchors"], self.repo)
        self.check(msg("smoke_ignored_links"), done.returncode == 1 and "vendor/gone" in done.stdout
                   and "vendor/src" not in done.stdout)
        run(["git", "rm", "-q", "--cached", "--", "vendor/src/.gitignore", "docs/vendored.md"], self.repo)
        shutil.rmtree(self.repo / "vendor")
        (self.repo / "docs/vendored.md").unlink()
        # Самопроверки поставляемого кода в поставку не входят: сценарий кладет их в дерево на время прогона.
        shutil.copytree(KIT / "tests" / "platform", self.repo / ".harness" / "tests", dirs_exist_ok=True)
        self.expect(msg("smoke_self_manifest"), ["bash", ".harness/tests/manifest.sh"])
        self.expect(msg("smoke_self_hooks"), [sys.executable, ".harness/tests/hooks.py"])
        self.expect(msg("smoke_self_review_plan"), [sys.executable, ".harness/tests/review-plan.py"])
        self.expect(msg("smoke_self_tracker_close"), [sys.executable, ".harness/tests/tracker-close.py"])
        self.expect(msg("smoke_self_text_forms"), [sys.executable, ".harness/tests/text-forms.py"])
        self.restore()
        self.change_gates()
        self.integrity_rename()

    def prose_registries(self) -> None:
        """Vale читает только реестры текста: длинное тире и буква "е" с точками в messages.env отклоняются, тот же
        текст в документе Markdown гейт prose не проверяет. Символы подставляет код: в текстах комплекта их нет."""
        lint = [sys.executable, ".harness/kit/scripts/check/vale-lint.py", "--files"]
        dash, yo = "\u2014", "\u0451"
        registry, document = "scripts/smoke/messages.env", "docs/features/smoke-prose.md"
        self.write(registry, f"MSG_smoke_dash='Строка {dash} с тире'\nMSG_smoke_yo='Ещ{yo} строка'\n")
        self.write(document, f"# Проба\n\nСтрока {dash} с тире. Ещ{yo} строка.\n")
        done = run(lint + [registry], self.repo)
        out = done.stdout + done.stderr
        self.check(msg("smoke_prose_registry"), done.returncode == 1 and "smoke_dash" in out and "smoke_yo" in out)
        if done.returncode != 1:
            print(out, flush=True)
        self.expect(msg("smoke_prose_markdown"), lint + [document])
        early, last = "scripts/smoke-a/messages.env", "scripts/smoke-c/messages.env"
        self.write(early, "MSG_smoke_subject='Файл данный'\n")
        self.write(last, "MSG_smoke_empty='Пусто'\nMSG_smoke_given='Ключ данный файл'\n")
        done = run(lint + [early, last], self.repo)
        out = done.stdout + done.stderr
        passed = done.returncode == 1 and f"{last}:2" in out and "smoke_given" in out and early not in out
        self.check(msg("smoke_prose_last_registry"), passed)
        if not passed:
            print(out, flush=True)
        for path in (early, last):
            (self.repo / path).unlink()
        layer = ".harness/kit/scripts/smoke/messages.env"
        self.write(layer, self.read(registry))
        self.expect(msg("smoke_prose_kit_layer"), lint + [layer])
        shutil.rmtree(self.repo / ".harness/kit/scripts/smoke")
        config = self.read(".vale.ini")
        self.write(".vale.ini", config.replace("# project:end", "[**/*{User,Log}Messages.cs]\nBasedOnStyles = HumanizedText\n# project:end"))
        done = run(lint + [registry], self.repo)
        out = done.stdout + done.stderr
        passed = done.returncode == 1 and "smoke_dash" in out and "smoke_yo" in out
        self.check(msg("smoke_prose_project_section"), passed)
        if not passed:
            print(out, flush=True)
        self.settled(".vale.ini")
        self.write(".vale.ini", config.replace("# project:end", "[**/*.messages.txt]\nHumanizedText.Typography = NO\n# project:end"))
        done = run(lint + [registry], self.repo)
        out = done.stdout + done.stderr
        self.check(msg("smoke_prose_registry_sections"), done.returncode == 1 and "smoke_yo" in out and "smoke_dash" not in out)
        self.write(".vale.ini", config)
        shutil.rmtree(self.repo / "scripts/smoke")
        (self.repo / document).unlink()
        self.restore()

    def change_gates(self) -> None:
        """Гейты данных запроса входят в план только с PR_NUMBER: Check в CI его не передает, прогон конвейера передает."""
        listed = [sys.executable, ".harness/kit/scripts/check/check-all.py", "--base", self.base, "--list", "--json"]
        for title, extra, wanted in ((msg("smoke_change_gate_skipped"), {"GITHUB_ACTIONS": "true"}, False),
                                     (msg("smoke_change_gate_run"), {"GITHUB_ACTIONS": "true", "PR_NUMBER": "1"}, True)):
            done = run(listed, self.repo, extra)
            gates = set(json.loads(done.stdout)["gates"]) if done.returncode == 0 else set()
            self.check(title, done.returncode == 0 and ({"pr-size", "pr-issue-link"} <= gates) == wanted)

    def kit_weakening(self) -> None:
        """Правка поля kit в lock.json не открывает ослабление severity в блоке комплекта."""
        lock = self.read_json(LOCK)
        lock["kit"]["version"] = "99.0.0"
        self.write_json(LOCK, lock)
        end = markers(".editorconfig", "core")[1]
        text = self.read(".editorconfig")
        stop = text.index(end)
        self.write(".editorconfig", text[:stop] + "dotnet_diagnostic.CA1000.severity = none\n" + text[stop:])
        self.expect(msg("smoke_kit_weakening"), [sys.executable, ".harness/kit/scripts/check/check-diagnostic-integrity.py",
                                                 "--base", self.installed_head], -1, reason="CA1000")
        self.restore()

    def integrity_rename(self) -> None:
        """Исключение под новым именем правила с тем же уровнем и охватом - переименование, а не ослабление."""
        gate = [sys.executable, ".harness/kit/scripts/check/check-diagnostic-integrity.py", "--base", "HEAD"]
        eslint = ('export default [\n  { plugins: { "bee-ui": ui }, rules: { "bee-ui/no-raw": "error" } },\n'
                  '  { files: ["src/legacy/**/*.ts"], rules: { "bee-ui/no-raw": "off" } },\n];\n')
        editorconfig = self.read(".editorconfig") if (self.repo / ".editorconfig").is_file() else ""
        analyzer = editorconfig + "[*.cs]\ndotnet_diagnostic.BEE0001.severity = none\n"
        self.write("eslint.config.js", eslint)
        self.write(".editorconfig", analyzer)
        self.commit("chore: исключения правил проекта")
        self.write("eslint.config.js", eslint.replace("bee-ui", "ui"))
        self.write(".editorconfig", analyzer.replace("BEE0001", "UI0001"))
        self.expect(msg("smoke_integrity_rename"), gate)
        self.write("eslint.config.js", eslint.replace("bee-ui", "ui").replace("src/legacy/**/*.ts", "src/**/*.ts"))
        self.expect(msg("smoke_integrity_rename_wider"), gate, -1, reason="ui/no-raw")
        run(["git", "reset", "-q", "--hard", "HEAD~1"], self.repo)
        self.restore()

    def preservation(self) -> None:
        agents = self.read("AGENTS.md")
        self.check(msg("smoke_seed_entry"), ".harness/kit/AGENTS.md" in agents and "<!--" not in agents
                   and "@.harness/kit/AGENTS.md" in self.read("CLAUDE.md"))
        agents += "\n## smoke-project-rule\n"
        self.write("AGENTS.md", agents)
        self.write("specs/README.md", self.read("specs/README.md") + "\nsmoke-project-row\n")
        seed = ".github/workflows/project-deploy.yml"
        deploy = self.read(seed)
        (self.repo / seed).unlink()
        self.commit("docs: правила проекта поверх заготовки")
        self.expect(msg("smoke_apply_keeps"), self.apply())
        self.check(msg("smoke_seed_project_kept"), self.read("AGENTS.md") == agents)
        self.check(msg("smoke_section_kept"), compose(
            ".editorconfig", "root = true\n\n[*]\nindent_style = tab\n", (self.kit / "payload" / ".editorconfig").read_text(
                encoding="utf-8"), "core").startswith("# project:begin\nroot = true\n\n[*]\nindent_style = tab\n"))
        self.check(msg("smoke_seed_kept"), self.read("specs/README.md").endswith("smoke-project-row\n"))
        self.check(msg("smoke_seed_removed"), not (self.repo / seed).exists() and self.clean())
        self.expect(msg("smoke_seed_removed_verify"), self.harness("verify", "--no-gates"))
        self.expect(msg("smoke_seed_dangling"), [sys.executable, ".harness/kit/scripts/check/check-pipeline.py"], -1, reason=seed)
        self.write(seed, deploy)
        self.commit("chore: заготовка восстановлена из комплекта")
        gate, variant = [sys.executable, ".harness/kit/scripts/check/check-pipeline.py"], ".harness/kit/prompts/steps/develop/claim/claim.md"
        claim, stray = self.read(variant), variant.replace("claim.md", "stray.md")
        (self.repo / variant).unlink()
        self.expect(msg("smoke_variant_missing"), gate, -1, reason=variant)
        self.write(variant, claim)
        self.write(stray, claim)
        self.expect(msg("smoke_variant_stray"), gate, -1, reason=stray)
        (self.repo / stray).unlink()
        path = ".gitattributes"
        config = self.read(path)
        begin, end = markers(path, "core")
        self.check(msg("smoke_no_duplicates"), config.count(begin) == 1)
        stop = config.index(end)
        self.write(path, config[:stop] + "smoke-project-block-line\n" + config[stop:])
        self.expect(msg("smoke_status_edit"), self.harness("status"), reason=path)
        self.expect(msg("smoke_apply_again"), self.apply())
        self.check(msg("smoke_block_overwritten"), self.read(path) == config and self.clean())
        self.write(path, config + "smoke-stray-line\n")
        self.expect(msg("smoke_outside_verify"), self.harness("verify", "--no-gates"), -1, reason=path)
        self.expect(msg("smoke_apply_again"), self.apply())
        moved = self.read(path)
        self.check(msg("smoke_outside_moved"), "smoke-stray-line\n" + markers(path, PROJECT_BLOCK)[1] in moved)
        self.restore()
        self.project_files()

    def project_files(self) -> None:
        """Отслеживаемый файл не ссылается на установленный, а AGENTS.md подключает правила комплекта."""
        self.write("docs/own.md", "# own\n\nГейты - [правила](../.harness/kit/CONTRIBUTING.md).\n")
        self.expect(msg("smoke_installed_link"), self.harness("verify", "--no-gates"), -1, reason="docs/own.md:3")
        self.write("docs/own.md", "# own\n\nГейты - `.harness/kit/CONTRIBUTING.md`.\n")
        self.write("AGENTS.md", "# Agents\n")
        self.expect(msg("smoke_entry_line"), self.harness("verify", "--no-gates"), -1, reason=".harness/kit/AGENTS.md")
        self.restore()

    def extensions(self) -> None:
        ignored = run(["git", "check-ignore", "-q", "--", SETTINGS], self.repo).returncode == 0
        self.check(msg("smoke_settings_ignored"), (self.repo / SETTINGS).is_file() and ignored
                   and (self.repo / SETTINGS).read_text(encoding="utf-8") == self.read(kit_path(SETTINGS_DEFAULTS)))
        defaults = self.read(kit_path(SETTINGS_DEFAULTS))
        self.write(SETTINGS, "SMOKE_ENV=settings\nSMOKE_SETTINGS=settings\nSMOKE_DEFAULTS=\n")
        self.write(kit_path(SETTINGS_DEFAULTS), defaults + "SMOKE_SETTINGS=defaults\nSMOKE_DEFAULTS=defaults\n")
        probe = "import os; print(*(os.environ.get(name) for name in ('SMOKE_ENV', 'SMOKE_SETTINGS', 'SMOKE_DEFAULTS')))"
        done = run(["bash", ".harness/hooks/python.cmd", "-c", probe], self.repo, {"SMOKE_ENV": "env"})
        self.check(msg("smoke_settings_order"), done.stdout.split() == ["env", "settings", "defaults"])
        (self.repo / SETTINGS).write_text(defaults, encoding="utf-8", newline="\n")
        self.write(kit_path(SETTINGS_DEFAULTS), defaults)
        check, release = self.read(".github/workflows/check.yml"), self.read(".github/workflows/release.yml")
        self.check(msg("smoke_ci_seeds"), "uses: ./.github/workflows/project-check.yml" in check
                   and "uses: ./.github/workflows/project-deploy.yml" in release
                   and (self.repo / ".github/workflows/project-check.yml").is_file())
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "cat " + SETTINGS}})
        done = run(["bash", "-c", f"printf '%s' '{payload}' | .harness/hooks/python.cmd .harness/hooks/dispatch.py agent-gate claude tool"],
                   self.repo)
        self.check(msg("smoke_settings_denied"), done.returncode == 2 and dispatcher().MSG_settings_read in done.stderr
                   and "Read(./" + SETTINGS + ")" in self.read(".claude/settings.json"))
        project = self.read_json(PROJECT)
        self.write_json(PROJECT, {**project, "setup": {"session": ["touch smoke-session-first", "test -f smoke-session-first && touch smoke-session-step"]}})
        run(["bash", ".harness/kit/utils/provisioning/scripts/ensure-repo-deps.sh", "--only-steps"], self.repo)
        self.check(msg("smoke_session_steps"), (self.repo / "smoke-session-step").is_file())
        self.restore()

    def line_endings(self) -> None:
        """Последнее правило .gitattributes побеждает: блок комплекта уходит под правило проекта * eol=crlf, и
        файлы комплекта остаются с LF, а файлы проекта - с правилом проекта."""
        self.write(".gitattributes", self.read(".gitattributes") + "\n* text=auto eol=crlf\n")
        self.commit("chore: концы строк файла проекта")
        self.expect(msg("smoke_apply_again"), self.apply())
        kit = [".harness/kit/scripts/check/check-all.py", ".harness/kit/githooks/run/pre-push", ".harness/kit/hooks/session-start.sh"]
        done = run(["git", "check-attr", "eol", "--", *kit, "README.md"], self.repo).stdout.splitlines()
        self.check(msg("smoke_eol_kit"), done == [f"{path}: eol: lf" for path in kit] + ["README.md: eol: crlf"]
                   and self.read(".gitattributes").rstrip().endswith(markers(".gitattributes", "core")[1]))
        self.write(".gitattributes", self.read(".gitattributes").replace("* text=auto eol=crlf\n", ""))
        self.commit("chore: концы строк файла комплекта")

    def windows_paths(self) -> None:
        """Путь Windows с буквой диска вместо пути от корня отклоняет apply в манифесте."""
        converted = "C:/Users/smoke/AppData/Local/Programs/Git/node_modules/"
        project = self.read_json(PROJECT)
        project.setdefault("docs", {})["generatedSegments"] = [converted]
        self.write_json(PROJECT, project)
        self.expect(msg("smoke_msys_manifest"), self.apply(), 1, reason=WINDOWS_REASON)
        self.restore()

    def push_line_endings(self) -> None:
        """CR файла с концами строк CRLF - политика проекта, а не пробел: git diff --check хука pre-push
        отклоняет пробел в конце строки, но не CR. Хук читает stdin до конца, как его передает git, поэтому
        вход пустой: иначе в терминале хук ждал бы клавиатуру. Атрибут -text держит CR в коммите и при
        core.autocrlf=input сопровождающего."""
        attributes = self.repo / ".git" / "info" / "attributes"
        attributes.parent.mkdir(parents=True, exist_ok=True)
        attributes.write_text("crlf.cs -text\n", encoding="utf-8")
        (self.repo / "crlf.cs").write_bytes(b"class Smoke\r\n{\r\n}\r\n")
        self.commit("chore: переводы строк Windows")
        push = ["bash", "-c", "bash .harness/kit/githooks/run/pre-push origin url </dev/null"]
        self.expect(msg("smoke_push_crlf"), push)
        (self.repo / "crlf.cs").write_bytes(b"class Smoke \r\n{\r\n}\r\n")
        self.commit("chore: пустая строка с переводом Windows")
        self.expect(msg("smoke_push_blank"), push, -1, reason="trailing whitespace")
        run(["git", "reset", "-q", "--hard", "HEAD~2"], self.repo)
        attributes.unlink()
        self.write(".agents/skills/smoke-vendored/SKILL.md", "# smoke\n\n \tкод поставщика\n")
        self.commit("chore: скилл с пробелом перед табуляцией")
        self.expect(msg("smoke_push_skills"), push)
        run(["git", "reset", "-q", "--hard", "HEAD~1"], self.repo)

    def unquoted_paths(self) -> None:
        """Измененный файл с кириллицей в имени гейты получают именем, а не восьмеричными кодами в кавычках.
        Проба включает экранирование явно: глобальная настройка сопровождающего его могла выключить."""
        self.write("docs/кириллица.md", "# Кириллица\n")
        self.commit("docs: путь с кириллицей")
        probe = ("import sys; sys.path.insert(0, '.harness/kit/scripts'); import script_paths, ci_common; "
                 f"print(*ci_common.changed_since('{self.base}'), sep='\\n')")
        quoted = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.quotepath", "GIT_CONFIG_VALUE_0": "true"}
        done = run([sys.executable, "-c", probe], self.repo, quoted)
        self.check(msg("smoke_paths_unquoted"), "docs/кириллица.md" in done.stdout.splitlines())
        run(["git", "reset", "-q", "--hard", "HEAD~1"], self.repo)

    def failure_texts(self) -> None:
        """Отказ шага upgrade с выводом на экран называет шаг командой комплекта и отсылает к выводу, а не
        обрывается двоеточием; verify называет инструмент без версии в kit.json по источнику версии."""
        probe = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
                 "from installer import lifecycle, verify; from installer.resources import Refusal\n"
                 "try:\n lifecycle.run('ah.py verify', [sys.executable, '-B', str(Path(sys.argv[1]) / 'installer' / 'ah.py'), 'verify', '--bogus'], "
                 "Path.cwd(), show=True)\nexcept Refusal as error:\n print(error)\n"
                 "kit = {'dependencies': [{'name': 'nope', 'need': 'required', 'source': 'global.json решения', "
                 "'probe': ['harness-smoke-nope', '--version']}]}\n"
                 "print(verify.tools(kit, {})[0].text)")
        lines = run([sys.executable, "-c", probe, str(self.kit)], self.work).stdout.strip().splitlines()
        self.check(msg("smoke_failure_texts"),
                   lines[-2:] == [kit_msg("upgrade_step_failed", "ah.py verify", kit_msg("upgrade_step_above")),
                                  kit_msg("verify_tool_source", "nope", "global.json решения")])

    def kit_entry(self) -> None:
        """Свой файл проекта в папке комплекта apply называет. .gitignore Spec Kit лежит файлом, не ссылкой."""
        ignore = self.repo / ".specify" / ".gitignore"
        self.check(msg("smoke_gitignore_file"), not (self.repo / ".specify").is_dir() or (ignore.is_file() and not ignore.is_symlink()))
        head = run(["git", "rev-parse", "HEAD"], self.repo).stdout.strip()
        self.write(".harness/scripts/own/check.py", "print('own')\n")
        self.write("tools/own.py", "print('own')\n")
        self.commit("chore: свои скрипты проекта")
        done = run(self.apply(), self.repo)
        self.check(msg("smoke_own_in_kit"), done.returncode == 0 and ".harness/scripts/own/check.py" in done.stdout
                   and "tools/own.py" not in done.stdout)
        run(["git", "reset", "-q", "--hard", head], self.repo)
        self.restore()

    def retired_kept(self) -> None:
        """Файл комплекта, которого новая версия не ставит, apply снимает, а файл с правкой команды оставляет и
        называет. Значения списков JSON, которые комплект перестал ставить, apply снимает, а значения проекта
        оставляет. Умолчания комплекта в манифесте apply снимает."""
        head = run(["git", "rev-parse", "HEAD"], self.repo).stdout.strip()
        state = self.read_json(INSTALLED_FILES)
        for name, text in (("same", "# прежний файл\n"), ("edited", "# прежний файл\n")):
            self.write(f".cursor/RETIRED-{name}.md", text)
            state[f".cursor/RETIRED-{name}.md"] = {"role": "managed", "module": "core", "sha256": sha256(text.encode("utf-8"))}
        self.write(".cursor/RETIRED-edited.md", "# прежний файл с правкой команды\n")
        claude = ".claude/settings.json"
        shipped = {"/permissions/ask": ["Bash(git push --force*)"],
                   "/permissions/deny": ["Read(./" + SETTINGS + ")", "Bash(git add -A*)"]}
        settings = self.read_json(claude)
        settings["permissions"] = {**settings["permissions"], "ask": shipped["/permissions/ask"],
                                   "deny": [*shipped["/permissions/deny"], "Bash(smoke-own-deny)"]}
        settings["permissions"]["allow"] = [*settings["permissions"].get("allow", []), "Bash(smoke-own-allow)"]
        self.write_json(claude, settings)
        lists = state[claude].setdefault("lists", {})
        for key, values in shipped.items():
            lists[key] = [*lists.get(key, []), *(value for value in values if value not in lists.get(key, []))]
        self.write_json(INSTALLED_FILES, state)
        project = self.read_json(PROJECT)
        project["modules"]["agents"]["settings"] = {"cli": catalog()["modules"]["agents"]["settings"]["cli"]["default"]}
        self.write_json(PROJECT, project)
        self.commit("chore: файлы прежней версии комплекта")
        done = run(self.apply(), self.repo)
        self.check(msg("smoke_retired_kept"), done.returncode == 0 and not (self.repo / ".cursor/RETIRED-same.md").exists()
                   and (self.repo / ".cursor/RETIRED-edited.md").is_file() and ".cursor/RETIRED-edited.md" in done.stdout
                   and kit_msg("state_retired_kept") in done.stdout)
        permissions = self.read_json(claude)["permissions"]
        self.check(msg("smoke_lists_dropped"), "ask" not in permissions
                   and "Bash(smoke-own-allow)" in permissions.get("allow", [])
                   and permissions["deny"] == ["Read(./" + SETTINGS + ")", "Bash(smoke-own-deny)"])
        self.check(msg("smoke_manifest_trimmed"), "settings" not in self.read_json(PROJECT)["modules"]["agents"])
        run(["git", "reset", "-q", "--hard", head], self.repo)
        self.restore()
        self.retired_layer()

    def retired_layer(self) -> None:
        """Заготовку слоя проекта, которую комплект снял, а установка записала без хеша, apply снимает по хешу
        каталога retired и с переводами строк CRLF. Свой файл проекта по снятому пути без записи установки
        apply не трогает и не называет. Правленую заготовку verify называет ошибкой с заменой, как и вызов
        снятого пути комплекта из скрипта проекта."""
        head = run(["git", "rev-parse", "HEAD"], self.repo).stdout.strip()
        retired, script, own = ".harness/project/area-map.json", ".harness/project/ci/check/10-areas.sh", ".agents/skills/README.md"
        state = self.read_json(INSTALLED_FILES)
        state[retired] = {"role": "seed", "module": "core"}
        state.pop(own, None)
        self.write_json(INSTALLED_FILES, state)
        shipped = (KIT / "tools" / "fixtures" / "retired" / "area-map.json").read_bytes()
        (self.repo / retired).write_bytes(shipped.replace(b"\n", b"\r\n"))
        self.write(own, "# Скиллы проекта\n")
        self.commit("chore: заготовка прежней версии комплекта")
        done = run(self.apply(), self.repo)
        self.check(msg("smoke_retired_seed"), done.returncode == 0 and not (self.repo / retired).exists()
                   and (self.repo / own).is_file() and own not in done.stdout)
        self.write(retired, "{}\n")
        self.write(script, "#!/bin/bash\npython3 \"$(git rev-parse --show-toplevel)/.harness/kit/scripts/check/areas.py\" \"$@\"\n")
        self.expect(msg("smoke_retired_layer"), self.harness("verify", "--no-gates"), 1,
                    reason=kit_msg("verify_retired", retired, kit_msg("retired_area_map")))
        self.expect(msg("smoke_kit_reference"), self.harness("verify", "--no-gates"), 1,
                    reason=kit_msg("verify_kit_reference", script, 2, ".harness/kit/scripts/check/areas.py"))
        run(["git", "reset", "-q", "--hard", head], self.repo)
        self.restore()

    def hook_modes(self) -> None:
        """Вне конвейера git-хуки комплекта ничего не проверяют и стартуют без bash в PATH; в копии задачи
        свой набор хуков, и commit-msg проверяет формат."""
        if not shutil.which("sh") or os.name == "nt":
            return
        bare = self.work / "bare-path"
        bare.mkdir(exist_ok=True)
        for tool in ("git", "sh", "dirname", "basename"):
            found = shutil.which(tool)
            if found and not (bare / tool).exists():
                (bare / tool).symlink_to(found)
        head = run(["git", "rev-parse", "HEAD"], self.repo).stdout.strip()
        plain = {"PATH": str(bare)}
        committed = run(["git", "commit", "-q", "--allow-empty", "-m", "не по формату"], self.repo, plain)
        switched = run(["git", "checkout", "-q", "-b", "smoke-plain"], self.repo, plain)
        back = run(["git", "checkout", "-q", "-"], self.repo, plain)
        run(["git", "branch", "-q", "-D", "smoke-plain"], self.repo)
        run(["git", "reset", "-q", "--hard", head], self.repo)
        quiet = all(done.returncode == 0 and not done.stderr.strip() for done in (committed, switched, back))
        self.check(msg("smoke_hooks_clone"), quiet and run(["git", "config", "--local", "--get", "core.hooksPath"],
                                                            self.repo).stdout.strip() == GITHOOKS)
        tree = self.work / "task-hooks"
        run(["git", "worktree", "add", "-q", "-b", "smoke-task-hooks", str(tree), "HEAD"], self.repo)
        try:
            probe = ("import sys; from pathlib import Path; sys.path.insert(0, '.harness/kit/scripts'); import script_paths; "
                     "from task_workspace import Workspace; Workspace('.').placed(Path(sys.argv[1]))")
            placed = run([sys.executable, "-c", probe, str(tree)], self.repo)
            refused = run(["git", "commit", "-q", "--allow-empty", "-m", "не по формату"], tree)
            accepted = run(["git", "commit", "-q", "--allow-empty", "-m", "chore: проверка хуков копии задачи"], tree)
            own = run(["git", "config", "--worktree", "--get", "core.hooksPath"], tree).stdout.strip()
            self.check(msg("smoke_hooks_task"), placed.returncode == 0 and own == GITHOOKS + "/task"
                       and refused.returncode != 0 and accepted.returncode == 0
                       and run(["git", "config", "--local", "--get", "core.hooksPath"], self.repo).stdout.strip() == GITHOOKS)
        finally:
            run(["git", "worktree", "remove", "--force", str(tree)], self.repo)
            run(["git", "branch", "-q", "-D", "smoke-task-hooks"], self.repo)

    def trusted_copy(self) -> None:
        """Дерево головы PR получает копию доверенной сборки, а не ссылку на нее: правка в дереве не доходит
        до общей сборки, а свой .harness/kit головы заменяется."""
        tree = self.work / "trusted-tree"
        run(["git", "worktree", "add", "-q", "--detach", str(tree), "HEAD"], self.repo)
        try:
            if (tree / ".harness/kit").is_symlink():
                (tree / ".harness/kit").unlink()
            (tree / ".harness/kit").mkdir(parents=True, exist_ok=True)
            (tree / ".harness/kit/planted.txt").write_text("голова\n", encoding="utf-8")
            probe = ("import sys; sys.path.insert(0, '.harness/kit/scripts'); import ci_common; "
                     "ci_common.place_trusted(sys.argv[1])")
            done = run([sys.executable, "-c", probe, str(tree)], self.repo)
            kit = tree / ".harness/kit"
            hook = kit / "hooks" / "agent-gate.py"
            copied = done.returncode == 0 and kit.is_dir() and not kit.is_symlink() and hook.is_file() \
                and not (kit / "planted.txt").exists()
            if copied:
                hook.write_text("# правка головы\n", encoding="utf-8")
            self.check(msg("smoke_trusted_copy"), copied and (self.repo / HOOKED).read_text(encoding="utf-8") != "# правка головы\n")
        finally:
            run(["git", "worktree", "remove", "--force", str(tree)], self.repo)

    def test_texts(self) -> None:
        """Литералы каталога e2e вне правила реестра, ключ, который зовет только скрипт e2e, используется; литерал вне
        каталога тестов правило проверяет."""
        gate = [sys.executable, ".harness/kit/scripts/check/check-text-registry.py"]
        self.write("e2e/fixtures/routes.ts", 'export const routes = ["Главная"];\n')
        self.write("scripts/messages.env", "MSG_smoke_e2e_up='Стенд поднят'\n")
        self.write("scripts/e2e/up.sh", "#!/usr/bin/env bash\n. .harness/kit/lib/messages.sh\nmsg smoke_e2e_up\n")
        run(["git", "add", "--", "e2e", "scripts"], self.repo)
        self.expect(msg("smoke_registry_tests"), gate)
        self.write("tools/labels.ts", 'export const label = "Общий";\n')
        run(["git", "add", "--", "tools/labels.ts"], self.repo)
        self.expect(msg("smoke_registry_tests_shared"), gate, -1, reason="tools/labels.ts")
        self.restore()

    def violations(self) -> None:
        self.test_texts()
        self.failure_texts()
        self.line_endings()
        self.push_line_endings()
        self.unquoted_paths()
        self.windows_paths()
        run(["git", "config", "--unset", "core.hooksPath"], self.repo)
        self.expect(msg("smoke_install_hooks"), [sys.executable, str(self.repo / LOADER), "install"])
        self.check(msg("smoke_install_hooks_path"),
                   run(["git", "config", "--get", "core.hooksPath"], self.repo).stdout.strip() == GITHOOKS)
        # На Windows chmod бит не снимает, и сценарий там ничего не проверил бы.
        if POSIX_MODES:
            hook = ".harness/kit/githooks/run/pre-push"
            (self.repo / hook).chmod(0o644)
            self.expect(msg("smoke_apply_again"), self.apply())
            self.check(msg("smoke_exec_restored"), os.access(self.repo / hook, os.X_OK) and self.clean())
        self.trusted_copy()
        self.kit_entry()
        self.hook_modes()
        self.retired_kept()
        hook = ".harness/hooks/python.cmd"
        run(["git", "config", "core.fileMode", "false"], self.repo)
        run(["git", "update-index", "--chmod=-x", "--", hook], self.repo)
        self.expect(msg("smoke_apply_again"), self.apply())
        mode = index_modes(self.repo).get(hook)
        run(["git", "config", "--unset", "core.fileMode"], self.repo)
        self.check(msg("smoke_index_mode_restored"), mode == "100755" and self.clean())
        release = ".github/workflows/release.yml"
        run(["git", "rm", "-q", "--cached", "--", release], self.repo)
        self.write(".git/info/exclude", "[Rr]elease.yml\n")
        done = run(self.harness("verify", "--no-gates"), self.repo)
        self.check(msg("smoke_kit_excluded_locally"), "info/exclude" not in done.stdout + done.stderr)
        self.write(".gitignore", self.read(".gitignore") + "[Rr]elease.yml\n")
        self.expect(msg("smoke_kit_ignored"), self.harness("verify", "--no-gates"), -1, reason=release)
        self.write(".git/info/exclude", "")
        self.restore()
        run(["git", "rm", "-q", "-r", "--cached", "--", "docs"], self.repo)
        self.write(".gitignore", self.read(".gitignore") + "/docs\n")
        done = run(self.harness("verify", "--no-gates"), self.repo)
        self.check(msg("smoke_seed_ignored"), "docs/README.md" not in done.stdout + done.stderr)
        self.expect(msg("smoke_apply_ignored"), self.apply())
        self.check(msg("smoke_seed_ignored_absent"), (self.repo / "docs/README.md").is_file())
        self.restore()
        workflow = ".github/workflows/check.yml"
        self.write(workflow, self.read(workflow) + "# smoke-managed-edit\n")
        self.expect(msg("smoke_managed_gate"), [sys.executable, ".harness/kit/scripts/check/check-harness-files.py"], -1,
                    reason="project-check.yml")
        self.expect(msg("smoke_managed_verify"), self.harness("verify", "--no-gates"), -1, reason="project-check.yml")
        self.restore()
        self.write(EDITED, retitle(self.read(EDITED), "smoke-project"))
        self.commit("docs: правка проекта в заготовке")
        self.expect(msg("smoke_apply_again"), self.apply())
        self.check(msg("smoke_edit_overwritten"), self.read(EDITED) == (self.installed / "payload" / EDITED).read_text(encoding="utf-8"))
        self.commit("chore: правка файла комплекта")
        if "dotnet" in self.adapters:
            (self.repo / "src" / "global.json").unlink()
            self.expect(msg("smoke_no_global_json"), self.harness("verify", "--no-gates"), -1, reason="src/global.json")
            self.restore()
            sdk = self.read_json("src/global.json")
            del sdk["sdk"]["version"]
            self.write_json("src/global.json", sdk)
            self.expect(msg("smoke_sdk_unpinned"), self.harness("verify", "--no-gates"), -1, reason="sdk.version -")
            self.restore()
        self.write(".gitlab-ci.yml", "stages:\n  - build\n\nbuild:\n  stage: build\n  script: [\"true\"]\n")
        self.expect(msg("smoke_foreign_gitlab_ci"), [sys.executable, ".harness/kit/scripts/check/check-pipeline.py"])
        self.restore()
        docs = [sys.executable, ".harness/kit/scripts/check/check-agent-files.py"]
        self.write(".cursor/rules/team/legacy.mdc", "---\ndescription: smoke\nalwaysApply: true\n---\n\n# smoke\n")
        self.expect(msg("smoke_nested_rule"), docs, -1, reason=".cursor/rules/team/legacy.mdc")
        self.restore()
        self.write(".cursor/rules/team/harness-own.mdc", "---\ndescription: smoke\nalwaysApply: true\n---\n\n# smoke\n")
        run([sys.executable, ".harness/kit/lib/agent_links.py", "."], self.repo)
        self.check(msg("smoke_nested_rule_kept"), (self.repo / ".cursor/rules/team/harness-own.mdc").is_file())
        self.expect(msg("smoke_nested_rule_prefixed"), docs, -1, reason=".cursor/rules/team/harness-own.mdc")
        (self.repo / ".cursor/rules/team/harness-own.mdc").unlink()
        self.restore()
        self.write(".agents/rules/legacy.mdc", "# smoke\n")
        self.expect(msg("smoke_cursor_agents_rule"), docs, -1, reason=".agents/rules/legacy.mdc")
        self.restore()
        self.rules_moved(docs)
        gate = ".harness/kit/scripts/check/check-adr-refs.py"
        (self.repo / gate).unlink()
        self.expect(msg("smoke_missing_gate"), self.harness("verify", "--no-gates"), -1, reason=gate)
        self.restore()
        manifest = self.read_json(PROJECT)
        manifest["rules"] = {"adr-reference": {"off": {}}}
        self.write_json(PROJECT, manifest)
        self.expect(msg("smoke_silent_disable"), self.harness("verify", "--no-gates"), -1, reason="adr-reference")
        self.restore()
        manifest = self.read_json(PROJECT)
        self.write("tools/smoke-rule.py", "print('smoke')\n")
        manifest["rules"] = {"smoke-project-rule": {"doc": "README.md", "gate": "tools/smoke-rule.py",
                                                    "command": [sys.executable, "tools/smoke-rule.py"]}}
        self.write_json(PROJECT, manifest)
        self.expect(msg("smoke_project_rule"), [sys.executable, ".harness/kit/scripts/check/check-all.py", "--base", self.base, "--list"],
                    reason="smoke-project-rule")
        self.restore()

    def rules_moved(self, docs: list[str]) -> None:
        """Правило из одной ссылки, длинное правило и копия документа проходят гейт; правило Cursor из подкаталога переносится в тот же подкаталог без правки текста."""
        front = "---\ndescription: smoke\nglobs: \"**/*\"\nalwaysApply: true\npaths:\n  - \"**/*\"\n---\n\n"
        self.write("docs/team-rule.md", "# Правило команды\n\nКаждая правка несет тест на бизнес-правило.\n")
        self.write(".agents/rules/team.md", front + "# Правило команды\n\nПрочитай и соблюдай [правило](../../docs/team-rule.md).\n")
        manifest = self.read_json(PROJECT)
        manifest["rules"] = {"team-rule": {"doc": "docs/team-rule.md"}}
        self.write_json(PROJECT, manifest)
        self.commit("docs: правило-указатель")
        self.expect(msg("smoke_pointer_rule"), docs)
        self.write(".cursor/rules/team/legacy.mdc", "---\ndescription: \"smoke: правило\"\nglobs: README.md,**/legacy*.mdc,"
                   ".cursor/skills/team-skill/**\nalwaysApply: false\nowner:\n  team: smoke  # владелец\n---\n\n"
                   "# Старое правило\n\n" + "README проекта пишется по-русски коротко и по делу. " * 6
                   + "Тесты - по [правилу команды](../../../docs/team-rule.md). Найди все `.mdc` в `.cursor/rules/`.\n")
        (self.repo / ".cursor/rules/team").mkdir(parents=True, exist_ok=True)
        (self.repo / ".cursor/rules/team/windows.mdc").write_bytes(
            "---\r\ndescription: smoke\r\nglobs: README.md\r\nalwaysApply: false\r\n---\r\n\r\n# Windows\r\n".encode())
        self.write(".claude/rules/team/flow.md", "---\npaths: [\"README.md\", \"docs/**\"]\n---\n\n# Поток\n")
        self.write(".cursor/rules/team/plain.mdc", "---\ndescription: smoke\nalwaysApply: false\n---\n\n# Без матчеров\n")
        self.write(".cursor/rules/правило.mdc", "---\ndescription: smoke\nalwaysApply: false\n---\n\n# Правило\n")
        self.write(".cursor/skills/team-skill/SKILL.md", "---\nname: team-skill\ndescription: smoke\n---\n\n"
                   "# smoke\n\nПравило - [legacy.mdc](../../rules/team/legacy.mdc), путь `.cursor/rules/team/legacy.mdc`,"
                   " имя legacy.mdc, скиллы в `.cursor/skills`.\n")
        self.commit("docs: правило и скилл в каталогах Cursor")
        junction = self.repo / ".claude/skills"
        if os.path.lexists(junction):
            junction.unlink()
        shutil.copytree(self.repo / ".agents/skills", junction)
        self.expect(msg("smoke_rules_junction"), [sys.executable, "-c", JUNCTION, str(junction),
                    ".harness/kit/scripts/agent/agent-rules.py", "--dry-run"], reason=".agents/rules/team/legacy.md")
        shutil.rmtree(junction)
        self.check(msg("smoke_rules_dry_run_kept"), (self.repo / ".cursor/rules/team/legacy.mdc").is_file())
        self.write(".codex/skills/plain/SKILL.md", "---\nname: plain\ndescription: smoke\n---\n\n# Скилл\n")
        self.expect(msg("smoke_rules_skill_clash"), [sys.executable, ".harness/kit/scripts/agent/agent-rules.py", "--dry-run"],
                    1, reason=".agents/skills/plain")
        shutil.rmtree(self.repo / ".codex/skills")
        self.expect(msg("smoke_rules_moved"), self.harness("install"), reason="-> .agents/skills/plain/SKILL.md")
        plain = self.read(".agents/skills/plain/SKILL.md")
        self.check(msg("smoke_rules_requested"), plain.startswith('---\nname: plain\ndescription: "smoke"\n---\n\n# Без матчеров')
                   and not (self.repo / ".agents/rules/team/plain.md").exists()
                   and self.read(".agents/skills/правило/SKILL.md").startswith("---\nname: правило\n"))
        windows = (self.repo / ".agents/rules/team/windows.md").read_bytes()
        self.check(msg("smoke_rules_front_kept"), windows.count(b"---\r\n") == 2 and b'  - "README.md"\r\n' in windows
                   and '  - "docs/**"\n' in self.read(".agents/rules/team/flow.md"))
        self.check(msg("smoke_rules_manifest"), self.read_json(PROJECT)["rules"]["team-rule"]["doc"] == "docs/team-rule.md")
        pointer = self.read(".agents/rules/team.md")
        moved = self.read(".agents/rules/team/legacy.md")
        self.check(msg("smoke_rules_nested_links"), all(
            (self.repo / link).is_symlink() and (self.repo / link).resolve() == (self.repo / ".agents/rules/team/legacy.md").resolve()
            and run(["git", "check-ignore", "-q", link], self.repo).returncode == 0
            for link in (".claude/rules/team/harness-legacy.md", ".cursor/rules/team/harness-legacy.mdc")))
        skill = self.read(".agents/skills/team-skill/SKILL.md")
        self.check(msg("smoke_rules_full_text"), "](../../docs/team-rule.md)" in pointer
                   and (self.repo / "docs/team-rule.md").exists() and "paths:\n  - \"README.md\"" in moved
                   and "](../../../docs/team-rule.md)" in moved and not (self.repo / ".cursor/rules/team/legacy.mdc").exists()
                   and "Найди все `.md` в `.agents/rules/`." in moved
                   and "# Старое правило\n\n" + "README проекта пишется по-русски коротко и по делу. " * 6 in moved
                   and 'description: "smoke: правило"\n' in moved and "owner:\n  team: smoke  # владелец\n" in moved
                   and moved.count("---\n") == 2)
        self.write(".agents/rules/team.md", front + "# Правило команды\n\n"
                   "- Добавляй тест на каждое бизнес-правило, которое меняет правка.\n"
                   "- Тест проверяет поведение через публичный вход модуля, а не внутренние поля.\n"
                   "- Не оставляй правку без теста, если она меняет расчет цены, остатков или доступов.\n"
                   "- Не снимай упавший тест, чтобы пройти проверку: чини код или договорись о правке требования.\n\n"
                   "Подробности и примеры - [правило команды](../../docs/team-rule.md).\n")
        rule = self.read(".agents/rules/team.md")
        self.expect(msg("smoke_rule_requirements"), docs)
        self.write(".agents/rules/team.md", rule + "\n".join(f"- Требование {number}." for number in range(120)) + "\n")
        self.expect(msg("smoke_rule_too_long"), docs)
        self.write(".agents/rules/team.md", rule)
        self.write("docs/team-rule.md", self.read("docs/team-rule.md") + "\n" + rule.split("---\n", 2)[2].rsplit("\n\n", 1)[0] + "\n")
        self.expect(msg("smoke_rule_copy"), docs)
        self.write("docs/team-rule.md", "# Правило команды\n\nКаждая правка несет тест на бизнес-правило.\n")
        self.check(msg("smoke_rules_traces"), "[legacy.md](../../rules/team/legacy.md)" in skill
                   and "`.agents/rules/team/legacy.md`" in skill and "имя legacy.md," in skill and "`.agents/skills`" in skill
                   and "legacy.mdc" not in skill and ".cursor/" not in moved
                   and '  - "**/legacy*.mdc"' not in moved and '  - ".agents/rules/team/legacy.md"' in moved
                   and '  - ".agents/skills/team-skill/**"' in moved)
        self.expect(msg("smoke_rules_moved_check"), docs)
        self.expect(msg("smoke_apply_again"), self.apply())
        self.commit("docs: правила и скиллы перенесены в .agents")
        self.write(".gitignore", self.read(".gitignore") + "/vendor-src/\n")
        self.write("vendor-src/lib/b.cs", "// smoke\n")
        self.write(".agents/rules/team/legacy.md", moved + "\nСм. `.cursor/rules/team/gone.mdc`, `vendor-src/lib/a.cs`.\n")
        self.expect(msg("smoke_code_path_dead"), docs, -1, reason="`.cursor/rules/team/gone.mdc`")
        done = run(docs, self.repo)
        self.check(msg("smoke_code_path_ignored"), "vendor-src" not in done.stdout)
        self.restore()
        self.write(".agents/rules/team/legacy.md", moved + "\nСм. [other.md](../../../docs/team-rule.md).\n")
        self.expect(msg("smoke_link_text_other"), docs, -1, reason="[other.md]")
        self.restore()
        self.write(".agents/skills/team-skill/SKILL.md", skill + "\nСм. `.cursor/rules/team/gone.mdc`, [other.md](gone.md),"
                   " `SmokeGoneType.SmokeGoneMethod()`.\n")
        live = self.read_json(PROJECT)
        docs_entry = live.setdefault("docs", {})
        docs_entry["liveDocPrefixes"] = [*docs_entry.get("liveDocPrefixes", []), ".agents/skills/"]
        self.write_json(PROJECT, live)
        gates = [docs, [sys.executable, ".harness/kit/scripts/check/check-docs.py", "--area", "docs", "--retired-specs"],
                 [sys.executable, ".harness/kit/scripts/check/check-doc-symbols.py", "--all"],
                 [sys.executable, ".harness/kit/scripts/check/check-adr-refs.py"]]
        for gate in gates:
            self.expect(msg("smoke_skills_unchecked"), gate)
        self.restore()
        self.write(".agents/rules/team/legacy.md", moved.replace('".agents/skills/team-skill/**"', '".cursor/skills/team-skill/**"'))
        self.expect(msg("smoke_rule_dead_matcher"), docs, -1, reason=".cursor/skills/team-skill/**")
        self.restore()

    def update(self) -> None:
        version = following(self.kit)
        newer = variant(self.kit, self.work, version, lambda text: text + "\nsmoke-kit-line\n")
        self.write(EDITED, retitle(self.read(EDITED), "smoke-project"))
        self.commit("docs: правка проекта в заготовке")
        self.upgrade(msg("smoke_update"), newer)
        self.check(msg("smoke_update_kit_version"), self.read(EDITED) == (newer / "payload" / EDITED).read_text(encoding="utf-8"))
        changed = run(["git", "status", "--porcelain", "--untracked-files=all"], self.repo).stdout.splitlines()
        self.check(msg("smoke_update_lock_only"), [line[3:] for line in changed] == [LOCK])
        self.commit(f"chore: установка комплекта {version}")
        self.settled("update")
        rebuilt = variant(newer, self.work / "rebuilt", version, lambda text: text)
        shipped = json.loads((rebuilt / KIT_MANIFEST).read_text(encoding="utf-8"))
        shipped["digest"] = sha256(b"smoke-rebuilt")
        (rebuilt / KIT_MANIFEST).write_text(json_text(shipped), encoding="utf-8", newline="\n")
        notice = kit_msg("apply_same_version", version, "\0", "\0").split("\0")[0]
        self.upgrade(msg("smoke_same_version"), rebuilt, reason=notice)
        self.commit(f"chore: пересборка комплекта {version}")
        self.reconfigure()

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

    def reconfigure(self) -> None:
        """Правка манифеста без apply - отказ verify и гейта конвейера; apply рендерит новое значение."""
        project = self.read_json(PROJECT)
        project["git"]["releaseBranch"] = "smoke-release"
        self.write_json(PROJECT, project)
        moved = kit_msg("verify_manifest_moved", "\0", "\0", "\0").split("\0")[1]
        self.expect(msg("smoke_manifest_moved"), self.harness("verify", "--no-gates"), -1, reason=moved)
        self.expect(msg("smoke_manifest_moved_gate"), [sys.executable, ".harness/kit/scripts/check/check-pipeline.py"], -1,
                    reason=PROJECT)
        self.expect(msg("smoke_apply_again"), self.apply(self.installed))
        self.check(msg("smoke_reconfigure"), "smoke-release" in self.read(".harness/kit/CONTRIBUTING.md"))
        self.expect(msg("smoke_reconfigure_verify"), self.harness("verify", "--no-gates"))
        self.restore()

    def node(self) -> None:
        app, path = self.repo / "apps/web", "apps/web/eslint.config.js"
        gate = [sys.executable, ".harness/kit/scripts/check/check-node-adapter.py"]
        self.plant("leak.ts", "apps/web/src/domain/leak.ts")
        self.expect(msg("smoke_node_boundary"), ["npm", "run", "check"], -1, app, "no-restricted-imports")
        self.restore()
        config = self.read(path)
        weakened = '...required, "@typescript-eslint/no-misused-promises": ["error", { checksVoidReturn: false }]'
        replaced = '  { files: ["src/**/*.ts"], rules: { "no-restricted-imports": ["error", { paths: ["fs"] }] } },\n);'
        narrow = '  { files: ["src/domain/price.ts"], rules: { "no-restricted-imports": "off" } },\n);'
        for name, old, new, reason in (
            (msg("smoke_node_wiring"), "...required", "", "no-floating-promises"),
            (msg("smoke_node_options"), "...required", weakened, "no-misused-promises"),
            (msg("smoke_node_imports"), "\n);", "\n" + replaced, "no-restricted-imports"),
            (msg("smoke_node_layer_file"), "\n);", "\n" + narrow, "apps/web/src/domain/price.ts"),
            (msg("smoke_node_layers"), "    layers: [", "    layers: [], unused: [", "layerBoundaries"),
            (msg("smoke_node_source"), 'name: "domain"', 'name: "domian"', "apps/web/src/domian/"),
        ):
            self.write(path, config.replace(old, new))
            self.expect(name, gate, -1, reason=reason)
            self.restore()
        # Гейт видит исходники по индексу git: незакоммиченный файл добавляется в него на время пробы.
        lost = "apps/web/src/domain/lost.mts"
        self.write(path, config.replace("src/**/*.{ts,tsx,mts,cts}", "src/**/*.ts"))
        self.plant("lost.mts", lost)
        run(["git", "add", "--", lost], self.repo)
        self.expect(msg("smoke_node_mts"), gate, -1, reason=lost)
        self.restore()
        self.write("tools/build.mjs", "export const build = 1;\n")
        run(["git", "add", "--", "tools/build.mjs"], self.repo)
        own, aside = app / "node_modules", app / "node_modules.own"
        if own.exists():
            own.rename(aside)
        (self.repo / "node_modules").rename(own)
        try:
            self.expect(msg("smoke_integrity_outside_apps"),
                        [sys.executable, ".harness/kit/scripts/check/check-diagnostic-integrity.py", "--base", "HEAD"])
        finally:
            own.rename(self.repo / "node_modules")
            if aside.exists():
                aside.rename(own)
        self.restore()

    def dotnet(self) -> None:
        """Проект .NET без своих анализаторов: журнал SARIF блока комплекта ловит предупреждение компилятора."""
        solution = self.repo / "src"
        self.plant("Unused.cs", "src/Modules/Sample/Sample.Domain/Shared/Services/Unused.cs")
        run(["dotnet", "build", "Sample.slnx", "-c", "Release"], solution)
        self.expect(msg("smoke_dotnet_diagnostics"), [sys.executable, ".harness/kit/scripts/check/check-build-diagnostics.py",
                                                       "--configuration", "Release", "--solution", "src/Sample.slnx"], -1, reason="CS0168")
        self.restore()
        targets = "src/Directory.Build.targets"
        text = self.read(targets)
        start, stop = block_of(text, *markers(targets, "dotnet"))
        self.write(targets, text[:start] + text[stop:])
        self.expect(msg("smoke_apply_again"), self.apply(self.installed))
        self.check(msg("smoke_dotnet_wiring"), block_of(self.read(targets), *markers(targets, "dotnet")) is not None)
        self.restore()
        self.kit_weakening()
        self.integrity_packaging()

    def integrity_packaging(self) -> None:
        """NoWarn с кодами NuGet и содержимое шаблона dotnet new гейт целостности диагностики не отклоняет."""
        gate = [sys.executable, ".harness/kit/scripts/check/check-diagnostic-integrity.py", "--base", self.installed_head]
        late = ('<Project>\n  <Target Name="Late" BeforeTargets="CoreCompile">\n    <ItemGroup>\n'
                '      <Compile Include="Extra.cs" />\n    </ItemGroup>\n  </Target>\n</Project>\n')
        self.write("templates/Pack.csproj", '<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup>\n'
                   "    <NoWarn>$(NoWarn);NU5128</NoWarn>\n  </PropertyGroup>\n</Project>\n")
        self.write("templates/content/Module/.template.config/template.json", '{"identity": "Smoke.Module"}\n')
        self.write("templates/content/Module/Module.targets", late)
        self.expect(msg("smoke_integrity_packaging"), gate)
        self.write("templates/Pack.csproj", self.read("templates/Pack.csproj").replace("NU5128", "NU5128;CS1591"))
        self.expect(msg("smoke_integrity_nowarn_code"), gate, -1, reason="templates/Pack.csproj")
        self.restore()
        self.write("src/Late.targets", late)
        self.expect(msg("smoke_integrity_late_compile"), gate, -1, reason="src/Late.targets")
        self.restore()

    def forge_required(self) -> None:
        """Поставщик кода обязателен: установка без notifications не ставит рассылку, а манифест с выключенным forge
        apply отклоняет с именем модуля."""
        self.bootstrap()
        if not self.configure(msg("smoke_forge_configure"), SMOKE_ANSWERS[0]):
            return
        self.check(msg("smoke_notify_absent"), not (self.repo / ".harness/kit/notify").exists())
        self.commit("chore: установка комплекта")
        project = self.read_json(PROJECT)
        project["modules"]["forge"] = {"off": {"reason": msg("smoke_off_reason")}}
        self.write_json(PROJECT, project)
        self.expect(msg("smoke_forge_required"), self.apply(), -1, reason="modules.forge")

    def gitlab_jira(self) -> None:
        """Код и CI в GitLab, задачи в Jira: файлы GitHub не ставятся, ветка и запрос называют задачу ключом Jira."""
        self.bootstrap("git@gitlab.example.com:acme/platform/smoke.git")
        answers = (SMOKE_ANSWERS[0], "modules.forge=gitlab",
                   "modules.forge.extensions.gitlab.settings.project=acme/platform/smoke",
                   "modules.forge.extensions.gitlab.settings.url=https://gitlab.example.com", "modules.tracker=jira",
                   "modules.tracker.extensions.jira.settings.url=https://example.atlassian.net",
                   "modules.tracker.extensions.jira.settings.projects=PROJ", *GITLAB_ANSWERS)
        if not self.configure(msg("smoke_gitlab_configure"), *answers):
            return
        include = self.read(".gitlab-ci.yml")
        self.check(msg("smoke_gitlab_files"), (self.repo / GITLAB_CI).is_file()
                   and not (self.repo / ".github" / "workflows").exists()
                   and all(f"local: .gitlab/ci/{name}.yml" in include for name in GITLAB_PIPELINES))
        self.check(msg("smoke_gitlab_runners"), 'tags: ["docker"]' in self.read(".gitlab/ci/review-round.yml")
                   and "tags: []" in self.read(GITLAB_CI))
        self.check(msg("smoke_stand_servers"), self.agent_mcp("production", url=SMOKE_STAND_URL))
        self.check(msg("smoke_lsp_absent"), not self.agent_mcp("lsp", every=False)
                   and "lsp" not in self.read_json(".mcp.json").get("mcpServers", {})
                   and not (self.repo / LSP_CONFIG).exists())
        self.commit("chore: установка комплекта")
        self.expect(msg("smoke_gitlab_verify"), self.harness("verify"))
        self.settled("gitlab+jira")
        self.gitlab_workflow()
        link = [sys.executable, ".harness/kit/scripts/check/check-pr-issue-link.py"]
        branch = {"PR_BRANCH": "feat/PROJ-12-login", "PR_NUMBER": ""}
        self.expect(msg("smoke_jira_unlinked"), link, -1, reason="PROJ-12", env={**branch, "PR_BODY": "Closes OTHER-3"})
        self.expect(msg("smoke_jira_linked"), link, env={**branch, "PR_BODY": "Closes PROJ-12"})
        run(["git", "checkout", "-q", "-b", "feat/PROJ-7-cart"], self.repo)
        self.write(".git/smoke-message", "feat: вход в корзину\n")
        run(["bash", ".harness/kit/githooks/run/commit-msg", ".git/smoke-message"], self.repo)
        self.check(msg("smoke_jira_trailer"),
                   "Issue: https://example.atlassian.net/browse/PROJ-7" in self.read(".git/smoke-message"))
        self.write(".git/smoke-message", "Merge branch 'develop' into feat/PROJ-7-cart")
        run(["bash", ".harness/kit/githooks/run/commit-msg", ".git/smoke-message"], self.repo)
        merged = self.read(".git/smoke-message").splitlines()
        self.check(msg("smoke_trailer_apart"), len(merged) > 2 and merged[1] == "" and merged[2].startswith("Issue: "))
        shutil.copytree(KIT / "tests" / "platform", self.repo / ".harness" / "tests", dirs_exist_ok=True)
        self.expect(msg("smoke_jira_close"), [sys.executable, ".harness/tests/tracker-close.py"])
        self.expect(msg("smoke_gitlab_change"), [sys.executable, ".harness/tests/gitlab-change.py"])
        plan = run([sys.executable, ".harness/kit/scripts/pipeline/pipeline-run.py", "plan", "release"], self.repo)
        self.check(msg("smoke_gitlab_release_plan"), plan.returncode == 0 and ".gitlab/ci/harness.yml" in plan.stdout
                   and ".gitlab/ci/release.yml" in plan.stdout and ".github/" not in plan.stdout)

    def gitlab_plain(self) -> None:
        """GitLab без ревью и агента в CI: задания событий и workflow комплекта не ставятся, блок комплекта не несет
        default, и задание проекта на образе без Python в корне .gitlab-ci.yml гейт принимает."""
        self.bootstrap("git@gitlab.example.com:acme/platform/smoke.git")
        answers = (SMOKE_ANSWERS[0], "modules.forge=gitlab", "modules.forge.extensions.gitlab.settings.project=acme/platform/smoke",
                   "modules.forge.extensions.gitlab.settings.url=https://gitlab.example.com")
        if not self.configure(msg("smoke_gitlab_plain_configure"), *answers):
            return
        root, kit = self.read(".gitlab-ci.yml"), self.read(GITLAB_CI)
        self.check(msg("smoke_gitlab_plain_files"), not (self.repo / ".gitlab/ci/events.yml").exists()
                   and "events.yml" not in root and "default:" not in root and "before_script" not in root
                   and "\nworkflow:" not in "\n" + kit and "harness-check:" in kit and ".harness-install:" in kit)
        self.write(".gitlab-ci.yml", root.replace("# project:begin\n",
                                                  "# project:begin\nbuild:\n  image: alpine:3.20\n  script:\n    - echo build\n"))
        self.commit("chore: установка комплекта")
        self.expect(msg("smoke_gitlab_plain_gate"), [sys.executable, ".harness/kit/scripts/check/check-pipeline.py"])
        self.expect(msg("smoke_gitlab_plain_verify"), self.harness("verify"))
        gate = [sys.executable, ".harness/kit/scripts/check/check-pipeline.py"]
        own = self.read(".gitlab-ci.yml")
        self.write(".gitlab-ci.yml", own.replace("# project:begin\n", "# project:begin\nstages: [build]\n\n"))
        self.expect(msg("smoke_gitlab_stages_lost"), gate, -1, reason="test")
        self.write(".gitlab-ci.yml", own.replace("# project:begin\n", "# project:begin\nstages:  # свои\n- build\n- test  # гейты\n\n"))
        self.expect(msg("smoke_gitlab_stages_kept"), gate)
        self.restore()

    def gitlab_workflow(self) -> None:
        """Свой workflow проекта в файле include перекрывает workflow комплекта: apply называет правила, которые
        проект переносит в начало своих rules, check-pipeline.py отказывает без них и принимает с ними."""
        own = ".gitlab/ci/project.yml"
        rules = '  rules:\n    - if: $CI_PIPELINE_SOURCE == "merge_request_event"\n    - when: never\n'
        self.write(own, "workflow:\n" + rules)
        self.write(".gitlab-ci.yml", self.read(".gitlab-ci.yml").rstrip("\n")
                   + f"\n  - local: {own}\n    rules:\n      - if: $HARNESS_PIPELINE == null\n")
        self.commit("ci: свой workflow проекта")
        gate = [sys.executable, ".harness/kit/scripts/check/check-pipeline.py"]
        self.expect(msg("smoke_gitlab_workflow_named"), self.apply(), reason="HARNESS_RELEASE")
        self.expect(msg("smoke_gitlab_workflow_lost"), gate, -1, reason=own)
        kit = "\n".join(self.read(".gitlab/ci/harness.yml").split("workflow:\n", 1)[1].split("\n\n", 1)[0]
                        .splitlines()[1:])
        kept = [line for line in kit.splitlines() if line.strip() != "- when: always"]
        self.write(own, "workflow:\n  rules:\n" + "\n".join(kept) + "\n" + rules.split("\n", 1)[1])
        self.expect(msg("smoke_gitlab_workflow_kept"), gate)
        self.restore()

    def stacked(self, stack: str, absent: tuple[str, ...]) -> None:
        """Проект одного стека: стек из приложения в ответах владельца, адаптер и гейты другого стека не ставятся."""
        self.bootstrap()
        agents = ("cursor",) if stack == "node" else ("claude-code", "codex")
        rule = "---\ndescription: {name}\nglobs: README.md\nalwaysApply: false\n---\n\n# {name}\n\nСм. [{other}]({other}.mdc).\n"
        if "cursor" not in agents:
            for name, other in (("x", "y"), ("y", "x")):
                self.write(f".cursor/rules/a/{name}.mdc", rule.format(name=name, other=other))
            self.write(".agents/rules/b/kept.md", "---\ndescription: kept\nglobs: \"README.md\"\nalwaysApply: false\npaths:\n"
                       "  - \"README.md\"\n---\n\n# kept\n\nСм. [x](../../../.cursor/rules/a/x.mdc).\n")
            self.commit("docs: правила Cursor проекта")
        answers = ["modules.agents=" + ",".join(agents), *stack_answers(self.adapters), *FORGE_ANSWERS, *TOOL_ANSWERS]
        design = "docs/platform/design"
        if stack == "node":
            answers.append('docs={"paths": {"architecture": "%s"}}' % design)
        if not self.configure(msg("smoke_stack_configure", stack), *answers):
            return
        unplaced = self.read_json(INSTALLED_ABSENT)
        self.check(msg("smoke_stack_absent", stack), all(not (self.repo / path).exists() and source_of(path) in unplaced
                                                         for path in absent) and "absent" not in self.read_json(LOCK))
        self.check(msg("smoke_stack_lsp", stack),
                   [server["id"] for server in self.read_json(LSP_CONFIG)["servers"]] == STACK_LSP[stack]
                   and self.agent_mcp("lsp") and ("cursor" not in agents or (self.repo / ".cursor" / "cli.json").is_file())
                   and ("claude-code" not in agents
                        or self.read_json(".claude/settings.json")["env"]["MCP_TIMEOUT"] == "300000"))
        if "node" in self.adapters:
            config = self.read("apps/web/eslint.config.js")
            self.write("apps/web/eslint.config.js", "export default [];\n")
            self.expect(msg("smoke_node_remediation"), self.apply(), reason="apps/web): eslint.config")
            self.write("apps/web/eslint.config.js", config)
        if stack == "node":
            project = self.read_json(PROJECT)
            self.check(msg("smoke_docs_paths"), f"`{design}/<стек>-rules.md`" in self.read(".agents/rules/documentation.md")
                       and project["docs"] == {"paths": {"architecture": design}}
                       and not any("off" in entry for entry in project.get("rules", {}).values()))
            saved = self.read(PROJECT)
            project["docs"]["paths"]["adr"] = "docs/platform/decisions"
            self.write_json(PROJECT, project)
            self.expect(msg("smoke_docs_paths_seed"), self.apply() + ["--dry-run"], reason="docs/platform/decisions/README.md")
            self.write(PROJECT, saved)
        if "cursor" not in agents:
            self.unchosen_rules(rule)
        self.commit("chore: установка комплекта")
        self.expect(msg("smoke_stack_verify", stack), self.harness("verify"))
        self.settled(stack)

    def unchosen_rules(self, rule: str) -> None:
        """Правила в каталоге правил невыбранного агента установка переносит в .agents/rules: .mdc - в .md, ссылки
        между ними и ссылки на них из правил .agents/rules - через корень, поэтому они рабочие и из .agents/rules,
        и по ссылке .claude/rules. Правило, добавленное позже, называет гейт agent-files, а переносит agent-rules.py."""
        docs = [sys.executable, ".harness/kit/scripts/check/check-agent-files.py"]
        moved = {name: f".agents/rules/a/{name}.md" for name in ("x", "y")}
        texts = {name: self.read(path) if (self.repo / path).is_file() else "" for name, path in moved.items()}
        self.check(msg("smoke_cursor_unchosen"), not (self.repo / ".cursor/rules/a").exists()
                   and not (self.repo / ".cursor/rules/harness-text.mdc").exists()
                   and "](../../../.agents/rules/a/y.md)" in texts["x"] and "](../../../.agents/rules/a/x.md)" in texts["y"]
                   and "](../../../.agents/rules/a/x.md)" in self.read(".agents/rules/b/kept.md")
                   and all((self.repo / f".claude/rules/a/harness-{name}.md").resolve() == (self.repo / path).resolve()
                           for name, path in moved.items()))
        self.commit("docs: правила Cursor перенесены")
        self.expect(msg("smoke_rules_unchosen_gate"), docs)
        self.write(".cursor/rules/a/z.mdc", rule.format(name="z", other="x"))
        self.expect(msg("smoke_rule_unchosen"), docs, -1, reason=".cursor/rules/a/z.mdc")
        self.expect(msg("smoke_rules_unchosen_moved"), [sys.executable, ".harness/kit/scripts/agent/agent-rules.py"],
                    reason=".agents/rules/a/z.md")
        run([sys.executable, ".harness/kit/lib/agent_links.py", "."], self.repo)
        self.expect(msg("smoke_rules_unchosen_gate"), docs)

    def node_app(self) -> None:
        """Приложение node в подкаталоге со своим lock-файлом и .node-version, без корневого package.json: npm ci
        идет в каталоге приложения, tool-pins и адаптер ESLint проходят по нему, граница слоев держится."""
        self.bootstrap()
        shutil.copytree(KIT / "tools" / "fixtures" / "node-app", self.repo, dirs_exist_ok=True)
        self.commit("feat: приложение во вложенном каталоге")
        if not self.configure(msg("smoke_node_app_configure"), "modules.agents=cursor", *FORGE_ANSWERS, *NODE_APP_ANSWERS):
            return
        self.check(msg("smoke_node_app_install"), (self.repo / "src/Frontend/node_modules").is_dir()
                   and not (self.repo / "node_modules").exists())
        self.commit("chore: установка комплекта")
        self.expect(msg("smoke_node_app_verify"), self.harness("verify"))
        self.settled("node-app")
        self.plant("leak.ts", "src/Frontend/src/domain/leak.ts")
        self.expect(msg("smoke_node_boundary"), ["npm", "run", "check"], -1, self.repo / "src/Frontend", "no-restricted-imports")
        self.restore()

    def built(self, kit: Path, name: str) -> Path:
        """Архив сборки, как его собирает kit.py build: каталог комплекта и tar.gz рядом."""
        folder = self.work / "archives" / name / f"agent-harness-{name}"
        shutil.copytree(kit, folder)
        return archive(folder)

    def locked(self) -> None:
        """Установка по lock: apply --archive кладет архив в кеш, загрузчик ставит версию из кеша без архива и
        сети, а у каждой ветки своя версия."""
        loader = [sys.executable, str(self.repo / LOADER), "install"]
        self.bootstrap()
        if not self.configure(msg("smoke_configure"), *self.answers()):
            return
        first = self.archive_of(self.kit)
        self.commit("chore: установка комплекта")
        self.check(msg("smoke_lock_sha"), self.read_json(LOCK)["kit"].get("tree") == archive_build(first)[2]
                   and set(self.read_json(LOCK)["kit"]) <= {"name", "version", "repository", "tree"})
        (self.repo / EDITED).unlink()
        self.expect(msg("smoke_lock_cache"), loader)
        self.check(msg("smoke_lock_restored"), self.clean() and (self.repo / EDITED).is_file() and self.linked())
        newer = variant(self.kit, self.work, following(self.kit), lambda text: text + "\nsmoke-kit-line\n")
        run(["git", "switch", "-qc", "newer"], self.repo)
        self.expect(msg("smoke_apply"), self.apply(newer))
        self.commit("chore: установка новой версии комплекта")
        self.expect(msg("smoke_lock_branch"), ["git", "switch", "-q", "develop"])
        older = not self.read(EDITED).endswith("smoke-kit-line\n") and self.linked()
        self.expect(msg("smoke_lock_branch"), ["git", "switch", "-q", "newer"])
        self.check(msg("smoke_lock_versions"), older and self.read(EDITED).endswith("smoke-kit-line\n") and self.linked()
                   and self.clean())
        read = run([sys.executable, "-c", "import sys; sys.path.insert(0, '.harness/kit/scripts'); import ci_common; "
                    f"sys.stdout.write(ci_common.base_read('develop', {EDITED!r}).decode())"], self.repo)
        self.check(msg("smoke_base_reader"), read.returncode == 0 and bool(read.stdout)
                   and "smoke-kit-line" not in read.stdout)
        based = run([sys.executable, "-c", "import json, sys; sys.path.insert(0, '.harness/kit/scripts'); import ci_common, task_workspace; "
                     "task_workspace.Workspace('.').paths('newer')[0].write_text(json.dumps({'base': 'release/next'})); "
                     "sys.stdout.write(ci_common.TASK_BASE)"], self.repo, {"HARNESS_BASE": ""})
        self.check(msg("smoke_task_base"), based.stdout == "origin/release/next")
        self.expect(msg("smoke_lock_branch"), ["git", "switch", "-q", "develop"])
        self.released(newer)

    def agent_hook(self, agent: str, root: Path, session: str = SMOKE_SESSION) -> list[str]:
        """Команда хука инструмента агента из его настройки в рабочей копии, как ее запускает агент. Сессия
        конвейера - сессия с файлом состояния: хук сессии вне конвейера загрузчик не передает."""
        if session == SMOKE_SESSION:
            state = dispatcher().session_file(root, session)
            state.parent.mkdir(parents=True, exist_ok=True)
            state.write_text("{}", encoding="utf-8")
        call = {"conversation_id" if agent == "cursor" else "session_id": session, **HOOK_CALL}
        if agent == "claude":
            groups = json.loads((root / ".claude/settings.json").read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
            command = groups[0]["hooks"][0]["command"].replace("$CLAUDE_PROJECT_DIR", root.as_posix())
        elif agent == "codex":
            command = json.loads((root / ".codex/hooks.json").read_text(encoding="utf-8"))["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        else:
            command = json.loads((root / ".cursor/hooks.json").read_text(encoding="utf-8"))["hooks"]["preToolUse"][0]["command"]
        return ["bash", "-c", f"printf '%s' '{json.dumps(call)}' | {command}"]

    def hooked(self) -> None:
        """Хуки агентов зовут только файлы git: свежий клон и новая рабочая копия получают слой на первом
        вызове хука, git pull с новым lock обновляет его, а слой, который поставить нельзя, хук называет отказом."""
        self.bootstrap()
        if not self.configure(msg("smoke_configure"), *self.answers()):
            return
        self.commit("chore: установка комплекта")
        hooks = json.dumps([self.read_json(config)["hooks"] for config in (".claude/settings.json", ".cursor/hooks.json", ".codex/hooks.json")])
        placed = {item for item in run(["git", "ls-files", "-z", "--others", "--ignored", "--exclude-standard"],
                                       self.repo).stdout.split("\0") if item}
        self.check(msg("smoke_hook_tracked"), bool(placed) and not any(path in hooks for path in placed))
        for agent in ("claude", "cursor", "codex"):
            clone = self.work / f"clone-{agent}"
            run(["git", "clone", "-q", str(self.repo), str(clone)], self.work)
            tree = self.work / f"tree-{agent}"
            run(["git", "-c", "core.hooksPath=/dev/null", "worktree", "add", "-q", "-b", f"smoke-{agent}", str(tree)], self.repo)
            for root in (clone, tree):
                outside = run(self.agent_hook(agent, root, "smoke-outside"), root)
                self.check(msg("smoke_hook_outside", agent, root.name), outside.returncode == 0
                           and not outside.stdout.strip() and not (root / HOOKED).exists())
                bare = not (root / HOOKED).exists()
                done = run(self.agent_hook(agent, root), root)
                self.check(msg("smoke_hook_installs", agent, root.name), bare and done.returncode == 0
                           and (root / HOOKED).is_file() and not run(["git", "status", "--porcelain"], root).stdout.strip())
                if agent == "cursor":
                    self.check(msg("smoke_hook_rules", root.name), any((root / ".cursor/rules").glob("harness-*.mdc")))
        clone = self.work / "clone-codex-start"
        run(["git", "clone", "-q", str(self.repo), str(clone)], self.work)
        start = json.loads((clone / ".codex/hooks.json").read_text(encoding="utf-8"))["hooks"]["SessionStart"][0]["hooks"][0]["command"]
        done = run(["bash", "-c", start + " </dev/null"], clone)
        self.check(msg("smoke_hook_codex_start"), done.returncode == 0 and (clone / HOOKED).is_file()
                   and not run(["git", "status", "--porcelain"], clone).stdout.strip())
        clone = self.work / "clone-claude"
        lock = json.loads((clone / LOCK).read_text(encoding="utf-8"))
        lock["kit"].pop("tree")
        (clone / LOCK).write_text(json_text(lock), encoding="utf-8", newline="\n")
        self.check(msg("smoke_hook_unpinned"), run(self.agent_hook("claude", clone), clone).returncode == 0)
        run(["git", "checkout", "-q", "--", LOCK], clone)
        newer = variant(self.kit, self.work, following(self.kit), lambda text: text + "\nsmoke-kit-line\n")
        self.expect(msg("smoke_apply"), self.apply(newer))
        self.commit("chore: установка новой версии комплекта")
        clone = self.work / "clone-codex"
        run(["git", "pull", "-q", "--ff-only"], clone)
        done = run(self.agent_hook("codex", clone), clone)
        self.check(msg("smoke_hook_pulled"), done.returncode == 0
                   and (clone / EDITED).read_text(encoding="utf-8").endswith("smoke-kit-line\n"))
        clone = self.work / "clone-cursor"
        lock = json.loads((clone / LOCK).read_text(encoding="utf-8"))
        lock["kit"] = {**lock["kit"], "tree": "0" * 64, "repository": (self.work / "missing-kit").as_uri()}
        (clone / LOCK).write_text(json_text(lock), encoding="utf-8", newline="\n")
        done = run(self.agent_hook("cursor", clone), clone)
        answer = json.loads(done.stdout) if done.stdout.strip().startswith("{") else {}
        self.check(msg("smoke_hook_refused"), done.returncode == 0 and answer.get("permission") == "deny"
                   and "ah.py install" in answer.get("user_message", "") and answer.get("agent_message") == answer["user_message"])
        self.parallel()

    def parallel(self) -> None:
        """Параллельные install в копиях клона пишут exclude под замком и не теряют разделы друг друга,
        а раздел снятой копии уходит."""
        trees = [self.repo] + [self.work / f"tree-{agent}" for agent in ("claude", "cursor")]
        run(["git", "worktree", "remove", "--force", str(self.work / "tree-codex")], self.repo)
        gone = self.work / "tree-gone"
        run(["git", "-c", "core.hooksPath=/dev/null", "worktree", "add", "-q", "-b", "smoke-gone", str(gone)], self.repo)
        run([sys.executable, str(gone / LOADER), "install"], gone)
        shutil.rmtree(gone)
        for tree in trees[1:]:
            run(["git", "merge", "-q", "--ff-only", "develop"], tree)
        exclude = git_file(self.repo, "info/exclude")
        run([sys.executable, str(self.repo / LOADER), "install"], self.repo)
        pruned = not any(f"worktrees/{name}" in exclude.read_text(encoding="utf-8") for name in ("tree-gone", "tree-codex"))
        away = self.work / "tree-cursor-away"
        run(["git", "worktree", "lock", str(trees[2])], self.repo)
        trees[2].rename(away)
        run([sys.executable, str(self.repo / LOADER), "install"], self.repo)
        kept = "worktrees/tree-cursor" in exclude.read_text(encoding="utf-8")
        away.rename(trees[2])
        run(["git", "worktree", "unlock", str(trees[2])], self.repo)
        failed = []
        for _ in range(3):
            exclude.write_text("", encoding="utf-8")
            started = [subprocess.Popen([sys.executable, str(tree / LOADER), "install"], cwd=tree, env=ENV, text=True,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT) for tree in trees * 2]
            outputs = [(process.communicate()[0], process.returncode) for process in started]
            failed += [f"code {code}: {output}" for output, code in outputs if code]
        text = exclude.read_text(encoding="utf-8")
        dirty = {str(tree): found for tree in trees if (found := run(["git", "status", "--porcelain"], tree).stdout.strip())}
        self.check(msg("smoke_exclude_locked"), kept)
        self.check(msg("smoke_exclude_parallel"), pruned and not failed and text.count("# harness:begin ") == len(trees)
                   and not exclude.with_name("exclude.lock").exists() and not dirty)
        if not pruned or failed or dirty or text.count("# harness:begin ") != len(trees):
            print(f"pruned={pruned} dirty={dirty}\n{text}\n" + "\n".join(failed[:2]), flush=True)

    def released(self, newer: Path) -> None:
        """Выпуск площадки - каталог file://: загрузчик скачивает архив версии lock в пустой кеш и
        сверяет его с kit.tree, а upgrade --version ставит следующую версию."""
        releases = self.work / "releases"
        lock = self.read_json(LOCK)
        lock["kit"]["repository"] = releases.as_uri()
        for kit in (self.kit, newer):
            shipped = json.loads((kit / KIT_MANIFEST).read_text(encoding="utf-8"))
            published = releases / loader().release({**lock["kit"], "version": shipped["version"]}).removeprefix(releases.as_uri() + "/")
            published.parent.mkdir(parents=True, exist_ok=True)
            data = self.archive_of(kit).read_bytes()
            published.write_bytes(data)
            published.with_name(published.name + ".sha256").write_text(f"{sha256(data)}  {published.name}\n")
        version = shipped["version"]
        self.write_json(LOCK, lock)
        self.commit("chore: установка комплекта из выпуска")
        empty = isolated(self.work / "download-home")
        self.expect(msg("smoke_release_download"), [sys.executable, str(self.repo / LOADER), "install"], env=empty)
        self.check(msg("smoke_release_cached"), (Path(empty["HOME"]) / ".cache" / f"{lock['kit']['name']}-{lock['kit']['version']}" / "kit" / KIT_ENTRY).is_file())
        branch = run(["git", "branch", "--show-current"], self.repo).stdout.strip()
        run(["git", "switch", "-q", "-c", "smoke/own-work"], self.repo)
        shell = ".harness/hooks/dispatch.py"
        kept = self.read(shell)
        self.write(shell, kept + "# правка проекта\n")
        self.expect(msg("smoke_upgrade_dirty"), self.harness("upgrade", "--version", version), 1,
                    reason=kit_msg("upgrade_dirty", self.repo, shell))
        self.write(shell, kept)
        self.write("README.md", self.read("README.md") + "Незакоммиченная строка.\n")
        self.write("notes/draft.md", "черновик\n")
        done = run(self.harness("upgrade", "--version", version), self.repo)
        self.check(msg("smoke_upgrade_no_terminal"), done.returncode == 0 and not done.stdout.strip() and not done.stderr.strip())
        if done.returncode or done.stdout.strip() or done.stderr.strip():
            print(done.stdout + done.stderr, flush=True)
        self.check(msg("smoke_upgraded"), self.read_json(LOCK)["kit"]["version"] == version
                   and self.read(EDITED).endswith("smoke-kit-line\n")
                   and run(["git", "branch", "--show-current"], self.repo).stdout.strip() == "smoke/own-work"
                   and run(["git", "rev-parse", "HEAD"], self.repo).stdout == run(["git", "rev-parse", branch], self.repo).stdout
                   and self.read("README.md").endswith("Незакоммиченная строка.\n") and (self.repo / "notes/draft.md").is_file())
        status = run(["git", "status", "--porcelain"], self.repo).stdout
        again = run([sys.executable, str(self.repo / LOADER), "upgrade", "--new-archive", str(self.archive_of(newer))], self.repo)
        self.check(msg("smoke_upgrade_current"), again.returncode == 0 and not again.stdout.strip()
                   and run(["git", "status", "--porcelain"], self.repo).stdout == status)

    def bare(self) -> None:
        """Голая установка: ah init на пустом репозитории без ответов ставит только ядро, verify - без ошибок."""
        self.bootstrap()
        if not self.answered(msg("smoke_bare_init"), self.init()):
            return
        modules = self.read_json(PROJECT)["modules"]
        self.check(msg("smoke_bare_core"), set(modules) == {"agents", "forge"}
                   and "apps" not in self.read_json(PROJECT) and list(modules["agents"]["extensions"]) == ["cursor"]
                   and modules["forge"]["extensions"].get("github", {}).get("settings", {}).get("repo") == "example/smoke")
        self.commit("chore: установка комплекта")
        self.check(msg("smoke_bare_checks"), all((self.repo / path).exists() for path in ALWAYS_SHIPPED)
                   and run(["git", "config", "--local", "--get", "core.hooksPath"], self.repo).stdout.strip() == ".harness/kit/githooks")
        self.expect(msg("smoke_bare_agent_files"), [sys.executable, ".harness/kit/scripts/check/check-agent-files.py"])
        readme, agents = self.read("README.md"), self.read("AGENTS.md")
        self.write("README.md", readme + "".join(f"Строка описания проекта {index}.\n" for index in range(40)))
        self.expect(msg("smoke_readme_not_core"), [sys.executable, ".harness/kit/scripts/check/check-agent-files.py"])
        self.write("README.md", readme)
        self.write("AGENTS.md", agents + "- " + "правило " * 50 + "\n")
        self.commit("docs: правила агента")
        self.expect(msg("smoke_instructions_gate"), [sys.executable, ".harness/kit/scripts/check/check-all.py", "--base", "HEAD~1"],
                    1, reason="AGENTS.md")
        run(["git", "reset", "-q", "--hard", "HEAD~1"], self.repo)
        self.expect(msg("smoke_bare_links"), [sys.executable, ".harness/kit/scripts/check/check-docs.py", "--anchors"])
        self.expect(msg("smoke_bare_gates"), [sys.executable, ".harness/kit/scripts/check/check-all.py", "--base", "origin/develop"],
                    reason="prose")
        self.expect(msg("smoke_bare_verify"), self.harness("verify"))
        done = run(["git", "checkout", "-q", self.base], self.repo)
        self.check(msg("smoke_bare_checkout"), done.returncode == 0 and not done.stderr.strip())
        run(["git", "checkout", "-q", "develop"], self.repo)

    def staged(self) -> None:
        """Первая установка в проект с нарушением выключает красный гейт кода записью rules.<id>.off, и
        check-all зеленый; повторная установка записей не добавляет, apply --stage-gates добавляет новые, в том
        числе красную роль приложения записью apps[].entries.<роль>.off."""
        self.bootstrap()
        self.write("src/Legacy.csproj", '<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup>\n'
                   "    <NoWarn>$(NoWarn);CS1591</NoWarn>\n  </PropertyGroup>\n</Project>\n")
        self.commit("chore: код проекта до установки")
        run(["git", "update-ref", "refs/remotes/origin/develop", "HEAD"], self.repo)
        self.write("scripts/legacy/messages.env", "MSG_legacy_dash='Строка \u2014 с тире'\n")
        if not self.answered(msg("smoke_stage_init"), self.init()):
            return
        disabled = self.read_json(PROJECT).get("rules", {})
        self.check(msg("smoke_stage_disabled"), list(disabled) == ["diagnostic-integrity", "prose", "text-registry"]
                   and all(entry["off"]["reason"] == kit_msg("stage_reason") and entry["off"]["replacement"]
                           for entry in disabled.values()))
        self.commit("chore: установка комплекта")
        self.expect(msg("smoke_stage_green"), [sys.executable, ".harness/kit/scripts/check/check-all.py", "--base", "origin/develop", "--tree"],
                    reason="SKIP diagnostic-integrity")
        self.write("README.md", self.read("README.md") + "\nСборка идет на Node 20.\n")
        self.commit("docs: версия инструмента в README")
        self.answered(msg("smoke_stage_repeat"), self.init())
        self.expect(msg("smoke_stage_repeat"), self.apply())
        self.check(msg("smoke_stage_repeat"), self.read_json(PROJECT)["rules"] == disabled and self.clean())
        if self.expect(msg("smoke_stage_explicit"), self.apply() + ["--stage-gates"], reason="tool-pins"):
            ids = list(self.read_json(PROJECT)["rules"])
            self.check(msg("smoke_stage_explicit"), ids == ["diagnostic-integrity", "prose", "text-registry", "tool-pins"])
        project = self.read_json(PROJECT)
        project["apps"] = [{"id": "tool", "path": "scripts", "stack": "other", "check": "bash -c 'exit 0'",
                            "entries": {"architecture": {"command": "bash -c 'exit 0'"}, "lint": {"command": "bash -c 'exit 2'"}},
                            "waivers": dict.fromkeys(("format", "analyze", "test"), msg("smoke_off_reason"))}]
        self.write_json(PROJECT, project)
        self.commit("chore: приложение с красной ролью")
        if self.expect(msg("smoke_stage_role"), self.apply() + ["--stage-gates"], reason="tool/lint"):
            entries = self.read_json(PROJECT)["apps"][0]["entries"]
            self.check(msg("smoke_stage_role"), entries["lint"].get("off", {}).get("reason") == kit_msg("stage_reason")
                       and "off" not in entries["architecture"])

    def initialized(self) -> None:
        """init без терминала отказывает и ничего не пишет; init в терминале с ответами флагами --answer
        ставит оболочку, манифест, lock и версию в кеше, а повторный init ничего не меняет."""
        self.bootstrap()
        self.untouched(msg("smoke_init_no_terminal"), self.installer() + ["init", "--archive", str(self.archive_of(self.kit)),
                                                                          "--target", str(self.repo)],
                       kit_msg("prompt_unanswered", "init", *["\0"] * 5).split("\0")[0])
        self.seed(pairs(self.answers()))
        run(["git", "remote", "rename", "origin", "upstream"], self.repo)
        self.answered(msg("smoke_init_no_origin"), self.init(), 1, kit_msg("init_no_origin", self.repo))
        self.check(msg("smoke_init_no_origin"), not (self.repo / LOCK).exists())
        run(["git", "remote", "rename", "upstream", "origin"], self.repo)
        if not self.answered(msg("smoke_init"), self.init()):
            return
        stored = self.read_json(PROJECT)
        self.check(msg("smoke_init_state"), self.read_json(LOCK)["kit"].get("tree") == archive_build(self.archive_of(self.kit))[2]
                   and self.linked() and stored.get("project", {}).get("name") and "agents" not in stored)
        self.commit("chore: установка комплекта")
        if self.answered(msg("smoke_init_again"), self.init()):
            self.check(msg("smoke_init_idempotent"), self.clean())
        self.scripted_change()

    def scripted_change(self) -> None:
        """change без терминала: отказ называет ключ вопроса без ответа; с ответами флагами --answer на все вопросы
        дерева, как агент передает ответы владельца, change проходит без терминала и манифест не меняет."""
        asked = re.compile(r"по умолчанию: (.*?)\. Ответ владельца передайте флагом --answer (\S+)=")
        answers, before, done = dict(self.owner_answers), self.read(PROJECT), None
        for _ in range(40):
            done = run(self.installer() + ["change", "--target", str(self.repo),
                                           *[f"--answer={key}={value}" for key, value in answers.items()]], self.repo)
            found = asked.search(done.stderr)
            if done.returncode == 0 or not found:
                break
            answers[found[2]] = "" if found[1] == "-" else found[1]
        self.check(msg("smoke_change_scripted"), done.returncode == 0 and self.read(PROJECT) == before)
        if done.returncode:
            print((done.stderr or done.stdout)[-2000:], flush=True)

    def untouched(self, title: str, command: list[str], reason: str, env: dict[str, str] | None = None) -> None:
        """Команда без терминала: отказ с кодом 1 и причиной, рабочая копия не изменилась."""
        done = run(command, self.repo, env)
        passed = done.returncode == 1 and reason in done.stdout + done.stderr and self.clean()
        self.check(title, passed)
        if not passed:
            print(done.stdout + done.stderr, flush=True)

    def prompted(self) -> None:
        """Вопросы в терминале: questionary ставится в кеш, дерево идет по порядку с меткой типа ответа, уточнение
        приходит только по выбранному ответу, change задает дерево заново с прежними ответами."""
        self.bootstrap()
        found = self.init(keys={"modules.review": UP + b"\r"})
        stored = self.read_json(PROJECT).get("modules", {}) if (self.repo / PROJECT).is_file() else {}
        order = ["project.name", "git.baseBranch", "git.releaseBranch", "modules.tracker", "modules.agents",
                 "modules.agents.settings.developer", "modules.agents.settings.reviewer", "modules.review", "extras"]
        self.check(msg("smoke_prompt"), found.code == 0 and (self.repo / PROJECT).is_file()
                   and "off" not in stored.get("review", {"off": 1})
                   and stored.get("agents", {}).get("settings", {}).get("review") == "ci")
        self.check(msg("smoke_prompt_tree"), len(found.asked) == len(order) and labelled(found) and all(
            line.startswith(question_text(key)) for line, key in zip(found.asked, order)))
        manifest = self.read(PROJECT) if (self.repo / PROJECT).is_file() else ""
        changed = self.change()
        self.check(msg("smoke_prompt_change"), changed.code == 0 and all(asked(changed, key) for key in order)
                   and self.read(PROJECT) == manifest)
        project = self.read_json(PROJECT)
        rule = {"off": {"reason": msg("smoke_off_reason"), "replacement": msg("smoke_off_reason")}}
        project["rules"] = {"prose": rule}
        self.write_json(PROJECT, project)
        again = [self.change(), self.change()]
        self.check(msg("smoke_prompt_rules"), all(done.code == 0 for done in again)
                   and self.read_json(PROJECT).get("rules", {}).get("prose") == rule
                   and asked(again[1], "extras"))
        script = "tools/env.sh"
        self.write(script, "#!/usr/bin/env bash\n")
        self.seed({"modules.agents.settings.envScript": script})
        self.init()
        fact = self.change()
        self.check(msg("smoke_prompt_fact"), fact.code == 0 and not any("envScript" in line for line in fact.asked)
                   and self.read_json(PROJECT)["modules"]["agents"]["settings"]["envScript"] == script)

    def scripted(self) -> None:
        """install.sh выпуска: без терминала отказывает до загрузки, в терминале скачивает архив версии, сверяет
        sha256 и ставит проект через ah init."""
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
        checksum.write_text(f"{sha256(data)}  {published.name}\n")
        self.untouched(msg("smoke_script_no_terminal"), script, "только в терминале", env)
        checksum.write_text(f"{'0' * 64}  {published.name}\n")
        self.answered(msg("smoke_script_sha"), self.terminal(script, env=env), 1, "sha256")
        checksum.write_text(f"{sha256(data)}  {published.name}\n")
        self.seed(pairs(self.answers()))
        if self.answered(msg("smoke_script"), self.terminal(script, env=env)):
            self.check(msg("smoke_script_state"), self.linked() and (self.repo / PROJECT).is_file())

    def linked(self) -> bool:
        """Каталог комплекта ведет на сборку в кеше версии, которую называет lock.json текущей ветки."""
        kit = self.read_json(LOCK)["kit"]
        builds = kit_cache() / f"{kit['name']}-{kit['version']}" / "builds"
        return (self.repo / ".harness/kit").resolve().parent == builds.resolve()

    def sequence(self) -> None:
        """Вопросы настройки для одного дерева идут в одном порядке и дают один манифест; решения вне дерева
        берут значение по умолчанию каталога без вопроса."""
        self.bootstrap()
        scripted = pairs(self.answers())
        walks = [self.walk(scripted) for _ in range(2)]
        self.check(msg("smoke_next_stable"), all(walks) and (walks[0][0].asked, walks[0][1]) == (walks[1][0].asked, walks[1][1]))
        first = walks[0][0] if walks[0] else Dialog(1, "", [])
        self.check(msg("smoke_next_static"), labelled(first) and not any(
            "agents" in line and "cli" in line for line in first.asked))
        stored = self.read_json(PROJECT).get("modules", {}) if walks[1] else {}
        self.check(msg("smoke_next_empty"), walks[1] is not None
                   and "environment" not in stored.get("alert-triage", {}).get("settings", {}))
        self.check(msg("smoke_next_setting"), walks[1] is not None
                   and "pushback" not in stored.get("agents", {}).get("settings", {}))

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

    def walk(self, scripted: dict, keys: dict | None = None) -> tuple[Dialog, str] | None:
        """Установка с нуля: дерево без слоя, ответы сценария флагами --answer, ah init в терминале. Итог - диалог и
        манифест."""
        self.restore()
        self.forget()
        self.seed(scripted)
        done = self.init(keys=keys)
        if done.code:
            print(done.output[-4000:], flush=True)
            return None
        return done, self.read(PROJECT)

    def snapshot(self) -> dict[str, str]:
        listed = run(["git", "ls-files", "-coz", "--exclude-standard"], self.repo).stdout.split("\0")
        return {path: sha256((self.repo / path).read_bytes()) for path in listed if path and (self.repo / path).is_file()}

    def matrix(self, full: bool) -> None:
        """Матрица модулей: ответ, который каталог не допускает, init отклоняет до записи манифеста. Вариант каталога
        ставится с нуля, проходит verify и повторный apply без изменений, а change его выключения и включения дает то
        же дерево, что установка с нуля. Без full все модули вне базы идут одним вариантом с первым расширением. Свой
        AGENTS.md проекта установка дополняет вводной, и гейт harness-files на нем зеленый: заготовку ведет проект."""
        self.bootstrap()
        self.write("AGENTS.md", "# Правила команды\n\nКод ревьюит второй разработчик.\n")
        self.commit("docs: правила команды")
        base = pairs(("modules.agents=cursor", *FORGE_ANSWERS))
        for answers, reason in MATRIX_REFUSALS:
            self.restore()
            self.forget()
            self.seed({**base, **pairs(answers)})
            self.answered(msg("smoke_matrix_refused", reason), self.init(), 1, reason)
            self.check(msg("smoke_matrix_unwritten", reason), not (self.repo / PROJECT).exists())
        if self.walk(base) is None:
            return
        self.check(msg("smoke_seed_kept_on"), "off" not in self.read_json(PROJECT).get("rules", {}).get("harness-files", {}))
        self.expect(msg("smoke_seed_gate"), [sys.executable, ".harness/kit/scripts/check/check-harness-files.py"])
        trees = {"off": self.snapshot()}
        cases = matrix_cases(base)
        if not full:
            cases = [("all", {key: value for _, on in reversed(cases) if not on.keys() & base.keys() for key, value in on.items()})]
        for name, on in cases:
            off = {key: base.get(key, "off") for key in on if key.count(".") == 1}
            installed = self.walk({**base, **on}) is not None
            self.check(msg("smoke_matrix_install", name), installed)
            if not installed:
                continue
            trees["on"] = self.snapshot()
            self.expect(msg("smoke_matrix_verify", name), self.harness("verify"))
            self.settled(name)
            for state, answers in (("off", off), ("on", on)):
                self.owner_answers = answers
                self.answered(msg("smoke_matrix_change", f"{name} {state}"), self.change())
                tree = self.snapshot()
                self.check(msg("smoke_matrix_tree", f"{name} {state}"), tree == trees[state])
                if tree != trees[state]:
                    print(sorted(set(tree.items()) ^ set(trees[state].items())), flush=True)

    def packed(self, full: bool) -> None:
        """Архив под решения: одни решения - один архив байт в байт, файлов стека другой стороны в нем нет,
        а настройка из него спрашивает только факты проекта."""
        self.work.mkdir(parents=True, exist_ok=True)
        config = self.work / "dotnet.json"
        config.write_text(json.dumps({"decisions": DECISIONS}), encoding="utf-8")
        archives = []
        for attempt in ("first", "second"):
            out = self.work / f"pack-{attempt}"
            if self.expect(msg("smoke_pack"), self.installer() + ["pack", "--config", str(config), "--out", str(out)], cwd=self.work):
                archives += sorted(out.glob("*.tar.gz"))
        digests = {(path.name, sha256(path.read_bytes())) for path in archives}
        self.check(msg("smoke_pack_reproducible"), len(archives) == 2 and len(digests) == 1)
        if not archives:
            return
        unpack(archives[0], self.work / "packed")
        kit = self.work / "packed" / archives[0].name.removesuffix(".tar.gz")
        # Pack из checkout комплекта разворачивает правила kit.json сам: манифест его архива - тот же, без digest полной сборки.
        source = self.work / "pack-source"
        if self.expect(msg("smoke_pack"), [sys.executable, str(KIT / KIT_ENTRY), "pack", "--config", str(config), "--out", str(source)],
                       cwd=self.work):
            built = {key: value for key, value in json.loads((kit / KIT_MANIFEST).read_text(encoding="utf-8")).items() if key != "digest"}
            self.check(msg("smoke_pack_source"), [json.loads(path.read_text(encoding="utf-8")) for path in source.glob("*/" + KIT_MANIFEST)] == [built])
        self.check(msg("smoke_pack_trimmed"), not any((kit / "payload" / source_of(path)).exists() for path in NODE_FILES)
                   and all((kit / "payload" / source_of(path)).is_file() for path in DOTNET_FILES)
                   and all((kit / path).is_file() for path in (CONFIG, "skills/harness-init/SKILL.md"))
                   and not (kit / "docs").exists())
        self.adapters = ["dotnet"]
        self.archives[kit] = archives[0]
        self.bootstrap()
        self.seed(pairs((*STACK_ANSWERS["dotnet"][1:], "apps=dotnet", *FORGE_ANSWERS[1:2], *FORGE_ANSWERS[3:])))
        first = self.init(kit)
        named = self.read_json(PROJECT).get("project", {}).get("name") if first.code == 0 else None
        self.check(msg("smoke_pack_facts"), not any(asked(first, key) for key in DECISIONS if key.startswith("modules.")) and named is not None)
        if self.answered(msg("smoke_pack_init"), first):
            self.installed = kit
            self.check(msg("smoke_pack_absent"), {source_of(path) for path in NODE_FILES} <= set(self.read_json(INSTALLED_ABSENT)))
            if full:
                self.expect(msg("smoke_pack_verify"), self.harness("verify", "--no-gates"))


def smoke(kit_folder: Path, adapters: list[str], kit: dict, full: bool = False) -> list[str]:
    with tempfile.TemporaryDirectory() as folder:
        ENV.update(isolated(Path(folder) / "home"))
        scenario = Smoke(kit_folder, adapters, Path(folder))
        if scenario.install():
            scenario.helped()
            scenario.isolated(kit)
            scenario.gates()
            scenario.preservation()
            scenario.extensions()
            scenario.violations()
            scenario.update()
            for adapter in adapters:
                getattr(scenario, adapter)()
        root = Path(folder)
        locked = Smoke(kit_folder, [], root / "lock")
        locked.locked()
        hooked = Smoke(kit_folder, [], root / "hooks")
        hooked.hooked()
        initialized = Smoke(kit_folder, [], root / "init")
        initialized.initialized()
        bare = Smoke(kit_folder, [], root / "bare")
        bare.bare()
        staged = Smoke(kit_folder, [], root / "staged")
        staged.staged()
        script = Smoke(kit_folder, [], root / "script")
        script.scripted()
        terminal = Smoke(kit_folder, [], root / "prompt")
        terminal.prompted()
        required = Smoke(kit_folder, [], root / "forge")
        required.forge_required()
        matrix = Smoke(kit_folder, [], root / "matrix")
        matrix.matrix(full)
        steps = Smoke(kit_folder, adapters, root / "sequence")
        steps.sequence()
        packed = Smoke(kit_folder, [], root / "pack")
        packed.packed(bool(adapters))
        hosted = Smoke(kit_folder, [], root / "gitlab")
        hosted.gitlab_jira()
        plain = Smoke(kit_folder, [], root / "gitlab-plain")
        plain.gitlab_plain()
        released = []
        for tag in RELEASED:
            released.append(Smoke(kit_folder, [], root / tag))
            released[-1].from_release(tag)
        sides = []
        for stack, absent in (("dotnet", NODE_FILES), ("node", DOTNET_FILES))[:2 * bool(adapters)]:
            sides.append(Smoke(kit_folder, [stack], root / stack))
            sides[-1].stacked(stack, absent)
        if "node" in adapters:
            sides.append(Smoke(kit_folder, [], root / "node-app"))
            sides[-1].node_app()
        runs = (scenario, locked, hooked, initialized, bare, staged, script, terminal, required, matrix, steps, packed, hosted, plain,
                *released, *sides)
        print(msg("kit_smoke_done", sum(each.steps for each in runs), sum(each.failed for each in runs)), flush=True)
        return [problem for each in runs for problem in each.problems]


