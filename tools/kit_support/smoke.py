from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

from installer.archive import archive
from installer.documents import block_of, compose, json_text, markers
from installer.resources import (ANSWERS, INSTALLED_CATALOG, LOADER, AREA_MAP, CONFIG, GUIDES, LEGACY_MANIFEST, LEGACY_PROJECT, LEGACY_SEEDS, LOCK, SEED_RULES, METHODOLOGY, POSIX_MODES,
                                 PROJECT, PROJECT_BLOCK, SETUP_WRAPPERS, SETTINGS, SETTINGS_DEFAULTS, index_modes,
                                 rewrite_lock, sha256)
from installer.resources import msg as kit_msg
from installer.resources import unpack
from installer.lock_install import archive_build, git_file, loader
from installer.verify import run_gate

from .context import KIT, catalog, msg
from .fixtures import (
    BACKEND_DECISIONS,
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
    NODE_FILES,
    SIDE_LSP,
    SMOKE_ANSWERS,
    SMOKE_APP_PATHS,
    SMOKE_STAND_URL,
)
from .source import leak_rules, leaks
from .terminal import Dialog, dialog

INSTALLER_PATHS = (".harness/state/harness.py", ".harness/state/installer", ".harness/state/kit.json",
                   ".harness/state/messages.env", *(f"{folder}/skills/{name}" for folder in (".agents", ".claude", ".cursor", ".codex")
                                                        for name in ("harness-init", "harness-sync")))

# Сценарии ставят комплект от имени человека: признаки агентской сессии, в которой идет проверка, в фикстуры не переносятся.
AGENT_ENV = {pair.partition("=")[0] for pair in
             json.loads((KIT / "payload" / METHODOLOGY).read_text(encoding="utf-8"))["policies"]["authorship"]["agentEnv"]}
ENV = {**{key: value for key, value in os.environ.items() if key not in AGENT_ENV and key != "HARNESS_AGENT_RUN"
          and not key.startswith("HARNESS_TASK_")},
       **IDENTITY}


WINDOWS_REASON = "буквой диска"
BARE_ABSENT = tuple(".harness/scripts/check/" + name for name in (
    "check-docs.py", "check-doc-symbols.py", "check-adr-refs.py", "check-text-registry.py", "check-comments.py",
    "check-test-budget.py")) + (".harness/hooks/comments-file.sh",)
TEAM_NOTES = ".agents/skills/review/smoke-team-notes.md"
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
    return spec["extensions"][parts[3]]["settings"][parts[4]]["question"]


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
    major, minor, patch = json.loads((kit_folder / "kit.json").read_text(encoding="utf-8"))["version"].split(".")
    return f"{major}.{minor}.{int(patch) + 1}"


def variant(kit_folder: Path, out: Path, version: str, edit) -> Path:
    """Следующая версия комплекта для проверки обновления: тот же состав, правка одного файла."""
    folder = out / f"kit-{version}"
    shutil.copytree(kit_folder, folder)
    shipped = json.loads((folder / "kit.json").read_text(encoding="utf-8"))
    target = folder / "payload" / EDITED
    target.write_text(edit(target.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    shipped["version"] = version
    (folder / "kit.json").write_text(json_text(shipped), encoding="utf-8", newline="\n")
    return folder


class Smoke:
    """Установка в пустой репозиторий без файлов источника и сценарии против нее: каждый печатает итог."""

    def __init__(self, kit_folder: Path, adapters: list[str], work: Path):
        self.kit, self.adapters, self.work = kit_folder, adapters, work
        self.installed = kit_folder
        self.repo = work / "project"
        self.problems: list[str] = []
        self.archives: dict[Path, Path] = {}

    def installer(self, kit: Path | None = None) -> list[str]:
        return [sys.executable, str((kit or self.kit) / "ah.py")]

    def harness(self, *args: str) -> list[str]:
        """Обслуживание установки идет установщиком архива установленной версии: в проекте его нет."""
        return self.installer(self.installed) + [*args, "--target", str(self.repo)]

    def answers(self) -> list[str]:
        """Ответы сценария: форма, стек и приложения фикстур, без них - бэкенд стека без адаптера."""
        return stack_answers(self.adapters) + list(FORGE_ANSWERS) + list(TOOL_ANSWERS) + list(SMOKE_ANSWERS)

    def configure(self, title: str, *answers: str, kit: Path | None = None) -> bool:
        """Установка, как у владельца: ответы сценария в answers.json, затем ah init в терминале с ответом по
        умолчанию на каждый вопрос."""
        self.seed(dict(pair.split("=", 1) for pair in answers))
        return self.answered(title, self.init(kit))

    def terminal(self, command: list[str], keys: dict | None = None, env: dict[str, str] | None = None) -> Dialog:
        """Команда в псевдотерминале: вопрос с id из keys получает свои клавиши, остальные - Enter."""
        return dialog(command, self.repo, {**ENV, **(env or {})},
                      {question_text(key): value for key, value in (keys or {}).items()})

    def init(self, kit: Path | None = None, keys: dict | None = None) -> Dialog:
        """ah init архивом сборки в терминале."""
        kit = kit or self.kit
        return self.terminal(self.installer(kit) + ["init", "--archive", str(self.archive_of(kit)), "--target", str(self.repo)], keys)

    def change(self, kit: Path | None = None, keys: dict | None = None) -> Dialog:
        return self.terminal(self.installer(kit or self.kit) + ["change", "--target", str(self.repo)], keys)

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
        print(("  ok    " if passed else "  FAIL  ") + title, flush=True)
        if not passed:
            self.problems.append(msg("kit_smoke_failed", title, done.returncode))
            print(done.stdout + done.stderr, flush=True)
        return passed

    def check(self, title: str, condition: bool) -> None:
        print(("  ok    " if condition else "  FAIL  ") + title, flush=True)
        if not condition:
            self.problems.append(msg("kit_smoke_failed", title, "-"))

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
        self.seed(dict(pair.split("=", 1) for pair in self.answers()))
        if not self.answered(msg("smoke_configure"), self.init()):
            return False
        self.check(msg("smoke_skill_kept"), (self.repo / TEAM_NOTES).is_file() and (self.repo / LOCK).is_file())
        project, lock = self.read_json(PROJECT), self.read(LOCK)
        self.check(msg("smoke_apps_detected"), sorted(app["path"] for app in project["apps"])
                   == sorted(SMOKE_APP_PATHS[name] for name in self.adapters))
        broken = json.loads(json.dumps(project))
        broken["modules"]["forge"]["extensions"]["github"]["repo"] = ""
        self.write_json(PROJECT, broken)
        self.expect(msg("smoke_bad_manifest"), self.apply(), 2, reason="forge/github.repo")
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
        return self.expect(msg("smoke_verify"), self.harness("verify"))

    def isolated(self, kit: dict) -> None:
        """Установленное дерево не знает каталога комплекта на машине сборки и следов проектов."""
        found = leaks(leak_rules(kit, installed=True), self.repo, run(["git", "ls-files"], self.repo).stdout.splitlines())
        self.check(msg("smoke_no_source_refs"), not found)
        self.problems += found[:20]

    def gates(self) -> None:
        self.expect(msg("smoke_apply_again"), self.apply())
        self.check(msg("smoke_idempotent"), self.clean())
        self.expect(msg("smoke_check_all"), [sys.executable, ".harness/scripts/check/check-all.py", "--base", self.base])
        self.expect(msg("smoke_kit_anchors"), [sys.executable, ".harness/scripts/check/check-docs.py", "--anchors", "--kit-files"])
        self.write(".agents/skills/demo/SKILL.md", "token = ghp_" + "Zx8Kq2Lm4Np6Rs8Tv0Wy2Ab4Cd6Ef8Gh0Ij2\n")
        self.expect(msg("smoke_skill_secret"), [sys.executable, ".harness/scripts/check/check-all.py", "--base", self.base, "--tree"],
                    1, reason="FAIL secret-scan")
        shutil.rmtree(self.repo / ".agents/skills/demo")
        self.prose_registries()
        self.write("vendor/src/.gitignore", "Lib\n")
        self.write("docs/vendored.md", "# Внешние исходники\n\n[Код](../vendor/src/Lib/Main.cs), [в скобках](<../vendor/src/Lib/A B.cs>),"
                   " [от корня](vendor/src/Lib/Main.cs) и [битая](../vendor/gone/Main.cs).\n")
        run(["git", "add", "--", "vendor/src/.gitignore", "docs/vendored.md"], self.repo)
        done = run([sys.executable, ".harness/scripts/check/check-docs.py", "--anchors"], self.repo)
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
        self.kit_weakening()
        self.integrity_rename()

    def prose_registries(self) -> None:
        """Vale читает только реестры текста: длинное тире и буква "е" с точками в messages.env отклоняются, тот же
        текст в документе Markdown гейт prose не проверяет. Символы подставляет код: в текстах комплекта их нет."""
        lint = [sys.executable, ".harness/scripts/check/vale-lint.py", "--files"]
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
        config = self.read(".vale.ini")
        self.write(".vale.ini", config.replace("# project:end", "[*.txt]\nBasedOnStyles = HumanizedText\n# project:end"))
        self.expect(msg("smoke_prose_broad_section"), lint + [registry], -1, reason="[*.txt]")
        self.write(".vale.ini", config.replace("# project:end", "[**/*LogMessages.cs]\nBasedOnStyles = HumanizedText\n\n"
                                                "[**/*.messages.txt]\nHumanizedText.Typography = NO\n# project:end"))
        done = run(lint + [registry], self.repo)
        out = done.stdout + done.stderr
        self.check(msg("smoke_prose_registry_sections"), done.returncode == 1 and "smoke_yo" in out and "smoke_dash" not in out)
        self.write(".vale.ini", config)
        shutil.rmtree(self.repo / "scripts/smoke")
        (self.repo / document).unlink()
        self.write(".vale.ini", config.replace("# project:end", "[**/*LogMessages.cs]\nBasedOnStyles = HumanizedText\n"
                                                "HumanizedText.LockTerm = NO\nHumanizedText.Typography = NO\n\n"
                                                "[**/*.messages.txt]\nHumanizedText.LockTerm = NO\n\n# smoke: заметка проекта\n"
                                                "# project:end"))
        project, state = self.read_json(PROJECT), self.read_json(ANSWERS)
        project["modules"]["prose"]["extensions"]["vale"]["glossaryLevel"] = "error"
        state["answers"]["modules.prose.extensions.vale.glossaryLevel"] = {"value": "error", "by": "owner"}
        waived = [app for app in project["apps"] if app.get("waivers")]
        for app in waived:
            app["architectureWaiver"] = app.pop("waivers")["architecture"]
            state["answers"][f"apps.{app['id']}.architectureWaiver"] = {
                "value": state["answers"].pop(f"apps.{app['id']}.waivers")["value"]["architecture"], "by": "owner"}
            state["manifestKeys"] = [key.replace(f"apps.{app['id']}.waivers", f"apps.{app['id']}.architectureWaiver")
                                     for key in state.get("manifestKeys", [])]
        self.write_json(PROJECT, project)
        self.write_json(ANSWERS, state)
        done = self.init(self.installed)
        cleaned = self.read(".vale.ini")
        apps = {app["id"]: app for app in self.read_json(PROJECT)["apps"]}
        self.check(msg("smoke_prose_retired"), done.code == 0 and "LockTerm" not in cleaned
                   and all(apps[app["id"]].get("waivers") == {"architecture": app["architectureWaiver"]}
                           and "architectureWaiver" not in apps[app["id"]] for app in waived)
                   and "[**/*.messages.txt]" not in cleaned.split("# project:begin")[1]
                   and "[**/*LogMessages.cs]\nBasedOnStyles = HumanizedText\nHumanizedText.Typography = NO\n" in cleaned
                   and "# smoke: заметка проекта" in cleaned
                   and self.read_json(PROJECT)["modules"]["prose"]["extensions"]["vale"]["glossaryLevel"] == "warning")
        self.restore()

    def change_gates(self) -> None:
        """Гейты данных запроса входят в план только с PR_NUMBER: Check в CI его не передает, прогон конвейера передает."""
        listed = [sys.executable, ".harness/scripts/check/check-all.py", "--base", self.base, "--list"]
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
        self.expect(msg("smoke_kit_weakening"), [sys.executable, ".harness/scripts/check/check-diagnostic-integrity.py",
                                                 "--base", self.installed_head], -1, reason="CA1000")
        self.restore()

    def integrity_rename(self) -> None:
        """Исключение под новым именем правила с тем же уровнем и охватом - переименование, а не ослабление."""
        gate = [sys.executable, ".harness/scripts/check/check-diagnostic-integrity.py", "--base", "HEAD"]
        eslint = ('export default [\n  { plugins: { "bee-ui": ui }, rules: { "bee-ui/no-raw": "error" } },\n'
                  '  { files: ["src/legacy/**/*.ts"], rules: { "bee-ui/no-raw": "off" } },\n];\n')
        editorconfig = self.read(".editorconfig")
        analyzer = editorconfig.replace("# project:end", "[*.cs]\ndotnet_diagnostic.BEE0001.severity = none\n# project:end")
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
        self.check(msg("smoke_seed_entry"), ".harness/AGENTS.md" in agents and "<!--" not in agents
                   and "@.harness/AGENTS.md" in self.read("CLAUDE.md"))
        agents += "\n## smoke-project-rule\n"
        self.write("AGENTS.md", agents)
        self.write("specs/README.md", self.read("specs/README.md") + "\nsmoke-project-row\n")
        seed = ".github/workflows/project-deploy.yml"
        deploy = self.read(seed)
        (self.repo / seed).unlink()
        self.commit("docs: правила проекта поверх заготовки")
        self.expect(msg("smoke_apply_keeps"), self.apply())
        self.check(msg("smoke_seed_project_kept"), self.read("AGENTS.md") == agents)
        self.check(msg("smoke_section_kept"), "\n[*]\nindent_style = tab\n" in compose(
            ".editorconfig", "root = true\n\n[*]\nindent_style = tab\n", self.read(".editorconfig"), "core"))
        self.check(msg("smoke_seed_kept"), self.read("specs/README.md").endswith("smoke-project-row\n"))
        self.check(msg("smoke_seed_removed"), not (self.repo / seed).exists() and self.clean())
        self.expect(msg("smoke_seed_removed_verify"), self.harness("verify", "--no-gates"))
        self.expect(msg("smoke_seed_dangling"), [sys.executable, ".harness/scripts/check/check-pipeline.py"], -1, reason=seed)
        self.write(seed, deploy)
        self.commit("chore: заготовка восстановлена из комплекта")
        path = ".editorconfig"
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
        self.write("docs/own.md", "# own\n\nГейты - [ci-cd](../.harness/docs/ci-cd.md).\n")
        self.expect(msg("smoke_installed_link"), self.harness("verify", "--no-gates"), -1, reason="docs/own.md:3")
        self.write("docs/own.md", "# own\n\nГейты - `.harness/docs/ci-cd.md`.\n")
        self.write("AGENTS.md", "# Agents\n")
        self.expect(msg("smoke_entry_line"), self.harness("verify", "--no-gates"), -1, reason=".harness/AGENTS.md")
        self.restore()

    def extensions(self) -> None:
        ignored = run(["git", "check-ignore", "-q", "--", SETTINGS], self.repo).returncode == 0
        self.check(msg("smoke_settings_ignored"), (self.repo / SETTINGS).is_file() and ignored
                   and (self.repo / SETTINGS).read_text(encoding="utf-8") == self.read(SETTINGS_DEFAULTS))
        defaults = self.read(SETTINGS_DEFAULTS)
        self.write(SETTINGS, "SMOKE_ENV=settings\nSMOKE_SETTINGS=settings\nSMOKE_DEFAULTS=\n")
        self.write(SETTINGS_DEFAULTS, defaults + "SMOKE_SETTINGS=defaults\nSMOKE_DEFAULTS=defaults\n")
        probe = "import os; print(*(os.environ.get(name) for name in ('SMOKE_ENV', 'SMOKE_SETTINGS', 'SMOKE_DEFAULTS')))"
        done = run(["bash", ".harness/hooks/python.cmd", "-c", probe], self.repo, {"SMOKE_ENV": "env"})
        self.check(msg("smoke_settings_order"), done.stdout.split() == ["env", "settings", "defaults"])
        (self.repo / SETTINGS).write_text(defaults, encoding="utf-8", newline="\n")
        check, release = self.read(".github/workflows/check.yml"), self.read(".github/workflows/release.yml")
        self.check(msg("smoke_ci_seeds"), "uses: ./.github/workflows/project-check.yml" in check
                   and "uses: ./.github/workflows/project-deploy.yml" in release
                   and (self.repo / ".github/workflows/project-check.yml").is_file())
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "cat " + SETTINGS}})
        done = run(["bash", "-c", f"printf '%s' '{payload}' | .harness/hooks/python.cmd .harness/ah.py hook agent-gate claude tool"],
                   self.repo)
        self.check(msg("smoke_settings_denied"), done.returncode == 2 and loader().MSG_settings_read in done.stderr
                   and "Read(./" + SETTINGS + ")" in self.read(".claude/settings.json"))
        project = self.read_json(PROJECT)
        self.write_json(PROJECT, {**project, "setup": {"session": ["touch smoke-session-first", "test -f smoke-session-first && touch smoke-session-step"]}})
        run(["bash", ".harness/provisioning/scripts/ensure-repo-deps.sh", "--only-steps"], self.repo)
        self.check(msg("smoke_session_steps"), (self.repo / "smoke-session-step").is_file())
        self.restore()

    def legacy(self) -> None:
        renamed = {new: old for old, new in (*LEGACY_PROJECT, *LEGACY_SEEDS)}
        for old, new in (*LEGACY_PROJECT, *LEGACY_SEEDS):
            if (self.repo / new).is_file():
                (self.repo / old).parent.mkdir(parents=True, exist_ok=True)
                (self.repo / new).rename(self.repo / old)
                self.write(old, self.read(old).replace(new, old))
        rewrite_lock(self.repo, lambda path: renamed.get(path, path))
        lock = self.read_json(LOCK)
        project = self.read_json(LEGACY_MANIFEST)
        project["modules"]["agents"].setdefault("settings", {})["sessionSteps"] = ["tools/smoke-step"]
        broken = copy.deepcopy(project)
        broken["modules"]["forge"]["extensions"]["github"]["repo"] = ""
        self.write_json(LEGACY_MANIFEST, broken)
        self.commit("chore: прежняя раскладка проекта")
        old = [old for old, _ in (*LEGACY_PROJECT, *LEGACY_SEEDS) if (self.repo / old).is_file()]
        self.expect(msg("smoke_legacy_refused"), self.apply(), 2, reason="forge/github.repo")
        self.check(msg("smoke_legacy_rollback"), all((self.repo / path).is_file() for path in old)
                   and not (self.repo / PROJECT).exists() and self.read_json(LOCK) == lock)
        self.write_json(LEGACY_MANIFEST, project)
        legacy_answers = LEGACY_PROJECT[1][0]
        synced = self.read_json(legacy_answers)
        synced["manifest"] = sha256((self.repo / LEGACY_MANIFEST).read_bytes())
        self.write_json(legacy_answers, synced)
        self.commit("chore: шаги прежней раскладки")
        self.expect(msg("smoke_legacy_apply"), self.apply())
        moved = self.read_json(LOCK)["files"]
        deploy = ".github/workflows/project-deploy.yml"
        self.check(msg("smoke_legacy_moved"), not any((self.repo / path).exists() for path in old)
                   and all(renamed_path in moved for renamed_path in (AREA_MAP, ".github/workflows/project-deploy.yml"))
                   and "sessionSteps" not in self.read_json(PROJECT)["modules"]["agents"].get("settings", {})
                   and self.read_json(PROJECT).get("setup", {}).get("session") == ["bash tools/smoke-step"]
                   and ".github/workflows/deploy.yml" not in self.read(deploy) and deploy in self.read(deploy))
        self.expect(msg("smoke_legacy_verify"), self.harness("verify", "--no-gates"))
        self.commit("chore: перенос прежней раскладки")
        self.wrappers()

    def wrappers(self) -> None:
        """Обертка прежнего каталога шагов из одной строки exec встает командой в список манифеста, остальное называет verify."""
        moved, kept = SETUP_WRAPPERS + "/snapshot/01-docker.sh", SETUP_WRAPPERS + "/session/02-two.sh"
        self.write(moved, '#!/usr/bin/env bash\nexec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)/tools/smoke docker.sh" "$@"\n')
        self.write(kept, "#!/usr/bin/env bash\ncd tools\nexec bash smoke-step\n")
        self.write(SETUP_WRAPPERS + "/session/01-one.sh", "exec bash tools/smoke-one.sh\n")
        self.expect(msg("smoke_wrappers_apply"), self.apply(), reason=moved)
        setup = self.read_json(PROJECT).get("setup", {})
        self.check(msg("smoke_wrappers_moved"), setup.get("snapshot") == ["bash 'tools/smoke docker.sh'"]
                   and setup.get("session") == ["bash tools/smoke-step"]
                   and not (self.repo / moved).exists() and (self.repo / kept).is_file()
                   and (self.repo / SETUP_WRAPPERS / "session/01-one.sh").is_file())
        self.expect(msg("smoke_wrappers_verify"), self.harness("verify", "--no-gates"), 1, reason=kept)
        self.check(msg("smoke_wrappers_synced"), self.read_json(ANSWERS)["manifest"] == sha256((self.repo / PROJECT).read_bytes()))
        self.restore()

    def seed_rules(self) -> None:
        """Стандарт проекта на прежнем месте docs/platform/standards переходит в .agents/rules: текст проекта
        остается, добавляется фронтматтер обоих агентов, ссылки пересчитываются на новый путь."""
        renamed = {new: old for old, new in SEED_RULES}
        fronts = {}
        for old, new in SEED_RULES:
            fronts[new] = self.read(new).split("\n---\n", 1)[0] + "\n---\n"
            (self.repo / new).unlink()
            self.write(old, f"# {Path(old).stem}\n\nПравка проекта - [текст](text.md), [решения](../adr/README.md), "
                       "[документация](/docs/platform/standards/documentation.md).\n\n[g]: ../adr/README.md\n[^1]: Сноска.\n")
        rewrite_lock(self.repo, lambda path: renamed.get(path, path))
        self.commit("chore: стандарты на прежнем месте")
        self.expect(msg("smoke_seed_rules_dry_run"), self.apply()[:-2] + ["--dry-run"], reason=SEED_RULES[0][1])
        self.check(msg("smoke_seed_rules_dry_run_kept"), self.clean() and all((self.repo / old).is_file() for old, _ in SEED_RULES))
        self.expect(msg("smoke_seed_rules_apply"), self.apply(), reason=SEED_RULES[0][1])
        moved = self.read_json(LOCK)["files"]
        self.check(msg("smoke_seed_rules_moved"), all(
            not (self.repo / old).exists() and old not in moved and new in moved
            and self.read(new) == fronts[new] + f"\n# {Path(old).stem}\n\nПравка проекта - [текст](text.md), "
            "[решения](../../docs/platform/adr/README.md), [документация](/.agents/rules/documentation.md).\n\n"
            "[g]: ../../docs/platform/adr/README.md\n[^1]: Сноска.\n" for old, new in SEED_RULES)
            and not (self.repo / "docs/platform/standards").exists())
        self.expect(msg("smoke_seed_rules_check"), [sys.executable, ".harness/scripts/check/check-agent-files.py"])
        self.restore()

    def line_endings(self) -> None:
        """Последнее правило .gitattributes побеждает: блок комплекта уходит под правило проекта * eol=crlf, и
        файлы комплекта остаются с LF, а файлы проекта - с правилом проекта."""
        self.write(".gitattributes", self.read(".gitattributes") + "\n* text=auto eol=crlf\n")
        self.commit("chore: концы строк файла проекта")
        self.expect(msg("smoke_apply_again"), self.apply())
        kit = [".harness/scripts/check/check-all.py", ".githooks/pre-push", ".harness/hooks/session-start.sh"]
        done = run(["git", "check-attr", "eol", "--", *kit, "README.md"], self.repo).stdout.splitlines()
        self.check(msg("smoke_eol_kit"), done == [f"{path}: eol: lf" for path in kit] + ["README.md: eol: crlf"]
                   and self.read(".gitattributes").rstrip().endswith(markers(".gitattributes", "core")[1]))
        self.write(".gitattributes", self.read(".gitattributes").replace("* text=auto eol=crlf\n", ""))
        self.commit("chore: концы строк файла комплекта")

    def windows_paths(self) -> None:
        """Путь Windows с буквой диска вместо пути от корня отклоняет apply в манифесте."""
        converted = "C:/Users/smoke/AppData/Local/Programs/Git/node_modules/"
        project = self.read_json(PROJECT)
        project["docs"]["generatedSegments"] = [converted]
        self.write_json(PROJECT, project)
        self.expect(msg("smoke_msys_manifest"), self.apply(), 2, reason=WINDOWS_REASON)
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
        push = ["bash", "-c", "bash .githooks/pre-push origin url </dev/null"]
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
        probe = ("import sys; sys.path.insert(0, '.harness/scripts'); import script_paths, ci_common; "
                 f"print(*ci_common.changed_files('{self.base}', False), sep='\\n')")
        quoted = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.quotepath", "GIT_CONFIG_VALUE_0": "true"}
        done = run([sys.executable, "-c", probe], self.repo, quoted)
        self.check(msg("smoke_paths_unquoted"), "docs/кириллица.md" in done.stdout.splitlines())
        run(["git", "reset", "-q", "--hard", "HEAD~1"], self.repo)

    def failure_texts(self) -> None:
        """Отказ шага upgrade с выводом на экран называет шаг командой комплекта и отсылает к выводу, а не
        обрывается двоеточием; verify называет инструмент без версии в kit.json по источнику версии."""
        probe = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
                 "from installer import lifecycle, verify; from installer.resources import Refusal\n"
                 "try:\n lifecycle.run('ah.py verify', [sys.executable, '-B', str(Path(sys.argv[1]) / 'ah.py'), 'verify', '--bogus'], "
                 "Path.cwd(), show=True)\nexcept Refusal as error:\n print(error)\n"
                 "kit = {'dependencies': [{'name': 'nope', 'need': 'required', 'source': 'global.json решения', "
                 "'probe': ['harness-smoke-nope', '--version']}]}\n"
                 "print(verify.tools(kit, {})[0].text)")
        lines = run([sys.executable, "-c", probe, str(self.kit)], self.work).stdout.strip().splitlines()
        self.check(msg("smoke_failure_texts"),
                   lines[-2:] == [kit_msg("upgrade_step_failed", "ah.py verify", kit_msg("upgrade_step_above")),
                                  kit_msg("verify_tool_source", "nope", "global.json решения")])

    def upgrade_leftover(self) -> None:
        """Рабочая копия обновления на сборке другой, чем запущенный комплект (прерванный upgrade с другой целью):
        комплект с другим деревом строит список правок status сборки проекта из кеша, а без нее в кеше upgrade
        называет это и не отказывает."""
        work = self.work / "upgrade-leftover"
        (work / LOCK).parent.mkdir(parents=True, exist_ok=True)
        (work / LOCK).write_text(json.dumps({"kit": {"version": "0", "tree": "0" * 64}}), encoding="utf-8")
        probe = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
                 "from installer import lifecycle; lifecycle.overwritten(Path(sys.argv[2]))")
        done = run([sys.executable, "-c", probe, str(self.kit), str(work)], self.work,
                   env={"AGENT_HARNESS_CACHE": str(work / "cache")})
        self.check(msg("smoke_upgrade_leftover"), done.stdout.strip() == kit_msg("upgrade_overwrites_unknown", "0" * 12))
        summary = kit_msg("status_summary", self.read_json(LOCK)["kit"]["version"], "\0", "\0").split("\0")[0]
        other = variant(self.kit, self.work / "leftover", following(self.kit), lambda text: text + "\nsmoke-leftover\n")
        lines = run([sys.executable, "-c", probe, str(other), str(self.repo)], self.repo).stdout.strip().splitlines()
        self.check(msg("smoke_upgrade_cached_status"), bool(lines) and lines[-1].startswith(summary))

    def upgrade_branch(self) -> None:
        """upgrade ведет обновление в основном клоне: переключает его на ветку обновления от базы, повтор на той же
        ветке ничего не переключает, а незакоммиченную правку и неотслеживаемый файл не прячет - отказывает."""
        work = self.work / "upgrade-branch"
        origin, clone = work / "origin.git", work / "clone"
        run(["git", "init", "-q", "--bare", "-b", "develop", str(origin)], self.work)
        run(["git", "clone", "-q", str(origin), str(clone)], self.work)
        (clone / "file.txt").write_text("base\n", encoding="utf-8")
        for command in (["add", "file.txt"], ["commit", "-q", "-m", "chore: база"], ["push", "-q", "origin", "HEAD:develop"]):
            run(["git", "-c", "core.hooksPath=/dev/null", *command], clone)
        probe = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
                 "from installer import lifecycle; from installer.resources import Refusal\n"
                 "try:\n lifecycle.switched(Path(sys.argv[2]), 'develop', 'chore/harness-update-9-9-9')\n"
                 "except Refusal as error:\n print(error)")
        first = run([sys.executable, "-c", probe, str(self.kit), str(clone)], clone)
        current = run(["git", "branch", "--show-current"], clone).stdout.strip()
        again = run([sys.executable, "-c", probe, str(self.kit), str(clone)], clone)
        run(["git", "switch", "-q", "develop"], clone)
        (clone / "file.txt").write_text("правка\n", encoding="utf-8")
        dirty = run([sys.executable, "-c", probe, str(self.kit), str(clone)], clone)
        run(["git", "checkout", "-q", "--", "file.txt"], clone)
        (clone / "notes.txt").write_text("заметка\n", encoding="utf-8")
        loose = run([sys.executable, "-c", probe, str(self.kit), str(clone)], clone)
        self.check(msg("smoke_upgrade_branch"), first.returncode == 0 and not first.stdout.strip()
                   and current == "chore/harness-update-9-9-9" and not again.stdout.strip()
                   and dirty.stdout.strip() == kit_msg("upgrade_dirty", clone, "chore/harness-update-9-9-9")
                   and loose.stdout.strip() == dirty.stdout.strip()
                   and run(["git", "branch", "--show-current"], clone).stdout.strip() == "develop")

    def entry_refresh(self) -> None:
        """Прежнюю вводную AGENTS.md проекта apply меняет одной строкой новой версии, а правила проекта оставляет."""
        from installer.documents import LEGACY_PREAMBLES, seed_parts
        legacy = LEGACY_PREAMBLES["AGENTS.md"][0]
        line = seed_parts("AGENTS.md", (self.kit / "payload" / "AGENTS.md").read_text(encoding="utf-8"))[1]
        words = legacy.split(" ")
        wrapped = " ".join(words[:12]) + "\n" + " ".join(words[12:])
        own = "- правило проекта smoke"
        self.write("AGENTS.md", "# Agents\n\n" + wrapped + "\n\n" + own + "\n")
        done = run(self.apply(), self.repo)
        text = self.read("AGENTS.md")
        self.check(msg("smoke_entry_refresh"), done.returncode == 0 and line in text and own in text
                   and "ah.py install" not in text and "Ниже - правила" not in text)
        self.restore()

    def root_docs_released(self) -> None:
        """Прежние заготовки CONTRIBUTING.md и REVIEW.md из lock.json apply разбирает один раз: пустую удаляет,
        у текста команды снимает только вводную и маркеры, файл без вводной не трогает."""
        from installer.documents import LEGACY_PROXIES
        own = "## Правила smoke\n\nПравило команды.\n"

        def legacy(path: str, body: str) -> str:
            title, proxy = LEGACY_PROXIES[path]
            words = proxy.split(" ")
            return title + "\n\n" + " ".join(words[:10]) + "\n" + " ".join(words[10:]) + "\n\n" + body

        def applied(files: dict[str, str]) -> bool:
            lock = self.read_json(LOCK)
            lock["files"].update({path: {"role": "seed", "module": "core"} for path in LEGACY_PROXIES})
            self.write_json(LOCK, lock)
            for path, text in files.items():
                self.write(path, text)
            return run(self.apply(), self.repo).returncode == 0 and not set(LEGACY_PROXIES) & set(self.read_json(LOCK)["files"])

        bare = "# Contributing\n\n" + own
        first = applied({"CONTRIBUTING.md": bare, "REVIEW.md": legacy("REVIEW.md", own)})
        first = first and self.read("CONTRIBUTING.md") == bare and self.read("REVIEW.md") == "# Review\n\n" + own
        self.restore()
        second = applied({"CONTRIBUTING.md": legacy("CONTRIBUTING.md", "<!-- project:begin -->\n<!-- project:end -->\n"),
                          "REVIEW.md": legacy("REVIEW.md", "<!-- project:begin -->\n" + own + "<!-- project:end -->\n")})
        second = second and not (self.repo / "CONTRIBUTING.md").exists() and self.read("REVIEW.md") == "# Review\n\n" + own
        self.check(msg("smoke_root_docs_released"), first and second)
        self.restore()

    def seeds_retired(self) -> None:
        """Снятую заготовку без правок проекта apply удаляет, а правленную оставляет и называет; строки комплекта со
        ссылкой на удаленную заготовку он переписывает, а на оставшуюся - нет."""
        gates, areas = "docs/platform/architecture/gates.md", "docs/platform/architecture/area-map.md"
        own = "# Карта проекта\n\nПравка команды.\n"
        legacy = "задают [реестры текста](../../docs/platform/architecture/gates.md#реестры-текста)."
        lock = self.read_json(LOCK)
        lock["files"].update({path: {"role": "seed", "module": "core"} for path in (gates, areas)})
        self.write_json(LOCK, lock)
        self.write(gates, (KIT / "tools/fixtures/retired/gates.md").read_text(encoding="utf-8"))
        self.write(areas, own)
        self.write("docs/README.md", self.read("docs/README.md") + "\n"
                   "| [архитектурные гейты](platform/architecture/gates.md) | границы слоев и проверки по стекам |\n"
                   "| [карта областей](platform/architecture/area-map.md) | сопоставление пути с областью и потребители общего слоя |\n")
        if ".agents/rules/text.md" in lock["files"]:
            self.write(".agents/rules/text.md", "# Текст\n\n" + legacy + "\n")
        else:
            self.write("docs/platform/standards/text.md", "# Текст\n\n" + legacy.replace("../../docs/platform/", "../") + "\n")
        done = run(self.apply(), self.repo)
        index, rule = self.read("docs/README.md"), self.read(".agents/rules/text.md")
        self.check(msg("smoke_seeds_retired"), done.returncode == 0 and not (self.repo / gates).exists() and self.read(areas) == own
                   and "platform/architecture/gates.md" not in index and "platform/architecture/area-map.md" in index
                   and legacy not in rule and "(`.harness/docs/gates.md#реестры-текста`)" in rule and areas in done.stdout
                   and not {gates, areas} & set(self.read_json(LOCK)["files"]))
        self.restore()

    def violations(self) -> None:
        self.failure_texts()
        self.entry_refresh()
        self.root_docs_released()
        self.seeds_retired()
        self.upgrade_leftover()
        self.upgrade_branch()
        self.line_endings()
        self.push_line_endings()
        self.unquoted_paths()
        self.windows_paths()
        run(["git", "config", "--unset", "core.hooksPath"], self.repo)
        self.expect(msg("smoke_install_hooks"), [sys.executable, str(self.repo / LOADER), "install"])
        self.check(msg("smoke_install_hooks_path"),
                   run(["git", "config", "--get", "core.hooksPath"], self.repo).stdout.strip() == ".githooks")
        # На Windows chmod бит не снимает, и сценарий там ничего не проверил бы.
        if POSIX_MODES:
            hook = ".githooks/pre-push"
            (self.repo / hook).chmod(0o644)
            self.expect(msg("smoke_apply_again"), self.apply())
            self.check(msg("smoke_exec_restored"), os.access(self.repo / hook, os.X_OK) and self.clean())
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
        self.expect(msg("smoke_seed_ignored"), self.harness("verify", "--no-gates"), -1, reason="docs/README.md: заготовка")
        shutil.rmtree(self.repo / "docs")
        done = run(self.harness("verify", "--no-gates"), self.repo)
        self.check(msg("smoke_seed_removed_ignored"), "заготовка" not in done.stdout + done.stderr)
        self.restore()
        workflow = ".github/workflows/check.yml"
        self.write(workflow, self.read(workflow) + "# smoke-managed-edit\n")
        self.expect(msg("smoke_managed_gate"), [sys.executable, ".harness/scripts/check/check-harness-files.py"], -1,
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
        self.expect(msg("smoke_foreign_gitlab_ci"), [sys.executable, ".harness/scripts/check/check-pipeline.py"])
        self.restore()
        docs = [sys.executable, ".harness/scripts/check/check-agent-files.py"]
        self.write(".cursor/rules/team/legacy.mdc", "---\ndescription: smoke\nalwaysApply: true\n---\n\n# smoke\n")
        self.expect(msg("smoke_nested_rule"), docs, -1, reason=".cursor/rules/team/legacy.mdc")
        self.restore()
        self.write(".cursor/rules/team/harness-own.mdc", "---\ndescription: smoke\nalwaysApply: true\n---\n\n# smoke\n")
        run([sys.executable, ".harness/lib/agent_links.py", "."], self.repo)
        self.check(msg("smoke_nested_rule_kept"), (self.repo / ".cursor/rules/team/harness-own.mdc").is_file())
        self.expect(msg("smoke_nested_rule_prefixed"), docs, -1, reason=".cursor/rules/team/harness-own.mdc")
        (self.repo / ".cursor/rules/team/harness-own.mdc").unlink()
        self.restore()
        self.write(".agents/rules/legacy.mdc", "# smoke\n")
        self.expect(msg("smoke_cursor_agents_rule"), docs, -1, reason=".agents/rules/legacy.mdc")
        self.restore()
        self.rules_moved(docs)
        gate = ".harness/scripts/check/check-adr-refs.py"
        (self.repo / gate).unlink()
        self.expect(msg("smoke_missing_gate"), self.harness("verify", "--no-gates"), -1, reason=gate)
        self.restore()
        manifest = self.read_json(PROJECT)
        manifest["rules"] = {"disabled": [{"id": "adr-reference"}]}
        self.write_json(PROJECT, manifest)
        self.expect(msg("smoke_silent_disable"), self.harness("verify", "--no-gates"), -1, reason="adr-reference")
        self.restore()
        manifest = self.read_json(PROJECT)
        self.write("tools/smoke-rule.py", "print('smoke')\n")
        manifest["rules"] = {"own": [{"id": "smoke-project-rule", "title": "smoke", "doc": "README.md",
                                      "gate": "tools/smoke-rule.py", "command": [sys.executable, "tools/smoke-rule.py"]}]}
        self.write_json(PROJECT, manifest)
        self.expect(msg("smoke_project_rule"), [sys.executable, ".harness/scripts/check/check-all.py", "--base", self.base, "--list"],
                    reason="smoke-project-rule")
        self.restore()

    def rules_moved(self, docs: list[str]) -> None:
        """Правило из одной ссылки, длинное правило и копия документа проходят гейт; правило Cursor из подкаталога переносится в тот же подкаталог без правки текста."""
        front = "---\ndescription: smoke\nglobs: \"**/*\"\nalwaysApply: true\npaths:\n  - \"**/*\"\n---\n\n"
        self.write("docs/team-rule.md", "# Правило команды\n\nКаждая правка несет тест на бизнес-правило.\n")
        self.write(".agents/rules/team.md", front + "# Правило команды\n\nПрочитай и соблюдай [правило](../../docs/team-rule.md).\n")
        manifest = self.read_json(PROJECT)
        manifest["rules"] = {"own": [{"id": "team-rule", "title": "smoke", "doc": "docs/team-rule.md"}]}
        self.write_json(PROJECT, manifest)
        self.commit("docs: правило-указатель")
        self.expect(msg("smoke_pointer_rule"), docs)
        self.write(".cursor/rules/team/legacy.mdc", "---\ndescription: \"smoke: правило\"\nglobs: README.md,**/legacy*.mdc,"
                   ".cursor/skills/team-skill/**\nalwaysApply: false\nowner:\n  team: smoke  # владелец\n---\n\n"
                   "# Старое правило\n\n" + "README проекта пишется по-русски коротко и по делу. " * 6
                   + "Тесты - по [правилу команды](../../../docs/team-rule.md).\n")
        (self.repo / ".cursor/rules/team").mkdir(parents=True, exist_ok=True)
        (self.repo / ".cursor/rules/team/windows.mdc").write_bytes(
            "---\r\ndescription: smoke\r\nglobs: README.md\r\nalwaysApply: false\r\n---\r\n\r\n# Windows\r\n".encode())
        self.write(".claude/rules/team/flow.md", "---\npaths: [\"README.md\", \"docs/**\"]\n---\n\n# Поток\n")
        self.write(".cursor/rules/team/plain.mdc", "---\ndescription: smoke\nalwaysApply: false\n---\n\n# Без матчеров\n")
        self.write(".cursor/skills/team-skill/SKILL.md", "---\nname: team-skill\ndescription: smoke\n---\n\n"
                   "# smoke\n\nПравило - [legacy.mdc](../../rules/team/legacy.mdc), путь `.cursor/rules/team/legacy.mdc`,"
                   " имя legacy.mdc, скиллы в `.cursor/skills`.\n")
        self.commit("docs: правило и скилл в каталогах Cursor")
        junction = self.repo / ".claude/skills"
        if os.path.lexists(junction):
            junction.unlink()
        shutil.copytree(self.repo / ".agents/skills", junction)
        self.expect(msg("smoke_rules_junction"), [sys.executable, "-c", JUNCTION, str(junction),
                    ".harness/scripts/agent/agent-rules.py", "--dry-run"], reason=".agents/rules/team/legacy.md")
        shutil.rmtree(junction)
        self.check(msg("smoke_rules_dry_run_kept"), (self.repo / ".cursor/rules/team/legacy.mdc").is_file())
        self.expect(msg("smoke_rules_moved"), self.harness("install"), reason=".agents/rules/team/plain.md: ")
        windows = (self.repo / ".agents/rules/team/windows.md").read_bytes()
        self.check(msg("smoke_rules_front_kept"), windows.count(b"---\r\n") == 2 and b'  - "README.md"\r\n' in windows
                   and '  - "docs/**"\n' in self.read(".agents/rules/team/flow.md"))
        self.check(msg("smoke_rules_manifest"), self.read_json(PROJECT)["rules"]["own"][0]["doc"] == "docs/team-rule.md")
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
        live["docs"]["liveDocPrefixes"] = [*live["docs"].get("liveDocPrefixes", []), ".agents/skills/"]
        self.write_json(PROJECT, live)
        gates = [docs, [sys.executable, ".harness/scripts/check/check-docs.py", "--area", "docs", "--retired-specs"],
                 [sys.executable, ".harness/scripts/check/check-doc-symbols.py", "--all"],
                 [sys.executable, ".harness/scripts/check/check-adr-refs.py"]]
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
        self.expect(msg("smoke_apply_again"), self.apply(newer))
        self.check(msg("smoke_idempotent"), self.clean())
        rebuilt = variant(newer, self.work / "rebuilt", version, lambda text: text)
        shipped = json.loads((rebuilt / "kit.json").read_text(encoding="utf-8"))
        shipped["digest"] = sha256(b"smoke-rebuilt")
        (rebuilt / "kit.json").write_text(json_text(shipped), encoding="utf-8", newline="\n")
        notice = kit_msg("apply_same_version", version, "\0", "\0").split("\0")[0]
        self.upgrade(msg("smoke_same_version"), rebuilt, reason=notice)
        self.commit(f"chore: пересборка комплекта {version}")
        self.reconfigure()

    def reconfigure(self) -> None:
        """Правка манифеста без apply - отказ verify и гейта конвейера; apply рендерит новое значение."""
        project = self.read_json(PROJECT)
        project["git"]["releaseBranch"] = "smoke-release"
        self.write_json(PROJECT, project)
        moved = kit_msg("verify_manifest_moved", "\0", "\0", "\0").split("\0")[1]
        self.expect(msg("smoke_manifest_moved"), self.harness("verify", "--no-gates"), -1, reason=moved)
        self.expect(msg("smoke_manifest_moved_gate"), [sys.executable, ".harness/scripts/check/check-pipeline.py"], -1,
                    reason=PROJECT)
        lock, answers = self.read(LOCK), self.read(ANSWERS)
        self.write(ANSWERS, "<<<<<<< smoke\n" + answers)
        self.expect(msg("smoke_answers_broken"), self.apply(self.installed), 2, reason=ANSWERS)
        self.check(msg("smoke_answers_broken_untouched"), self.read(LOCK) == lock)
        self.write(ANSWERS, answers)
        self.expect(msg("smoke_apply_again"), self.apply(self.installed))
        self.check(msg("smoke_reconfigure"), "smoke-release" in self.read(".harness/docs/ci-cd.md"))
        state = self.read_json(ANSWERS)
        self.check(msg("smoke_reconfigure_answers"), state["manifest"] == sha256((self.repo / PROJECT).read_bytes())
                   and state["answers"].get("git.releaseBranch") == {"value": "smoke-release", "by": "owner"})
        self.expect(msg("smoke_reconfigure_verify"), self.harness("verify", "--no-gates"))
        self.restore()

    def node(self) -> None:
        app, path = self.repo / "apps/web", "apps/web/eslint.config.js"
        gate = [sys.executable, ".harness/scripts/check/check-node-adapter.py"]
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

    def dotnet(self) -> None:
        """Проект .NET без своих анализаторов: журнал SARIF блока комплекта ловит предупреждение компилятора."""
        solution = self.repo / "src"
        self.plant("Unused.cs", "src/Modules/Sample/Sample.Domain/Shared/Services/Unused.cs")
        run(["dotnet", "build", "Sample.slnx", "-c", "Release"], solution)
        self.expect(msg("smoke_dotnet_diagnostics"), [sys.executable, ".harness/scripts/check/check-build-diagnostics.py",
                                                       "--configuration", "Release"], -1, reason="CS0168")
        self.restore()
        targets = "src/Directory.Build.targets"
        text = self.read(targets)
        start, stop = block_of(text, *markers(targets, "dotnet"))
        self.write(targets, text[:start] + text[stop:])
        self.expect(msg("smoke_apply_again"), self.apply(self.installed))
        self.check(msg("smoke_dotnet_wiring"), block_of(self.read(targets), *markers(targets, "dotnet")) is not None)
        self.restore()
        self.integrity_packaging()

    def integrity_packaging(self) -> None:
        """NoWarn с кодами NuGet и содержимое шаблона dotnet new гейт целостности диагностики не отклоняет."""
        gate = [sys.executable, ".harness/scripts/check/check-diagnostic-integrity.py", "--base", self.installed_head]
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

    def without_ci(self) -> None:
        """Проект без CI: поставщик кода выключен с причиной, модули GitHub неприменимы, приемка идет без их гейтов."""
        self.bootstrap()
        if not self.configure(msg("smoke_no_ci_configure"), SMOKE_ANSWERS[0]):
            return
        project = self.read_json(PROJECT)
        project["modules"]["forge"] = {"off": msg("smoke_no_forge_reason")}
        project["modules"]["runners"] = {"off": kit_msg("off_inapplicable", "forge")}
        project["modules"]["ci-check"] = {"off": kit_msg("off_inapplicable", "forge")}
        self.write_json(PROJECT, project)
        if self.expect(msg("smoke_no_ci_configure"), self.apply()):
            self.check(msg("smoke_notify_absent"), not (self.repo / ".harness/notify").exists())
            self.commit("chore: установка комплекта")
            self.expect(msg("smoke_no_ci_verify"), self.harness("verify"))

    def gitlab_jira(self) -> None:
        """Код и CI в GitLab, задачи в Jira: файлы GitHub не ставятся, ветка и запрос называют задачу ключом Jira."""
        self.bootstrap("git@gitlab.example.com:acme/platform/smoke.git")
        answers = (SMOKE_ANSWERS[0], "modules.forge=gitlab",
                   "modules.forge.extensions.gitlab.project=acme/platform/smoke",
                   "modules.forge.extensions.gitlab.url=https://gitlab.example.com", "modules.tracker=jira",
                   "modules.tracker.extensions.jira.url=https://example.atlassian.net",
                   "modules.tracker.extensions.jira.projects=PROJ", *GITLAB_ANSWERS)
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
        self.server_handover()
        self.gitlab_workflow()
        link = [sys.executable, ".harness/scripts/check/check-pr-issue-link.py"]
        branch = {"PR_BRANCH": "feat/PROJ-12-login", "PR_NUMBER": ""}
        self.expect(msg("smoke_jira_unlinked"), link, -1, reason="PROJ-12", env={**branch, "PR_BODY": "Closes OTHER-3"})
        self.expect(msg("smoke_jira_linked"), link, env={**branch, "PR_BODY": "Closes PROJ-12"})
        run(["git", "checkout", "-q", "-b", "feat/PROJ-7-cart"], self.repo)
        self.write(".git/smoke-message", "feat: вход в корзину\n")
        run(["bash", ".githooks/commit-msg", ".git/smoke-message"], self.repo)
        self.check(msg("smoke_jira_trailer"),
                   "Issue: https://example.atlassian.net/browse/PROJ-7" in self.read(".git/smoke-message"))
        self.write(".git/smoke-message", "Merge branch 'develop' into feat/PROJ-7-cart")
        run(["bash", ".githooks/commit-msg", ".git/smoke-message"], self.repo)
        merged = self.read(".git/smoke-message").splitlines()
        self.check(msg("smoke_trailer_apart"), len(merged) > 2 and merged[1] == "" and merged[2].startswith("Issue: "))
        shutil.copytree(KIT / "tests" / "platform", self.repo / ".harness" / "tests", dirs_exist_ok=True)
        self.expect(msg("smoke_jira_close"), [sys.executable, ".harness/tests/tracker-close.py"])
        self.expect(msg("smoke_gitlab_change"), [sys.executable, ".harness/tests/gitlab-change.py"])
        plan = run([sys.executable, ".harness/scripts/pipeline/pipeline-run.py", "plan", "release"], self.repo)
        self.check(msg("smoke_gitlab_release_plan"), plan.returncode == 0 and ".gitlab/ci/harness.yml" in plan.stdout
                   and ".gitlab/ci/release.yml" in plan.stdout and ".github/" not in plan.stdout)

    def server_handover(self) -> None:
        """Сервер снятого модуля mcp, который прежняя версия писала в конфиги агентов через свой запускатель: apply
        оставляет его проекту прямой командой, Claude Code по-прежнему включает его, вывод его называет, а повтор
        apply не называет снова."""
        from installer.render import script_launcher
        launcher = ".harness/provisioning/scripts/mcp-launch.mjs"
        words = ["ensure-docker-mcp.sh", "--wait", "240", "--", "docker", "mcp", "gateway", "run"]
        node = ["--input-type=module", "-e", script_launcher(launcher), "--", *words]
        lock = self.read_json(LOCK)
        for path in (".mcp.json", ".cursor/mcp.json", ".codex/config.toml"):
            lock["files"].get(path, {}).pop("servers", None)
        config = self.read_json(".mcp.json")
        config["mcpServers"]["docker"] = {"command": "node", "args": node, "timeout": 300000}
        self.write_json(".mcp.json", config)
        settings = self.read_json(".claude/settings.json")
        settings["enabledMcpjsonServers"].append("docker")
        self.write_json(".claude/settings.json", settings)
        lock["files"][".claude/settings.json"]["lists"]["/enabledMcpjsonServers"].append("docker")
        if (self.repo / ".cursor/mcp.json").is_file():
            cursor = self.read_json(".cursor/mcp.json")
            cursor["mcpServers"]["docker"] = {"command": "node", "args": ["${workspaceFolder}/" + launcher, *words]}
            self.write_json(".cursor/mcp.json", cursor)
        codex = (self.repo / ".codex/config.toml").is_file()
        if codex:
            end = "# harness:end core"
            table = f"[mcp_servers.docker]\ncommand = \"node\"\nargs = {json.dumps(node)}\nstartup_timeout_sec = 300\n\n"
            self.write(".codex/config.toml", self.read(".codex/config.toml").replace(end, table + end, 1))
        self.write_json(LOCK, lock)
        done = run(self.apply(), self.repo)
        plain = {"command": "docker", "args": ["mcp", "gateway", "run"]}
        servers = [self.read_json(".mcp.json")["mcpServers"]["docker"]]
        if (self.repo / ".cursor/mcp.json").is_file():
            servers.append(self.read_json(".cursor/mcp.json")["mcpServers"]["docker"])
        if codex:
            text = self.read(".codex/config.toml")
            servers.append(tomllib.loads(text)["mcp_servers"]["docker"])
            codex = text.index("# project:begin") < text.index("[mcp_servers.docker]") < text.index("# project:end") \
                and self.expect(msg("smoke_server_handover_verify"), self.harness("verify", "--no-gates"))
        again = run(self.apply(), self.repo)
        self.check(msg("smoke_server_handover"), done.returncode == 0 and all(
            {key: server.get(key) for key in plain} == plain for server in servers)
            and "docker" in self.read_json(".claude/settings.json")["enabledMcpjsonServers"]
            and ".mcp.json: docker" in done.stdout and codex is not False
            and again.returncode == 0 and ".mcp.json: docker" not in again.stdout)
        self.restore()

    def gitlab_plain(self) -> None:
        """GitLab без ревью и агента в CI: задания событий и workflow комплекта не ставятся, блок комплекта не несет
        default, и задание проекта на образе без Python в корне .gitlab-ci.yml гейт принимает."""
        self.bootstrap("git@gitlab.example.com:acme/platform/smoke.git")
        answers = (SMOKE_ANSWERS[0], "modules.forge=gitlab", "modules.forge.extensions.gitlab.project=acme/platform/smoke",
                   "modules.forge.extensions.gitlab.url=https://gitlab.example.com", "modules.githooks=commit-msg,pre-push")
        if not self.configure(msg("smoke_gitlab_plain_configure"), *answers):
            return
        root, kit = self.read(".gitlab-ci.yml"), self.read(GITLAB_CI)
        self.check(msg("smoke_gitlab_plain_files"), not (self.repo / ".gitlab/ci/events.yml").exists()
                   and "events.yml" not in root and "default:" not in root and "before_script" not in root
                   and "\nworkflow:" not in "\n" + kit and "harness-check:" in kit and ".harness-install:" in kit)
        self.write(".gitlab-ci.yml", root.replace("# project:begin\n",
                                                  "# project:begin\nbuild:\n  image: alpine:3.20\n  script:\n    - echo build\n"))
        self.commit("chore: установка комплекта")
        self.expect(msg("smoke_gitlab_plain_gate"), [sys.executable, ".harness/scripts/check/check-pipeline.py"])
        self.expect(msg("smoke_gitlab_plain_verify"), self.harness("verify"))
        gate = [sys.executable, ".harness/scripts/check/check-pipeline.py"]
        own = self.read(".gitlab-ci.yml")
        self.write(".gitlab-ci.yml", own.replace("# project:begin\n", "# project:begin\nstages: [build]\n\n"))
        self.expect(msg("smoke_gitlab_stages_lost"), gate, -1, reason="test")
        self.write(".gitlab-ci.yml", own.replace("# project:begin\n", "# project:begin\nstages:  # свои\n- build\n- test  # гейты\n\n"))
        self.expect(msg("smoke_gitlab_stages_kept"), gate)
        self.restore()
        project = self.read_json(PROJECT)
        del project["modules"]["ci-check"]
        self.write_json(PROJECT, project)
        self.expect(msg("smoke_apply_new_module"), self.apply())
        entry = self.read_json(PROJECT)["modules"].get("ci-check")
        self.check(msg("smoke_apply_new_module_kept"), entry == {"extensions": {}} and "harness-check:" in self.read(GITLAB_CI))
        self.restore()

    def unchecked(self) -> None:
        """Ответ "нет" на вопрос о проверке в CI: Check и его файлы не ставятся, ревью и агент задач в CI выключены."""
        self.bootstrap()
        if not self.configure(msg("smoke_unchecked_configure"), *stack_answers(self.adapters), SMOKE_ANSWERS[0],
                              *FORGE_ANSWERS, "modules.ci-check=off", "modules.review=on", "modules.githooks=commit-msg,pre-push"):
            return
        modules = self.read_json(PROJECT)["modules"]
        self.check(msg("smoke_unchecked_files"), "off" in modules["ci-check"] and "off" in modules["review"]
                   and "off" in modules["issue-agent"]
                   and not any((self.repo / path).exists() for path in (".github/workflows/check.yml",
                                                                        ".github/workflows/project-check.yml",
                                                                        ".github/actions")))
        self.commit("chore: установка комплекта")
        self.expect(msg("smoke_unchecked_verify"), self.harness("verify", "--no-gates"))

    def gitlab_workflow(self) -> None:
        """Свой workflow проекта в файле include перекрывает workflow комплекта: apply называет правила, которые
        проект переносит в начало своих rules, check-pipeline.py отказывает без них и принимает с ними."""
        own = ".gitlab/ci/project.yml"
        rules = '  rules:\n    - if: $CI_PIPELINE_SOURCE == "merge_request_event"\n    - when: never\n'
        self.write(own, "workflow:\n" + rules)
        self.write(".gitlab-ci.yml", self.read(".gitlab-ci.yml").rstrip("\n")
                   + f"\n  - local: {own}\n    rules:\n      - if: $HARNESS_PIPELINE == null\n")
        self.commit("ci: свой workflow проекта")
        gate = [sys.executable, ".harness/scripts/check/check-pipeline.py"]
        self.expect(msg("smoke_gitlab_workflow_named"), self.apply(), reason="HARNESS_RELEASE")
        self.expect(msg("smoke_gitlab_workflow_lost"), gate, -1, reason=own)
        kit = "\n".join(self.read(".gitlab/ci/harness.yml").split("workflow:\n", 1)[1].split("\n\n", 1)[0]
                        .splitlines()[1:])
        kept = [line for line in kit.splitlines() if line.strip() != "- when: always"]
        self.write(own, "workflow:\n  rules:\n" + "\n".join(kept) + "\n" + rules.split("\n", 1)[1])
        self.expect(msg("smoke_gitlab_workflow_kept"), gate)
        self.restore()

    def sided(self, shape: str, absent: tuple[str, ...]) -> None:
        """Проект одной стороны: форма и стек из ответов владельца, адаптер и гейты стека другой стороны не ставятся."""
        self.bootstrap()
        agents = ("cursor",) if shape == "frontend" else ("claude-code", "codex")
        answers = ["modules.agents=" + ",".join(agents), *stack_answers(self.adapters), *FORGE_ANSWERS, *TOOL_ANSWERS]
        if not self.configure(msg("smoke_side_configure", shape), *answers):
            return
        lock = self.read_json(LOCK)
        self.check(msg("smoke_side_absent", shape), all(not (self.repo / path).exists() and path in lock["absent"]
                                                        for path in absent))
        self.check(msg("smoke_side_lsp", shape),
                   [server["id"] for server in self.read_json(LSP_CONFIG)["servers"]] == SIDE_LSP[shape]
                   and self.agent_mcp("lsp") and ("cursor" not in agents or (self.repo / ".cursor" / "cli.json").is_file())
                   and ("claude-code" not in agents
                        or self.read_json(".claude/settings.json")["env"]["MCP_TIMEOUT"] == "300000"))
        if "node" in self.adapters:
            config = self.read("apps/web/eslint.config.js")
            self.write("apps/web/eslint.config.js", "export default [];\n")
            self.expect(msg("smoke_node_remediation"), self.apply(), reason="apps/web): eslint.config")
            self.write("apps/web/eslint.config.js", config)
        self.commit("chore: установка комплекта")
        self.expect(msg("smoke_side_verify", shape), self.harness("verify"))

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
                   and set(self.read_json(LOCK)["kit"]) <= {"name", "version", "repository", "commit", "tree"})
        (self.repo / EDITED).unlink()
        self.expect(msg("smoke_lock_cache"), loader)
        self.check(msg("smoke_lock_restored"), self.clean() and (self.repo / ".harness/kit/ah.py").is_file())
        newer = variant(self.kit, self.work, following(self.kit), lambda text: text + "\nsmoke-kit-line\n")
        run(["git", "switch", "-qc", "newer"], self.repo)
        self.expect(msg("smoke_apply"), self.apply(newer))
        self.commit("chore: установка новой версии комплекта")
        self.expect(msg("smoke_lock_branch"), ["git", "switch", "-q", "develop"])
        older = not self.read(EDITED).endswith("smoke-kit-line\n") and self.linked()
        self.expect(msg("smoke_lock_branch"), ["git", "switch", "-q", "newer"])
        self.check(msg("smoke_lock_versions"), older and self.read(EDITED).endswith("smoke-kit-line\n") and self.linked()
                   and self.clean())
        read = run([sys.executable, "-c", "import sys; sys.path.insert(0, '.harness/scripts'); import ci_common; "
                    f"sys.stdout.write(ci_common.base_read('develop', {EDITED!r}).decode())"], self.repo)
        self.check(msg("smoke_base_reader"), read.returncode == 0 and bool(read.stdout)
                   and "smoke-kit-line" not in read.stdout)
        self.expect(msg("smoke_lock_branch"), ["git", "switch", "-q", "develop"])
        self.released(newer)

    def agent_hook(self, agent: str, root: Path, session: str = SMOKE_SESSION) -> list[str]:
        """Команда хука инструмента агента из его настройки в рабочей копии, как ее запускает агент. Сессия
        конвейера - сессия с файлом состояния: хук сессии вне конвейера загрузчик не передает."""
        if session == SMOKE_SESSION:
            state = loader().session_file(root, session)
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
        lock["kit"].pop("commit", None)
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
        passed = True
        for _ in range(3):
            exclude.write_text("", encoding="utf-8")
            started = [subprocess.Popen([sys.executable, str(tree / LOADER), "install"], cwd=tree, env=ENV,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for tree in trees * 2]
            passed &= all(process.wait() == 0 for process in started)
        text = exclude.read_text(encoding="utf-8")
        self.check(msg("smoke_exclude_locked"), kept)
        self.check(msg("smoke_exclude_parallel"), pruned and passed and text.count("# harness:begin ") == len(trees)
                   and not exclude.with_name("exclude.lock").exists()
                   and all(not run(["git", "status", "--porcelain"], tree).stdout.strip() for tree in trees))

    def released(self, newer: Path) -> None:
        """Выпуск площадки - каталог file://: загрузчик скачивает архив версии lock без kit.commit в пустой кеш и
        сверяет его с kit.tree, а upgrade --version ставит следующую версию."""
        releases = self.work / "releases"
        lock = self.read_json(LOCK)
        lock["kit"]["repository"] = releases.as_uri()
        for kit in (self.kit, newer):
            shipped = json.loads((kit / "kit.json").read_text(encoding="utf-8"))
            published = releases / loader().release({**lock["kit"], "version": shipped["version"]}).removeprefix(releases.as_uri() + "/")
            published.parent.mkdir(parents=True, exist_ok=True)
            data = self.archive_of(kit).read_bytes()
            published.write_bytes(data)
            published.with_name(published.name + ".sha256").write_text(f"{sha256(data)}  {published.name}\n")
        version = shipped["version"]
        self.write_json(LOCK, lock)
        self.commit("chore: установка комплекта из выпуска")
        empty = {"AGENT_HARNESS_CACHE": str(self.work / "download-cache")}
        self.expect(msg("smoke_release_download"), [sys.executable, str(self.repo / LOADER), "install"], env=empty)
        self.check(msg("smoke_release_cached"), (self.work / "download-cache" / lock["kit"]["tree"] / "ah.py").is_file())
        self.expect(msg("smoke_upgrade_no_terminal"), self.harness("upgrade", "--version", version, "--no-pr"))
        self.check(msg("smoke_upgraded"), self.read_json(LOCK)["kit"]["version"] == version
                   and self.read(EDITED).endswith("smoke-kit-line\n"))
        self.expect(msg("smoke_upgrade_current"), self.installer(newer) + ["upgrade", "--target", str(self.repo),
                                                                          "--new-archive", str(self.archive_of(newer)), "--no-pr"],
                    reason=kit_msg("upgrade_current", version, "\0").split("\0")[0])

    def handover(self) -> None:
        """Каталог скилла, который прежняя версия ставила, а новая передала проекту записью released с "/": обновление
        оставляет файлы, ставит их в индекс и называет каталог в выводе. Прежний параметр docs.vendoredSkills манифеста и
        ответов настройка снимает. Затем
        конфиги агентов прежней версии, которые новая не ставит (нет стека и стендов): сервер снятого модуля mcp
        остается проекту, сервер комплекта снимается."""
        folder, skill = ".agents/skills/smoke-pack/", ".agents/skills/smoke-pack/SKILL.md"
        older = variant(self.kit, self.work / "handover-older", following(self.kit), lambda text: text)
        (older / "payload" / skill).parent.mkdir(parents=True)
        (older / "payload" / skill).write_text("---\nname: smoke-pack\ndescription: smoke\n---\n\n# smoke\n", encoding="utf-8")
        newer = variant(self.kit, self.work / "handover-newer", following(older), lambda text: text)
        for kit, edit in ((older, lambda shipped: shipped["files"].update({skill: {"module": "core", "role": "managed"}})),
                          (newer, lambda shipped: shipped["released"].append(folder))):
            shipped = json.loads((kit / "kit.json").read_text(encoding="utf-8"))
            edit(shipped)
            (kit / "kit.json").write_text(json_text(shipped), encoding="utf-8", newline="\n")
        self.bootstrap()
        if not self.configure(msg("smoke_configure"), *self.answers(), kit=older):
            return
        self.commit("chore: установка комплекта")
        placed = (self.repo / skill).is_file() and self.clean()
        done = self.init(newer)
        handed = f"{kit_msg('state_released'):<14} {folder}"
        self.check(msg("smoke_handover"), placed and done.code == 0 and handed in done.output
                   and f"A  {skill}" in run(["git", "status", "--porcelain", "--untracked-files=all"], self.repo).stdout.splitlines())
        self.commit("chore: обновление комплекта")
        project, state = self.read_json(PROJECT), self.read_json(ANSWERS)
        project["docs"]["vendoredSkills"] = ["smoke-pack"]
        state["answers"]["docs.vendoredSkills"] = {"value": ["smoke-pack"], "by": "owner"}
        self.write_json(PROJECT, project)
        self.write_json(ANSWERS, state)
        again = self.init(newer)
        self.check(msg("smoke_vendored_retired"), again.code == 0 and "vendoredSkills" not in self.read_json(PROJECT)["docs"]
                   and "docs.vendoredSkills" not in self.read_json(ANSWERS)["answers"])
        self.commit("chore: повторная настройка комплекта")
        context7 = {"type": "http", "url": "https://mcp.context7.com/mcp"}
        self.write_json(".mcp.json", {"mcpServers": {"lsp": {"command": "node", "args": []}, "context7": context7}})
        self.write(".codex/config.toml", "# harness:begin core\n[mcp_servers.context7]\nurl = \"https://mcp.context7.com/mcp\"\n"
                   "# harness:end core\n")
        lock = self.read_json(LOCK)
        lock["files"][".mcp.json"] = {"role": "json", "module": "stack/dotnet", "lists": {}}
        lock["files"][".codex/config.toml"] = {"role": "block", "block": "core", "module": "stack/dotnet", "sha256": "0", "created": True}
        self.write_json(LOCK, lock)
        kept = run(self.apply(newer), self.repo)
        codex = tomllib.loads(self.read(".codex/config.toml")) if (self.repo / ".codex/config.toml").is_file() else {}
        self.check(msg("smoke_server_kept"), kept.returncode == 0 and self.read_json(".mcp.json") == {"mcpServers": {"context7": context7}}
                   and codex.get("mcp_servers", {}).get("context7", {}).get("url") == context7["url"]
                   and "harness:begin" not in self.read(".codex/config.toml") and ".mcp.json: context7" in kept.stdout
                   and ".codex/config.toml: context7" in kept.stdout)

    def committed(self) -> None:
        """Установка по коммиту без выпуска: lock закрепляет коммит репозитория комплекта, загрузчик собирает
        комплект из его исходника в пустой кеш, а upgrade --commit ставит следующий коммит ветки."""
        source, out = self.work / "source", self.work / "source-build"
        source.mkdir(parents=True)
        run(["git", "init", "-q", "-b", "develop"], source)
        listed = run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], KIT).stdout.split("\0")
        for path in filter(None, listed):
            if (KIT / path).is_file():
                (source / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(KIT / path, source / path)
        run(["git", "add", "-A"], source)
        run(["git", "commit", "-qm", "kit"], source)
        first = self.commit_build(source, out)
        self.bootstrap()
        if not self.configure(msg("smoke_configure"), *self.answers(), kit=first):
            return
        self.installed = first
        lock = self.read_json(LOCK)
        old = lock["kit"].get("commit", "")
        self.check(msg("smoke_commit_pinned"), old == run(["git", "rev-parse", "HEAD"], source).stdout.strip())
        missing = (self.work / "missing-kit").as_uri()
        lock["kit"]["repository"] = missing
        self.write_json(LOCK, lock)
        self.commit("chore: установка комплекта")
        head = run(["git", "symbolic-ref", "HEAD"], self.repo).stdout
        hook = {"AGENT_HARNESS_CACHE": str(self.work / "commit-cache"), "GIT_CONFIG_COUNT": "2",
                "GIT_CONFIG_KEY_0": "core.autocrlf", "GIT_CONFIG_VALUE_0": "true",
                "GIT_CONFIG_KEY_1": f"url.{source.as_uri()}.insteadOf", "GIT_CONFIG_VALUE_1": missing,
                "GIT_DIR": str(self.repo / ".git"), "GIT_WORK_TREE": str(self.repo)}
        self.expect(msg("smoke_commit_built"), [sys.executable, str(self.repo / LOADER), "install"], env=hook)
        self.check(msg("smoke_commit_hook"), self.clean() and not (self.repo / ".git" / "shallow").exists()
                   and run(["git", "symbolic-ref", "HEAD"], self.repo).stdout == head)
        self.check(msg("smoke_commit_cached"), (self.work / "commit-cache" / lock["kit"]["tree"] / "ah.py").is_file())
        edited = source / "payload" / EDITED
        edited.write_text(edited.read_text(encoding="utf-8") + "\nsmoke-kit-line\n", encoding="utf-8", newline="\n")
        run(["git", "commit", "-qam", "kit next"], source)
        new = run(["git", "rev-parse", "HEAD"], source).stdout.strip()
        lock = self.read_json(LOCK)
        lock["kit"]["repository"] = source.as_uri()
        self.write_json(LOCK, lock)
        self.answered(msg("smoke_commit_upgrade"), self.terminal(self.harness("upgrade", "--commit", "develop", "--no-pr")))
        self.check(msg("smoke_commit_upgraded"), self.read_json(LOCK)["kit"].get("commit") == new
                   and self.read(EDITED).endswith("smoke-kit-line\n"))
        lock = self.read_json(LOCK)
        lock["kit"]["repository"] = source.as_uri()
        self.write_json(LOCK, lock)
        self.commit("chore: установка следующей сборки комплекта")
        self.expect(msg("smoke_commit_current"), self.harness("upgrade", "--commit", "develop", "--no-pr"),
                    reason=kit_msg("upgrade_current", "\0", "\0").split("\0")[0])

    def commit_build(self, source: Path, out: Path) -> Path:
        """Сборка kit.py build --commit из чистого checkout: архив несет коммит, а каталог распакован рядом."""
        run([sys.executable, str(source / "tools" / "kit.py"), "build", "--out", str(out), "--commit"], source)
        (packed,) = out.glob("*.tar.gz")
        unpacked = out / "unpacked"
        unpack(packed, unpacked)
        (folder,) = unpacked.iterdir()
        self.archives[folder] = packed
        return folder

    def bare(self) -> None:
        """Голая установка: ah init на пустом репозитории без ответов ставит только ядро, verify - без ошибок."""
        self.bootstrap()
        if not self.answered(msg("smoke_bare_init"), self.init()):
            return
        modules = self.read_json(PROJECT)["modules"]
        enabled = {name for name, entry in modules.items() if isinstance(entry, dict) and "off" not in entry}
        self.check(msg("smoke_bare_core"), enabled == {"agents", "backend", "ci-check", "forge", "runners"}
                   and modules["backend"].get("extensions") == {} and not self.read_json(PROJECT).get("apps")
                   and list(modules["agents"]["extensions"]) == ["claude-code"]
                   and modules["forge"]["extensions"].get("github", {}).get("repo") == "example/smoke")
        self.commit("chore: установка комплекта")
        self.check(msg("smoke_bare_no_checks"), not any((self.repo / path).exists() for path in BARE_ABSENT))
        self.expect(msg("smoke_bare_agent_files"), [sys.executable, ".harness/scripts/check/check-agent-files.py"])
        readme, claude = self.read("README.md"), self.read("CLAUDE.md")
        self.write("README.md", readme + "".join(f"Строка описания проекта {index}.\n" for index in range(40)))
        self.expect(msg("smoke_readme_not_core"), [sys.executable, ".harness/scripts/check/check-agent-files.py"])
        self.write("README.md", readme)
        self.write("CLAUDE.md", claude + "".join(f"- правило {index}\n" for index in range(40)))
        self.commit("docs: правила агента")
        self.expect(msg("smoke_instructions_gate"), [sys.executable, ".harness/scripts/check/check-all.py", "--base", "HEAD~1"],
                    1, reason="CLAUDE.md")
        run(["git", "reset", "-q", "--hard", "HEAD~1"], self.repo)
        gate = self.repo / ".harness/scripts/check/check-docs.py"
        shutil.copyfile(self.kit / "payload/.harness/scripts/check/check-docs.py", gate)
        self.expect(msg("smoke_bare_links"), [sys.executable, ".harness/scripts/check/check-docs.py", "--anchors"])
        gate.unlink()
        self.expect(msg("smoke_bare_gates"), [sys.executable, ".harness/scripts/check/check-all.py", "--base", "origin/develop"],
                    reason="prose")
        self.expect(msg("smoke_bare_verify"), self.harness("verify"))
        done = run(["git", "checkout", "-q", self.base], self.repo)
        self.check(msg("smoke_bare_checkout"), done.returncode == 0 and not done.stderr.strip())
        run(["git", "checkout", "-q", "develop"], self.repo)

    def initialized(self) -> None:
        """init без терминала отказывает и ничего не пишет; init в терминале с ответами в answers.json
        ставит оболочку, манифест, lock и версию в кеше, а повторный init ничего не меняет."""
        self.bootstrap()
        self.untouched(msg("smoke_init_no_terminal"), self.installer() + ["init", "--archive", str(self.archive_of(self.kit)),
                                                                          "--target", str(self.repo)], kit_msg("prompt_terminal", "init"))
        self.seed(dict(pair.split("=", 1) for pair in self.answers()))
        run(["git", "remote", "rename", "origin", "upstream"], self.repo)
        self.answered(msg("smoke_init_no_origin"), self.init(), 2, kit_msg("init_no_origin", self.repo))
        self.check(msg("smoke_init_no_origin"), not (self.repo / LOCK).exists())
        run(["git", "remote", "rename", "upstream", "origin"], self.repo)
        if not self.answered(msg("smoke_init"), self.init()):
            return
        stored = self.read_json(ANSWERS)["answers"]
        self.check(msg("smoke_init_state"), self.read_json(LOCK)["kit"].get("tree") == archive_build(self.archive_of(self.kit))[2]
                   and self.linked() and (self.repo / PROJECT).is_file()
                   and "project.name" in stored
                   and all(stored.get(key, {}).get("by") == "default" for key in ("agents.cli", "agents.tools")))
        self.commit("chore: установка комплекта")
        if self.answered(msg("smoke_init_again"), self.init()):
            self.check(msg("smoke_init_idempotent"), self.clean())
        state, installed = self.read_json(ANSWERS), self.read_json(INSTALLED_CATALOG)
        for name in ("check-text", "test-usefulness"):
            state["answers"].pop(f"modules.{name}", None)
            installed["modules"].pop(name, None)
        self.write_json(ANSWERS, state)
        self.write_json(INSTALLED_CATALOG, installed)
        if self.answered(msg("smoke_init_checks_kept"), self.init()):
            modules = self.read_json(PROJECT)["modules"]
            self.check(msg("smoke_init_checks_kept"), sorted(modules.get("check-text", {}).get("extensions", {}))
                       == ["code-comments", "docs", "text-registry"] and "off" not in modules.get("test-usefulness", {"off": 1}))

    def untouched(self, title: str, command: list[str], reason: str, env: dict[str, str] | None = None) -> None:
        """Команда без терминала: отказ с кодом 2 и причиной, рабочая копия не изменилась."""
        done = run(command, self.repo, env)
        passed = done.returncode == 2 and reason in done.stdout + done.stderr and self.clean()
        self.check(title, passed)
        if not passed:
            print(done.stdout + done.stderr, flush=True)

    def prompted(self) -> None:
        """Вопросы в терминале: questionary ставится в кеш, дерево идет по порядку с меткой типа ответа, уточнение
        приходит только по выбранному ответу, change задает дерево заново с прежними ответами."""
        self.bootstrap()
        found = self.init(keys={"modules.review": UP + b"\r"})
        stored = self.read_json(ANSWERS)["answers"] if (self.repo / ANSWERS).is_file() else {}
        order = ["project.name", "git.baseBranch", "git.releaseBranch", "modules.ci-check", "modules.tracker", "modules.agents", "modules.review",
                 "extras", "modules.ci-agent"]
        self.check(msg("smoke_prompt"), found.code == 0 and (self.repo / PROJECT).is_file()
                   and stored.get("modules.review") == {"value": "on", "by": "owner"}
                   and stored.get("modules.agents.settings.review", {}).get("value") == "ci")
        self.check(msg("smoke_prompt_tree"), len(found.asked) == len(order) and labelled(found) and all(
            line.startswith(question_text(key)) for line, key in zip(found.asked, order)))
        manifest = self.read(PROJECT) if (self.repo / PROJECT).is_file() else ""
        changed = self.change()
        self.check(msg("smoke_prompt_change"), changed.code == 0 and all(asked(changed, key) for key in order)
                   and self.read(PROJECT) == manifest)
        state = self.read_json(ANSWERS)
        state["reopened"] = {"modules.agents": state["answers"].pop("modules.agents")["value"]}
        self.write_json(ANSWERS, state)
        resumed = self.change()
        self.check(msg("smoke_prompt_resume"), resumed.code == 0 and resumed.asked[:1] != []
                   and resumed.asked[0].startswith(question_text("modules.agents")) and self.read(PROJECT) == manifest)
        project = self.read_json(PROJECT)
        rule = {"id": "prose", "reason": msg("smoke_no_forge_reason"), "replacement": msg("smoke_no_forge_reason")}
        project["rules"] = {"disabled": [rule]}
        self.write_json(PROJECT, project)
        again = [self.change(), self.change()]
        self.check(msg("smoke_prompt_rules"), all(done.code == 0 for done in again)
                   and self.read_json(PROJECT).get("rules", {}).get("disabled") == [rule]
                   and asked(again[1], "extras") and not self.read_json(ANSWERS).get("reopened"))
        script = "tools/env.sh"
        self.write(script, "#!/usr/bin/env bash\n")
        self.seed({"modules.agents.settings.envScript": script})
        self.init()
        fact = self.change()
        stored = self.read_json(ANSWERS)["answers"].get("modules.agents.settings.envScript", {})
        self.check(msg("smoke_prompt_fact"), fact.code == 0 and not any("envScript" in line for line in fact.asked)
                   and stored.get("value") == script
                   and self.read_json(PROJECT)["modules"]["agents"]["settings"]["envScript"] == script)

    def scripted(self) -> None:
        """install.sh выпуска: без терминала отказывает до загрузки, в терминале скачивает архив версии, сверяет
        sha256 и ставит проект через ah init."""
        self.bootstrap()
        shipped = json.loads((self.kit / "kit.json").read_text(encoding="utf-8"))
        releases = (self.work / "script-releases").as_uri()
        published = Path(loader().release({**shipped, "repository": releases}).removeprefix("file://"))
        published.parent.mkdir(parents=True, exist_ok=True)
        data = self.archive_of(self.kit).read_bytes()
        published.write_bytes(data)
        checksum = published.with_name(published.name + ".sha256")
        env = {"AGENT_HARNESS_NAME": shipped["name"], "AGENT_HARNESS_VERSION": shipped["version"],
               "AGENT_HARNESS_REPOSITORY": releases}
        script = ["bash", str(KIT / "install.sh")]
        checksum.write_text(f"{sha256(data)}  {published.name}\n")
        self.untouched(msg("smoke_script_no_terminal"), script, "только в терминале", env)
        checksum.write_text(f"{'0' * 64}  {published.name}\n")
        self.answered(msg("smoke_script_sha"), self.terminal(script, env=env), 2, "sha256")
        checksum.write_text(f"{sha256(data)}  {published.name}\n")
        self.seed(dict(pair.split("=", 1) for pair in self.answers()))
        if self.answered(msg("smoke_script"), self.terminal(script, env=env)):
            self.check(msg("smoke_script_state"), self.linked() and (self.repo / PROJECT).is_file())

    def linked(self) -> bool:
        """Каталог комплекта ведет на версию в кеше, которую называет lock.json текущей ветки."""
        pinned = Path(ENV["AGENT_HARNESS_CACHE"]) / self.read_json(LOCK)["kit"]["tree"]
        return (self.repo / ".harness/kit").resolve() == pinned.resolve()

    def sequence(self) -> None:
        """Вопросы настройки для одного дерева идут в одном порядке и дают один манифест; решения вне дерева
        берут значение по умолчанию каталога без вопроса."""
        self.bootstrap()
        scripted = dict(pair.split("=", 1) for pair in self.answers())
        walks = [self.walk(scripted) for _ in range(2)]
        self.check(msg("smoke_next_stable"), all(walks) and (walks[0][0].asked, walks[0][1]) == (walks[1][0].asked, walks[1][1]))
        first = walks[0][0] if walks[0] else Dialog(1, "", [])
        self.check(msg("smoke_next_static"), labelled(first) and not any(
            "agents" in line and "cli" in line for line in first.asked))
        stored = self.read_json(ANSWERS)["answers"] if walks[1] else {}
        self.check(msg("smoke_next_empty"), stored.get("modules.alert-triage.settings.environment") == {"value": "", "by": "default"})
        self.check(msg("smoke_next_setting"), stored.get("modules.agents.settings.pushback", {}).get("value") == "full")

    def runner_roles(self) -> None:
        """Раннеры следуют из поставщика кода без вопроса: метки ролей - только у включенных ролей."""
        self.bootstrap()
        scripted = dict(pair.split("=", 1) for pair in (SMOKE_ANSWERS[0], *FORGE_ANSWERS[:2], "modules.ci-agent=off",
                                                        "modules.release=off"))
        walked = self.walk(scripted)
        runners = self.read_json(PROJECT)["modules"]["runners"].get("extensions", {}) if walked else {}
        self.check(msg("smoke_runner_roles"), walked is not None and list(runners) == ["github-actions"]
                   and set(runners["github-actions"]) == {"check", "variables"})

    def forget(self) -> None:
        for path in (PROJECT, ANSWERS):
            (self.repo / path).unlink(missing_ok=True)

    def seed(self, scripted: dict) -> None:
        """Ответы сценария владелец записал в answers.json: терминал подставляет их, а init не спрашивает."""
        path = self.repo / ANSWERS
        state = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        state.setdefault("answers", {}).update({key: {"raw": value, "by": "owner"} for key, value in scripted.items()})
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def walk(self, scripted: dict, keys: dict | None = None) -> tuple[Dialog, str] | None:
        """Установка с нуля: дерево без слоя, ответы сценария в answers.json, ah init в терминале. Итог - диалог и
        манифест; ответ сценария остается ответом владельца."""
        self.restore()
        self.forget()
        self.seed(scripted)
        done = self.init(keys=keys)
        stored = self.read_json(ANSWERS).get("answers", {}) if (self.repo / ANSWERS).is_file() else {}
        lost = [key for key in scripted if stored.get(key, {}).get("by") != "owner" or "value" not in stored[key]]
        if done.code or lost:
            print(done.output[-4000:] + "\n" + msg("smoke_answers_lost", ", ".join(lost)), flush=True)
            return None
        return done, self.read(PROJECT)

    def packed(self, full: bool) -> None:
        """Архив под решения: одни решения - один архив байт в байт, файлов стека другой стороны в нем нет,
        а настройка из него спрашивает только факты проекта."""
        self.work.mkdir(parents=True, exist_ok=True)
        config = self.work / "backend.json"
        config.write_text(json.dumps({"decisions": BACKEND_DECISIONS}), encoding="utf-8")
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
        self.check(msg("smoke_pack_trimmed"), not any((kit / "payload" / path).exists() for path in NODE_FILES)
                   and all((kit / "payload" / path).is_file() for path in DOTNET_FILES)
                   and all((kit / path).is_file() for path in (CONFIG, *GUIDES, "skills/harness-init/SKILL.md"))
                   and not any("{{" in (kit / guide).read_text(encoding="utf-8") for guide in GUIDES))
        self.adapters = ["dotnet"]
        self.archives[kit] = archives[0]
        self.bootstrap()
        self.seed(dict(pair.split("=", 1) for pair in (*STACK_ANSWERS["dotnet"][1:], "apps=dotnet", *FORGE_ANSWERS[1:2],
                                                        *FORGE_ANSWERS[3:])))
        first = self.init(kit)
        named = self.read_json(ANSWERS)["answers"].get("project.name", {}).get("by") if first.code == 0 else None
        self.check(msg("smoke_pack_facts"), not any(asked(first, key) for key in BACKEND_DECISIONS) and named is not None)
        if self.answered(msg("smoke_pack_init"), first):
            self.installed = kit
            self.check(msg("smoke_pack_absent"), set(NODE_FILES) <= set(self.read_json(LOCK)["absent"]))
            if full:
                self.expect(msg("smoke_pack_verify"), self.harness("verify", "--no-gates"))


def smoke(kit_folder: Path, adapters: list[str], kit: dict) -> list[str]:
    with tempfile.TemporaryDirectory() as folder:
        ENV["AGENT_HARNESS_CACHE"] = str(Path(folder) / "cache")
        scenario = Smoke(kit_folder, adapters, Path(folder))
        if scenario.install():
            scenario.isolated(kit)
            scenario.gates()
            scenario.preservation()
            scenario.extensions()
            scenario.legacy()
            scenario.seed_rules()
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
        script = Smoke(kit_folder, [], root / "script")
        script.scripted()
        terminal = Smoke(kit_folder, [], root / "prompt")
        terminal.prompted()
        pinned = Smoke(kit_folder, [], root / "commit")
        pinned.committed()
        handover = Smoke(kit_folder, [], root / "handover")
        handover.handover()
        offline = Smoke(kit_folder, [], root / "no-ci")
        offline.without_ci()
        roles = Smoke(kit_folder, [], root / "roles")
        roles.runner_roles()
        steps = Smoke(kit_folder, adapters, root / "sequence")
        steps.sequence()
        packed = Smoke(kit_folder, [], root / "pack")
        packed.packed(bool(adapters))
        hosted = Smoke(kit_folder, [], root / "gitlab")
        hosted.gitlab_jira()
        plain = Smoke(kit_folder, [], root / "gitlab-plain")
        plain.gitlab_plain()
        unchecked = Smoke(kit_folder, [name for name in adapters if name == "node"], root / "unchecked")
        unchecked.unchecked()
        sides = []
        for shape, adapter, absent in (("backend", "dotnet", NODE_FILES), ("frontend", "node", DOTNET_FILES))[:2 * bool(adapters)]:
            sides.append(Smoke(kit_folder, [adapter], root / shape))
            sides[-1].sided(shape, absent)
        return [problem for each in (scenario, locked, initialized, bare, script, terminal, pinned, handover, offline, roles, steps, packed, hosted, plain, unchecked, *sides) for problem in each.problems]


