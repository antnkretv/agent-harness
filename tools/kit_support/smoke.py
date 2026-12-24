from __future__ import annotations

import contextlib
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from installer.archive import archive
from installer.documents import json_text
from installer.resources import INSTALLED_ABSENT, INSTALLED_FILES, LOADER, LOCK, PROJECT, SETTINGS, sha256
from installer.resources import KIT_ENTRY, KIT_MANIFEST, LINE, source_of
from installer.resources import msg as installer_msg
from installer.lock_install import loader, record_path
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
    OWN_HOOK,
    OWN_HOOKS,
    SMOKE_ANSWERS,
)
from .prompt_checks import uncalled_prompts
from .terminal import ENTER, Dialog, dialog

SELF_TESTS = (("self_manifest", ["bash", ".harness/tests/manifest.sh"]),
              ("self_hooks", [sys.executable, ".harness/tests/hooks.py"]),
              ("self_review_plan", [sys.executable, ".harness/tests/review-plan.py"]),
              ("self_agent_run", [sys.executable, ".harness/tests/agent-run.py"]),
              ("self_text_forms", [sys.executable, ".harness/tests/text-forms.py"]),
              ("self_agent_cli", [sys.executable, ".harness/tests/agent-cli.py"]),
              ("self_release_flow", [sys.executable, ".harness/tests/release-flow.py"]),
              ("self_agent_failure", [sys.executable, ".harness/tests/agent-failure.py"]),
              ("self_trusted_tree", [sys.executable, ".harness/tests/trusted-tree.py"]),
              ("self_review_wait", [sys.executable, ".harness/tests/review-wait.py"]),
              ("self_agent_permissions", [sys.executable, ".harness/tests/agent-permissions.py"]),
              ("self_notify_slack", [sys.executable, ".harness/tests/notify-slack.py"]),
              ("self_base_rules", [sys.executable, ".harness/tests/base-rules.py"]))

ENV = {**{key: value for key, value in os.environ.items() if key != "HARNESS_AGENT_RUN"
          and not key.startswith("HARNESS_TASK_") and not key.endswith("_TOKEN")
          and key not in ("GITHUB_REPOSITORY", "GITHUB_API_URL", "GITHUB_SERVER_URL", "GITHUB_GRAPHQL_URL")},
       **IDENTITY, "PYTHONIOENCODING": "utf-8"}

SLOWEST = 5


def pairs(answers) -> dict[str, str]:
    """Ответы сценария вида ключ=значение - таблицей, как их передают флаги --answer."""
    return dict(pair.split("=", 1) for pair in answers)


def matrix_cases(base: dict[str, str]) -> list[tuple[str, dict[str, str]]]:
    """Варианты матрицы по каталогу поверх базы: каждое расширение модуля, включение модуля без расширений и
    выключение модуля базы. Ответ варианта несет обязательные настройки и модули из requires, которых нет в базе."""
    modules = {**catalog()["modules"], "git": catalog()["git"]}

    def key(name: str) -> str:
        return name if name == "git" else f"modules.{name}"

    def switch(name: str, value: str) -> tuple[str, str]:
        meta = modules[name].get("extensions", {}).get(value, {})
        return (f"{key(name)}.extensions.{value}", "on") if "question" in meta or f"{name}/{value}" in catalog()["extras"] else (key(name), value)

    def chosen(name: str, value: str) -> bool:
        return base.get(key(name), "off") not in ("off", "") and (not value or value in base[key(name)].split(","))

    def answered(name: str, value: str) -> dict[str, str]:
        module, found = modules[name], dict([switch(name, value)])
        if value == "off":
            return found
        for prefix, settings in ((f"{key(name)}.settings", module.get("settings", {})),
                                 (f"{key(name)}.extensions.{value}.settings",
                                  module.get("extensions", {}).get(value, {}).get("settings", {}))):
            found |= {f"{prefix}.{key}": MATRIX_VALUES[key] for key, setting in settings.items()
                      if setting.get("required") or key in MATRIX_VALUES}
        for requirement in module.get("requires", []) + module.get("extensions", {}).get(value, {}).get("requires", []):
            if not any(chosen(*option.partition("/")[::2]) for option in requirement.split("|")):
                needed, _, extension = requirement.split("|")[0].partition("/")
                found = answered(needed, extension or next(iter(modules[needed].get("extensions", {})), "on")) | found
        return found

    cases = []
    for name, module in catalog()["modules"].items():
        if any(option.startswith("stack/") for requirement in module.get("requires", []) for option in requirement.split("|")):
            continue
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
    return {"HOME": str(home), "USERPROFILE": str(home), "DOTNET_CLI_HOME": str(home / "dotnet-cli"),
            "GH_CONFIG_DIR": str(home / "gh-config")}


@contextlib.contextmanager
def forge_api():
    """REST GitHub на 127.0.0.1: заголовки авторизации пишет в served, после строки refused отвечает 401."""
    served: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            refused = "refused" in served
            served.append(self.headers.get("Authorization") or "")
            body = b'{"message": "denied"}' if refused else b"[]" if self.path.endswith("/labels") else b"{}"
            self.send_response(401 if refused else 200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", served
    finally:
        server.shutdown()
        server.server_close()


def kit_cache() -> Path:
    return Path(ENV["HOME"]) / ".cache"


def tree_hashes(folder: Path) -> dict[str, str]:
    return {path.relative_to(folder).as_posix(): sha256(path.read_bytes()) for path in sorted(folder.rglob("*"))
            if path.is_file() and "__pycache__" not in path.parts}


GLOSSARY_FILE = ".vale/styles/HumanizedText/Glossary.yml"
GLOSSARY = ".agents/rules/text-glossary.md"
RULES_OFF = ("comment-layer",)
PROVISIONING = ".harness/kit/utils/provisioning/scripts/"
LSP_CONFIG = ".harness/kit/utils/provisioning/lsp-mcp.json"
LSP_SERVERS = {"dotnet": "csharp", "node": "typescript"}
STACK_IGNORED = {"dotnet": [], "node": ["package-lock.json"]}
MODULE_FILES = (".vale.ini", ".vale", ".gitleaks.toml", PROVISIONING + "ensure-vale.sh", PROVISIONING + "ensure-gitleaks.sh")
CORE_FILES = (".harness/kit/hooks/comments-file.sh", ".agents/skills/ah-simplify-code/SKILL.md")
EXTRA_MODULES = ("prose", "secret-scan")


def ci_question(extension: str) -> str:
    return catalog()["modules"]["ci"]["extensions"][extension]["question"]


def agent_question(extension: str) -> str:
    return catalog()["modules"]["ci"]["extensions"][extension]["settings"]["agent"]["question"]


def asked(done, *extensions: str) -> bool:
    return any(title.startswith(agent_question(extension)) for extension in extensions for title in done.asked)


def rule_holds(expression: str, env: dict[str, str]) -> bool:
    """Условие rules GitLab на значениях переменных: сравнения ==, !=, =~, !~, наличие переменной, &&, || и скобки."""
    text = re.sub(r'\$(\w+)\s*(==|!=)\s*"([^"]*)"', lambda found: str((env.get(found[1], "") == found[3]) == (found[2] == "==")),
                  expression)
    text = re.sub(r"\$(\w+)\s*(=~|!~)\s*/((?:[^/\\]|\\.)*)/",
                  lambda found: str(bool(re.search(found[3], env.get(found[1], ""))) == (found[2] == "=~")), text)
    text = re.sub(r"\$(\w+)", lambda found: str(bool(env.get(found[1]))), text)
    return eval(text.replace("&&", " and ").replace("||", " or "), {"__builtins__": {}})


def started_jobs(text: str, env: dict[str, str]) -> list[str]:
    """Задания файла GitLab, которые правила rules запускают при этих переменных."""
    jobs, current = {}, ""
    for line in text.splitlines():
        if re.fullmatch(r"[\w.-]+:", line):
            current = line[:-1]
        elif found := re.fullmatch(r"\s+- if: (.+)", line):
            jobs.setdefault(current, []).append(found[1])
    return sorted(job for job, rules in jobs.items() if any(rule_holds(rule, env) for rule in rules))


def step(name: str, *args) -> str:
    return " ".join([name, *map(str, args)])


class Smoke:
    """Установка в пустой репозиторий без файлов источника и сценарии против нее: печатаются отказы и самые долгие шаги.
    Сценарии идут подряд, поэтому конец предыдущего шага у них общий."""

    step_end = 0.0

    def __init__(self, kit_folder: Path, adapters: list[str], work: Path):
        self.kit, self.adapters, self.work = kit_folder, adapters, work
        self.installed = kit_folder
        self.repo = work / "project"
        self.problems: list[str] = []
        self.times: list[tuple[float, str]] = []
        self.failed = 0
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

    def upgrade(self, kit: Path) -> list[str]:
        return [*self.installer(kit), "upgrade", "--target", str(self.repo), "--new-archive", str(self.archive_of(kit))]

    def expect(self, title: str, command: list[str], code: int = 0, cwd: Path | None = None, reason: str = "",
               env: dict[str, str] | None = None) -> bool:
        """Отказ засчитывается, только если вывод называет ожидаемую причину: иначе отказал бы не тот гейт."""
        done = run(command, cwd or self.repo, env)
        passed = (done.returncode == code if code >= 0 else done.returncode != 0) and reason in done.stdout + done.stderr
        self.record(title, passed, done.returncode)
        if not passed:
            print(done.stdout + done.stderr, flush=True)
        return passed

    def check(self, title: str, condition: bool) -> None:
        self.record(title, condition, "-")

    def record(self, title: str, passed: bool, code: int | str) -> None:
        """Время шага идет от конца предыдущего, вместе с подготовкой."""
        now = time.monotonic()
        self.times.append((now - Smoke.step_end, f"{self.work.name}: {title}"))
        Smoke.step_end = now
        if not passed:
            self.failed += 1
            print("  FAIL  " + title, flush=True)
            self.problems.append(msg("kit_smoke_failed", title, code))

    def settled(self, shape: str) -> None:
        """Повторный apply установленного дерева не меняет ни файлов, ни их прав и индекса."""
        def state() -> tuple[dict[str, str], str]:
            return self.snapshot(), run(["git", "status", "--porcelain"], self.repo).stdout

        tree = state()
        self.expect("apply_again", self.apply(self.installed))
        self.check(step("idempotent", shape), state() == tree)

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

    def own_hooks(self) -> bool:
        return all(OWN_HOOK in self.read(path) for path in OWN_HOOKS)

    def read(self, path: str) -> str:
        return (self.repo / path).read_text(encoding="utf-8")

    def said(self, registry: str, key: str, text: str) -> bool:
        """Текст несет сообщение реестра проекта: все части шаблона вокруг подстановок."""
        template = dict(LINE.findall(self.read(registry)))[key]
        return all(part.strip() in text for part in template.split("%s") if part.strip())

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
        for path, data in OWN_HOOKS.items():
            self.write_json(path, data)
        self.commit("chore: свои хуки агентов")
        self.seed(pairs(self.answers()))
        if not self.answered("configure", self.init()):
            return False
        verified = run(self.harness("verify"), self.repo).stdout
        self.check("own_hooks_init", self.own_hooks()
                   and not any(installer_msg("verify_edited_json", path) in verified for path in OWN_HOOKS))
        written = self.read_json(PROJECT).get("docs", {})
        self.check("docs_existing_only", "features" not in written and all((self.repo / path).exists() for path in written.values()))
        files = json.loads((self.kit / KIT_MANIFEST).read_text(encoding="utf-8"))["files"]
        rules = [path for path, meta in files.items() if path.startswith(".agents/rules/ah-") and meta.get("module") == "core"]
        excluded = (self.repo / ".git/info/exclude").read_text(encoding="utf-8").splitlines()
        tracked = run(["git", "ls-files", "--cached", "--", ".agents/rules"], self.repo).stdout.splitlines()
        forms = (".harness/kit/templates/change/request.md", ".harness/kit/templates/issue/request.md")
        visible = run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], self.repo).stdout.splitlines()
        platform = (".github/pull_request_template.md", ".github/ISSUE_TEMPLATE.md", ".gitlab/merge_request_templates/")
        self.check("forms_untracked", all((self.repo / path).is_file() and path not in visible for path in forms)
                   and not any(path.startswith((*platform, ".harness/templates/", ".harness/kit/templates/")) for path in visible))
        self.check("forms_read", self.drafted("ChangeBody"))
        render = [sys.executable, ".harness/kit/scripts/text_templates.py", "render", "commit/message",
                  "--set", "CommitSubject=chore: установка комплекта", "--set"]
        refused = run(render + ["CommitBody=" + " ".join(["слово"] * 101)], self.repo)
        self.check("commit_render_refused", refused.returncode != 0 and not refused.stdout)
        done = run(render + ["CommitBody=установка комплекта"], self.repo)
        self.check("commit_render", done.returncode == 0 and done.stdout.startswith("chore: установка комплекта"))
        refused = run([sys.executable, ".harness/kit/scripts/text_templates.py", "render", "change/description",
                       "--set", "FirstUnknown=1", "--set", "SecondUnknown=2"], self.repo)
        self.check("render_all_problems", refused.returncode != 0
                   and all(name in refused.stdout + refused.stderr for name in ("FirstUnknown", "SecondUnknown")))
        self.check("rules_untracked", bool(rules) and all((self.repo / path).is_file() and "/" + path in excluded
                                                                     and path not in tracked for path in rules))
        self.commit("chore: установка комплекта")
        ignore = self.repo / ".gitignore"
        left = run(["git", "checkout", "-q", self.base], self.repo).returncode == 0 \
            and not (ignore.exists() and "# harness:begin core" in ignore.read_text(encoding="utf-8"))
        elsewhere = run(["git", "status", "--porcelain", "--untracked-files=all"], self.repo).stdout.splitlines()
        back = run(["git", "checkout", "-q", "-"], self.repo).returncode == 0
        self.check("local_ignored_elsewhere", left and back and (self.repo / SETTINGS).is_file() and record_path(self.repo).is_file()
                   and not any(line[3:].startswith(".harness/") for line in elsewhere))
        exclude = self.repo / ".git/info/exclude"
        settled = exclude.read_bytes()
        exclude.write_bytes(settled.replace(b"# harness:end core\n", b"/stale-line\n# harness:end core\n"))
        ignore.write_text(self.read(".gitignore").replace("# harness:end core\n", "/stale-line\n/kept-line\n# harness:end core\n")
                          .replace("# project:end\n", "/kept-line\n# project:end\n"), encoding="utf-8")
        done = run(self.apply() + ["--stage-gates"], self.repo)
        self.check("stage_gates", done.returncode == 0)
        self.check("own_hooks_apply", self.own_hooks())
        named = [line for line in done.stdout.splitlines() if "-line" in line]
        self.check("ignore_dropped", len(named) == 1 and "/stale-line" in named[0] and "/kept-line" not in named[0]
                   and "/stale-line" not in self.read(".gitignore"))
        self.check("exclude_settled", exclude.read_bytes() == settled)
        project = self.read_json(PROJECT)
        self.check("stage_clean", not any(entry.get("enabled") is False for entry in project.get("rules", {}).values()))
        self.commit("chore: гейты на коде проекта")
        self.installed_head = run(["git", "rev-parse", "HEAD"], self.repo).stdout.strip()
        return self.expect("verify", self.harness("verify"))

    def gates(self) -> None:
        """Повторный apply ничего не меняет, гейты установленного проекта зеленые, а самопроверки слоя платформы
        проходят в установленном дереве."""
        self.settled("gates")
        self.expect("check_all", [sys.executable, ".harness/kit/scripts/check/check-all.py", "--base", self.base])
        self.expect("kit_anchors", [sys.executable, ".harness/kit/scripts/check/check-docs.py", "--anchors", "--kit-files"])
        trimmed = self.read_json(PROJECT)
        del trimmed["modules"]["agents"]["settings"]["rounds"], trimmed["rules"]["pr-size"]["settings"]["lines"]
        trimmed["ignored"] = ["smoke-team/"]
        trimmed["rules"]["pr-size"]["settings"]["files"] = 77
        self.write_json(PROJECT, trimmed)
        self.expect("defaults_reinstall", self.apply())
        refilled = self.read_json(PROJECT)
        run(["git", "checkout", "-q", "HEAD", "--", PROJECT], self.repo)
        self.check("defaults_refilled", "rounds" in refilled["modules"]["agents"]["settings"]
                   and "lines" in refilled["rules"]["pr-size"]["settings"] and refilled["rules"]["pr-size"]["settings"]["files"] == 77
                   and refilled["ignored"] == ["smoke-team/"])
        tracked = run(["git", "ls-files", "--", ".harness"], self.repo).stdout.split()
        self.check("reference_local", (self.repo / ".harness/kit/reference/gates.md").is_file()
                   and not any(path.startswith(".harness/kit/") for path in tracked)
                   and "](reference/" in self.read(".harness/kit/process.md"))
        saved = (self.repo / PROJECT).read_text(encoding="utf-8")
        limited = self.read_json(PROJECT)
        limited.setdefault("rules", {})["pr-size"] = {"enabled": True, "settings": {"files": 1, "lines": 1}}
        limited["docs"]["features"] = "docs/absent-features"
        self.write_json(PROJECT, limited)
        self.expect("symbols_nothing", [sys.executable, ".harness/kit/scripts/check/check-doc-symbols.py"])
        self.expect("plan_change", [sys.executable, ".harness/kit/scripts/pipeline/pipeline-run.py", "plan", "change"],
                    reason='"steps"')
        self.expect("pr_size_over", [sys.executable, ".harness/kit/scripts/check/check-pr-size.py", "--base", self.base],
                    1)
        team = json.loads(saved)
        team["ignored"].append("smoke-team/")
        self.write_json(PROJECT, team)
        planted = ("deps/kept.txt", "smoke-team/view.txt")
        for path in planted:
            self.write(path, "smoke\n")
        run(["git", "add", "--", *planted], self.repo)
        listed = run([sys.executable, ".harness/kit/scripts/check/check-pr-size.py", "--files", "--base", self.base],
                     self.repo).stdout.splitlines()
        run(["git", "rm", "-q", "-f", "--", *planted], self.repo)
        (self.repo / PROJECT).write_text(saved, encoding="utf-8")
        self.check("pr_size_files", "docs/README.md" in listed and "deps/kept.txt" in listed and LOCK not in listed
                   and "smoke-team/view.txt" not in listed
                   and not any(path.startswith(".harness/hooks/") for path in listed))
        uncalled = uncalled_prompts(self.repo, run)
        self.check("prompts_called", not uncalled)
        if uncalled:
            print("\n".join(uncalled), flush=True)
        (self.repo / ".harness/kit").unlink()
        commands = [hook["command"] for groups in self.read_json(".claude/settings.json")["hooks"].values()
                    for group in groups for hook in group["hooks"]]
        hooks = [run(["bash", "-c", f"printf '{{}}' | {command}"], self.repo, {"CLAUDE_PROJECT_DIR": str(self.repo)})
                 for command in commands]
        self.check("hooks_unlinked_silent", all(done.returncode == 0 and not done.stdout + done.stderr for done in hooks)
                   and not (self.repo / ".harness/kit").exists())
        relinked = run([sys.executable, LOADER, "install"], self.repo)
        self.check("hooks_relinked", relinked.returncode == 0 and self.linked())
        shutil.copytree(KIT / "tests" / "platform", self.repo / ".harness" / "tests", dirs_exist_ok=True)
        for key, command in SELF_TESTS:
            self.expect(key, command)
        self.check("session_absent", not (self.repo / ".harness" / "session").exists())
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
            self.expect(step("python_search", name), ["bash", "-c", probe], code, reason=said,
                        env={**env, "PATH": f"{path}{os.pathsep}{system}"})

    def traced(self, name: str) -> tuple[str, Path]:
        """PATH, в котором команда name пишет свои аргументы в журнал и зовет настоящую."""
        folder, log = self.work / "traced", self.work / f"{name}.log"
        folder.mkdir(exist_ok=True)
        (folder / name).write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{log}"\nexec "{shutil.which(name)}" "$@"\n', encoding="utf-8")
        (folder / name).chmod(0o755)
        return f"{folder}{os.pathsep}{ENV['PATH']}", log

    def reinstalled(self) -> None:
        """Хуки checkout и merge ставят слой заново, только если lock.json или манифест изменились или нет записи
        установки, которую пишет установщик."""
        path, log = self.traced("python3")

        def installs(*commands: list[str], unrecorded: bool = False) -> int:
            log.unlink(missing_ok=True)
            if unrecorded:
                record_path(self.repo).unlink(missing_ok=True)
            for command in commands:
                run(command, self.repo, {"PATH": path})
            return log.read_text(encoding="utf-8").count("ah.py install") if log.is_file() and record_path(self.repo).is_file() else 0

        merge, detach = ["git", "merge", "-q", "--ff-only", "same"], ["git", "switch", "-q", "--detach", "develop"]
        run(["git", "switch", "-qc", "same"], self.repo)
        self.write("README.md", "# smoke same\n")
        self.commit("docs: правка вне комплекта")
        self.check("githooks_unchanged_skip", installs(detach, merge) == 0)
        self.check("githooks_unrecorded_checkout", installs(["git", "switch", "-q", "develop"], unrecorded=True) == 1)
        self.check("githooks_unrecorded_merge", installs(detach) == 0 and installs(merge, unrecorded=True) == 1)
        self.check("githooks_changed_install", installs(["git", "switch", "-q", "--detach", self.base], ["git", "switch", "-q", "develop"]) == 1)
        run(["git", "branch", "-qD", "same"], self.repo)

    def kit_copy(self) -> None:
        """setup.kitCopy ставит в .harness/kit копию сборки: другая сборка ее переписывает, свежий клон в CI получает
        копию той же командой, false возвращает ссылку."""
        kit, install = self.repo / ".harness/kit", [sys.executable, LOADER, "install"]
        run(["git", "switch", "-qc", "kit-copy"], self.repo)
        project = self.read_json(PROJECT)
        project["setup"] = {**project.get("setup", {}), "kitCopy": True}
        self.write_json(PROJECT, project)
        self.commit("build: копия комплекта")
        copied = run(install, self.repo).returncode == 0 and kit.is_dir() and not kit.is_symlink()
        self.check("kit_copy_dir", copied and (kit / "lib/manifest.py").is_file()
                   and all(os.access(hook, os.X_OK) for hook in (kit / "githooks").iterdir()))
        if copied:
            (kit / ".copy").write_text("stale", encoding="utf-8")
            (kit / "leftover").write_text("", encoding="utf-8")
        run(install, self.repo)
        self.check("kit_copy_rebuilt", copied and kit.is_dir() and not kit.is_symlink() and not (kit / "leftover").exists()
                   and (kit / ".copy").read_text(encoding="utf-8") != "stale")
        clone = self.work / "kit-copy-clone"
        run(["git", "clone", "-q", str(self.repo), str(clone)], self.work)
        fresh = run(install, clone, {"CI": "true", "GITHUB_ACTIONS": "true"})
        self.check("kit_copy_ci_clone", fresh.returncode == 0 and (clone / ".harness/kit").is_dir()
                   and not (clone / ".harness/kit").is_symlink() and (clone / ".harness/kit/lib/manifest.py").is_file())
        shutil.rmtree(clone, ignore_errors=True)
        run(["git", "switch", "-q", "develop"], self.repo)
        run(["git", "branch", "-qD", "kit-copy"], self.repo)
        self.restore()
        self.check("kit_copy_off", self.linked())

    def refusals(self) -> None:
        """Каждый класс гейта отказывает на заведомом нарушении и называет его."""
        check = ".harness/kit/scripts/check/"
        self.write(".agents/skills/demo/SKILL.md", "token = ghp_" + "Zx8Kq2Lm4Np6Rs8Tv0Wy2Ab4Cd6Ef8Gh0Ij2\n")
        self.expect("skill_secret", [sys.executable, check + "check-all.py", "--base", self.base, "--tree"],
                    1, reason="FAIL secret-scan")
        self.restore()
        self.write("scripts/smoke/messages.env", "MSG_smoke_dash='Строка — с тире'\n")
        self.expect("prose_registry", [sys.executable, check + "vale-lint.py", "--files", "scripts/smoke/messages.env"],
                    -1, reason="smoke_dash")
        self.restore()
        self.write("docs/broken.md", "# Ссылка\n\n[Битая](gone.md).\n")
        run(["git", "add", "--", "docs/broken.md"], self.repo)
        self.expect("broken_link", [sys.executable, check + "check-docs.py", "--anchors"], -1, reason="gone.md")
        self.restore()
        self.write("docs/kit-link.md", "# Ссылка\n\n[Правила](../.harness/kit/AGENTS.md).\n")
        run(["git", "add", "--", "docs/kit-link.md"], self.repo)
        self.expect("kit_link", [sys.executable, check + "check-docs.py", "--anchors"], -1, reason="docs/kit-link.md")
        self.restore()
        self.write("tools/labels.ts", 'export const label = "Общий";\n')
        run(["git", "add", "--", "tools/labels.ts"], self.repo)
        self.expect("registry_literal", [sys.executable, check + "check-text-registry.py"], -1, reason="tools/labels.ts")
        self.restore()
        workflow = ".github/workflows/check.yml"
        self.write(workflow, self.read(workflow) + "# smoke-managed-edit\n")
        self.expect("managed_gate", [sys.executable, check + "check-harness-files.py"], -1, reason=workflow)
        self.restore()
        rule = self.repo / ".agents/rules/ah-text-style.md"
        text = rule.read_bytes()
        rule.write_bytes(text + b"\n# smoke-lock-edit\n")
        self.expect("lock_extend", [sys.executable, check + "check-harness-files.py"], -1, reason=".agents/rules/text-style.md")
        rule.write_bytes(text)
        variant = ".harness/kit/prompts/steps/develop/start/start.md"
        prompt = self.read(variant)
        (self.repo / variant).unlink()
        self.expect("variant_missing", [sys.executable, check + "check-pipeline.py"], -1, reason=variant)
        self.write(variant, prompt)
        self.write(".agents/rules/legacy.mdc", "# smoke\n")
        self.expect("cursor_agents_rule", [sys.executable, check + "check-agent-files.py"], -1,
                    reason=".agents/rules/legacy.mdc")
        self.restore()
        nested = "vendor/kit/AGENTS.md"
        self.write(nested, "# Vendor\n")
        run(["git", "add", "--", nested], self.repo)
        self.expect("nested_instructions", [sys.executable, check + "check-agent-files.py"], -1, reason=nested)
        manifest = self.read_json(PROJECT)
        self.write_json(PROJECT, {**manifest, "ignored": [*manifest.get("ignored", []), "vendor/**"]})
        done = run([sys.executable, check + "check-agent-files.py"], self.repo)
        self.check("nested_instructions_ignored", nested not in done.stdout + done.stderr)
        self.restore()
        manifest = self.read_json(PROJECT)
        manifest["rules"] = {"adr-reference": {"enabled": "false"}}
        self.write_json(PROJECT, manifest)
        self.expect("silent_disable", self.harness("verify", "--no-gates"), -1, reason="adr-reference")
        self.restore()
        self.write("smoke.cs", "class Smoke \n{\n}\n")
        self.commit("chore: пробел в конце строки")
        self.expect("push_blank", ["bash", "-c", "bash .harness/kit/githooks/run/pre-push origin url </dev/null"], -1,
                    reason="trailing whitespace")
        run(["git", "reset", "-q", "--hard", "HEAD~1"], self.repo)

    def foreign_agent(self) -> None:
        kit = (self.repo / ".harness/kit").resolve()
        catalog_path = kit / "state" / "modules.json"
        saved = catalog_path.read_text(encoding="utf-8")
        data = json.loads(saved)
        agents = data["modules"]["agents"]["extensions"]
        provider = {**next(iter(agents.values()))["provider"], "hook": "probe", "folder": ".probe", "journaled": True}
        agents["probe"] = {"title": "Probe", "adapter": "agent_probe.Probe", "provider": provider}
        adapter = kit / "lib" / "agent_probe.py"
        try:
            catalog_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            adapter.write_text("from agent_hook import Agent\n\n\nclass Probe(Agent):\n"
                               "    def refuse(self, event, text):\n        return {'probe': event, 'deny': text}, 0\n\n"
                               "    def subagents(self, items):\n"
                               "        return [(item['ask'], item['said']) for item in items if 'ask' in item]\n",
                               encoding="utf-8")
            payload = json.dumps({"tool_name": "Read", "tool_input": {"file_path": SETTINGS}})
            done = run(["bash", "-c", f"printf '%s' '{payload}' | .harness/hooks/python.cmd .harness/hooks/dispatch.py agent-gate probe tool"],
                       self.repo)
            answer = json.loads(done.stdout or "{}")
            self.check("probe_settings_denied", done.returncode == 0 and answer.get("probe") == "tool" and bool(answer.get("deny")))
            for kind in ("probe",):
                journal, prompt, response = (self.work / f"{kind}.{name}" for name in ("jsonl", "prompt.md", "response.md"))
                verify = ("import sys\nsys.path[:0] = ['.harness/kit/lib', '.harness/kit/scripts']\nimport session_log\n"
                          f"state = {{'agent': {kind!r}, 'agents': {{{kind!r}: {{'journals': [{str(journal)!r}]}}}}}}\n"
                          "session_log.subagent_answered(session_log.runner(state), session_log.session_journal(state), "
                          f"{str(prompt)!r}, {str(response)!r})\n")
                issue = verify.rpartition("session_log.subagent_answered(")[0] + (
                    f"session_log.issue(__import__('pathlib').Path({str(prompt)!r}), 'Проверь дифф', state)\n")
                path = f"Выполни инструкцию из {prompt}."
                for title, ask, asked, code in (("subagent_journaled", "Проверь дифф", "Проверь дифф", 0),
                                                ("subagent_other", "Проверь дифф", "Проверь другое", -1),
                                                ("subagent_path", path, "Проверь дифф", 0),
                                                ("subagent_path_stale", path, "", -1),
                                                ("subagent_path_reissued", path, "Проверь дифф", 0)):
                    journal.write_text(json.dumps({"ask": ask, "said": "Находок нет"}, ensure_ascii=False) + "\n", encoding="utf-8")
                    prompt.write_text(asked if title.endswith("reissued") else asked + "\n", encoding="utf-8")
                    if title.endswith("reissued"):
                        Path(f"{prompt}.named").write_text("0\n", encoding="utf-8")
                    if not asked or title.endswith("reissued"):
                        run([sys.executable, "-c", issue], self.repo)
                    response.unlink(missing_ok=True)
                    self.expect(step(title, kind), [sys.executable, "-c", verify], code, reason="" if code == 0 else str(journal))
                    self.check(step(title + "_response", kind), response.is_file() == (code == 0))
        finally:
            catalog_path.write_text(saved, encoding="utf-8")
            adapter.unlink(missing_ok=True)

    def drafted(self, name: str) -> bool:
        done = run([sys.executable, ".harness/kit/scripts/text_templates.py", "form", name], self.repo)
        return done.returncode == 0 and "<!-- fill -->" in done.stdout

    def templated(self) -> None:
        folder = ".harness/project/templates/"
        templates = [sys.executable, ".harness/kit/scripts/text_templates.py"]
        body = self.work / "body.md"
        self.write(folder + "change/request.md", "## Суть\n\n<!-- fill -->\n")
        form = run(templates + ["form", "ChangeBody"], self.repo)
        self.check("project_form", form.returncode == 0)
        body.write_text(form.stdout.replace("<!-- fill -->", "Суть изменения"), encoding="utf-8")
        text = run(templates + ["render", "change/description", "--set-file", f"ChangeBody={body}"], self.repo)
        self.check("project_description_form", text.returncode == 0 and "## Суть" in text.stdout)
        opened = subprocess.run([sys.executable, ".harness/kit/lib/forge.py", "open-change", "--head", "probe", "--base", "main",
                                 "--title", "chore: проба", "--body", "-"], cwd=self.repo, env=ENV, input="без маркера\n",
                                capture_output=True, text=True, encoding="utf-8")
        self.check("open_change_stdin", opened.returncode == 1 and bool(opened.stderr.strip()))
        spoken = "текст вместо пути " * 40
        passed = [subprocess.run([sys.executable, ".harness/kit/lib/" + tool, *command, "--body", spoken], cwd=self.repo, env=ENV,
                                 capture_output=True, text=True, encoding="utf-8")
                  for tool, command in (("forge.py", ["comment", "1"]), ("tracker.py", ["update", "PROJ-1"]))]
        self.check("body_text_refused", all(done.returncode != 0 and spoken not in done.stderr for done in passed))
        verdict = self.repo / "verdict.md"
        verdict.write_text('Тип: **Ревью кода**\n\n<!-- harness-text: {"template": "review/verdict"} -->\n', encoding="utf-8")
        posted = subprocess.run([sys.executable, ".harness/kit/lib/forge.py", "comment", "1", "--body", str(verdict)], cwd=self.repo,
                                env=ENV, capture_output=True, text=True, encoding="utf-8")
        verdict.unlink()
        self.check("verdict_comment_refused", posted.returncode == 1
                   and self.said(".harness/kit/messages.env", "forge_verdict_comment", posted.stderr))
        self.restore()
        self.write(folder + "comment/note.md", "${AgentReply}\n")
        self.expect("project_template_path", self.harness("verify", "--no-probes"), -1, reason=folder + "comment/note.md")
        self.restore()
        self.write(folder + "commit/message.md", "${CommitSubject}\n\n${AgentReply}\n")
        self.expect("project_template_variable", self.harness("verify", "--no-probes"), -1, reason="AgentReply")
        self.restore()

    def update(self) -> None:
        """Обновление до следующей версии ставит ее файлы, а повторный apply ничего не меняет."""
        written = self.read_json(PROJECT)["rules"]["pr-size"].get("settings", {})
        self.check("defaults_written", {"files", "lines"} <= set(written))
        project = self.read_json(PROJECT)
        project["git"]["extensions"]["github"].setdefault("settings", {})["token"] = {"secret": "KIT_WRITE_TOKEN"}
        self.write_json(PROJECT, project)
        renamed = run(self.apply(), self.repo).returncode == 0 and "secrets.KIT_WRITE_TOKEN" in self.read(".github/workflows/issue.yml") \
            and not any("secrets.GH_TOKEN" in path.read_text(encoding="utf-8") for path in (self.repo / ".github/workflows").glob("*.yml"))
        listed = run([sys.executable, "-c", "import sys; sys.path.insert(0, '.harness/kit/lib'); import manifest; "
                                            "print(manifest.secrets('git/github'))"], self.repo).stdout
        self.check("secret_name_set", renamed and "KIT_WRITE_TOKEN" in listed and "GH_TOKEN" not in listed)
        project["git"]["extensions"]["github"]["settings"]["token"] = {"secret": "GITHUB_PAT"}
        self.write_json(PROJECT, project)
        reserved = run(self.apply(), self.repo)
        self.check("secret_name_reserved", reserved.returncode != 0)
        self.restore()
        kept = (".github/workflows/project-check.yml", ".harness/project/ci/check/integration.sh")
        for path in kept:
            self.write(path, "on: workflow_call\n")
        self.write(".github/workflows/own.yml", "env:\n  HARNESS_PYTHON: .venv/bin/python\n")
        clean = run(self.apply(), self.repo).stdout
        self.write(".github/workflows/project-deploy.yml", "on: workflow_call\n")
        retired = run(self.apply(), self.repo).stdout
        self.check("retired_project_check_named", installer_msg("remediation_project_check", ", ".join(kept)) in retired)
        self.check("retired_harness_python_named", installer_msg("remediation_harness_python") in retired)
        prerelease = installer_msg("remediation_prerelease", ".github/workflows/project-deploy.yml")
        self.check("prerelease_deploy_named", prerelease in retired and prerelease not in clean)
        self.restore()

        def edited(text: str) -> str:
            data = json.loads(text)
            rule = next(rule for rule in data["rules"] if rule["id"] == "pr-size")
            rule["settings"]["files"]["default"] = written["files"] + 10
            rule["settings"]["extra"] = {"shape": "number", "default": 7}
            del rule["settings"]["lines"]
            return json_text(data)

        version = following(self.kit)
        newer = variant(self.kit, self.work, version, lambda text: text + "\nsmoke-kit-line\n")
        methodology = newer / "payload" / ".harness" / "methodology.json"
        methodology.write_text(edited(methodology.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
        project = self.read_json(PROJECT)
        project["modules"]["prose"].setdefault("settings", {})["glossaryValueExceptions"] = [
            {"path": f"docs/page-{index}.md", "key": "title", "value": "Слово", "reason": "имя продукта"} for index in range(12)]
        project["modules"]["prose"]["settings"]["localeDictionaries"] = ["dictionaries/" + "x" * 80 + ".json"]
        del project["git"]["extensions"]["github"]["settings"]["token"]
        project["modules"]["agents"]["settings"]["pushback"] = "full"
        project["apps"] = [*project.get("apps", []), {"id": "tools", "path": ".", "stack": "other", "entries": {
            role: {"enabled": True, "command": "true"} for role in ("format", "lint", "analyze", "architecture", "test")}}]
        for app in project["apps"]:
            app["entries"] = {role: dict(reversed(entry.items())) for role, entry in app["entries"].items()}
        releases = project["modules"]["release"]["extensions"]
        releases["tag-flow"] = {**releases.pop("gitflow"), "settings": {"versionFile": "VERSION"}}
        self.write_json(PROJECT, project)
        settings = self.read_json(".claude/settings.json")
        settings["hooks"]["SessionStart"][0]["hooks"].append({"type": "command", "command": OWN_HOOK + " inner"})
        self.write_json(".claude/settings.json", settings)
        self.commit("chore: манифест прежней версии: исключения глоссария, без ссылки на секрет, с tag-flow")
        done = run(self.upgrade(newer), self.repo)
        output = done.stdout + done.stderr
        self.check("update", done.returncode == 0)
        if done.returncode:
            print(output[-3000:], flush=True)
            return
        listed = [line for line in output.splitlines() if line.startswith("  - ") and ".settings." in line]
        self.check("upgrade_settings_lines", installer_msg("upgrade_settings", "modules.agents.settings.pushback, rules.pr-size.settings.lines") in output
                   and "pushback" not in self.read_json(PROJECT)["modules"]["agents"]["settings"]
                   and any("rules.pr-size.settings.files" in line for line in listed)
                   and ["page-11" not in line and "… +" in line for line in listed if "glossaryValueExceptions" in line] == [True]
                   and ["x" * 60 not in line and "…" in line for line in listed if "localeDictionaries" in line] == [True])
        commands = [hook["command"] for group in self.read_json(".claude/settings.json")["hooks"]["SessionStart"] for hook in group["hooks"]]
        self.check("own_hooks_upgrade", self.own_hooks() and OWN_HOOK + " inner" in commands and len(commands) == len(set(commands)))
        self.check("upgrade_secrets_named", installer_msg("remediation_secrets", "GH_TOKEN") in output)
        self.check("upgrade_entries_order", json.dumps(self.read_json(PROJECT)["apps"]) == json.dumps(project["apps"]))
        releases = self.read_json(PROJECT)["modules"]["release"]["extensions"]
        self.check("upgrade_renamed", list(releases) == ["gitflow"] and releases["gitflow"]["settings"]["versionFile"] == "VERSION"
                   and installer_msg("upgrade_renamed", "modules.release.extensions.tag-flow", "modules.release.extensions.gitflow") in output)
        self.installed = newer
        after = self.read_json(PROJECT)["rules"]["pr-size"].get("settings", {})
        self.check("update_kit_version", self.read(EDITED) == (newer / "payload" / EDITED).read_text(encoding="utf-8"))
        self.check("defaults_upgrade", after.get("files") == written["files"] and after.get("extra") == 7 and "lines" not in after)
        self.commit(f"chore: установка комплекта {version}")
        again = run(self.upgrade(newer), self.repo)
        self.check("upgrade_current", again.returncode == 0 and installer_msg("upgrade_current", version) in again.stdout)
        self.released(newer)
        self.settled("update")

    def released(self, newer: Path) -> None:
        path = ".config/dotnet-tools.json"
        older = variant(newer, self.work / "older", following(self.kit), lambda text: text)
        shipped = json.loads((older / KIT_MANIFEST).read_text(encoding="utf-8"))
        shipped["files"][path] = {"module": "core", "role": "json"}
        (older / KIT_MANIFEST).write_text(json_text(shipped), encoding="utf-8", newline="\n")
        (older / "payload" / path).parent.mkdir(parents=True, exist_ok=True)
        (older / "payload" / path).write_text(json_text({"version": 1, "isRoot": True, "tools": {}}), encoding="utf-8", newline="\n")
        self.expect("released_placed", self.apply(older))
        placed = (self.repo / path).is_file() and path in self.read_json(INSTALLED_FILES)
        self.commit("chore: файл прежней версии")
        self.expect("released_apply", self.apply(newer))
        self.check("released_kept", placed and (self.repo / path).is_file() and path not in self.read_json(INSTALLED_FILES))
        self.commit("chore: файл комплекта стал файлом проекта")

    def node(self) -> None:
        """Граница слоев ESLint отказывает на импорте из домена, и в слоях от корня приложения, и в плоском src, а гейт
        адаптера - на конфиге без слоев."""
        config_path = "apps/web/eslint.config.js"
        self.plant("leak.ts", "apps/web/src/domain/leak.ts")
        self.expect("node_boundary", ["npm", "run", "check"], -1, self.repo / "apps/web", "no-restricted-imports")
        self.restore()
        self.write(config_path, self.read(config_path).replace("...layerBoundaries(", "...((_) => [])("))
        self.expect("node_wiring", [sys.executable, ".harness/kit/scripts/check/check-node-adapter.py"], -1,
                    reason="layerBoundaries")
        self.restore()
        layered = self.read(config_path)
        rooted = layered.replace('source: "src"', 'source: "."').replace('name: "', 'name: "src/')
        flat = layered.replace('{ name: "domain", patterns: [{ regex: "(^|[/@])(application|ui)(/|$)" }] },', "").replace(
            '{ name: "application", patterns: [{ regex: "(^|[/@])ui(/|$)" }] },', '{ name: ".", patterns: [{ regex: "(^|[/@])ui(/|$)" }] },')
        for shape, config, leak, ui in (("rooted", rooted, "src/domain/leak.ts", "../ui"), ("flat", flat, "src/leak.ts", "./ui")):
            self.write(config_path, config)
            self.plant("leak.ts", "apps/web/" + leak)
            self.write("apps/web/" + leak, self.read("apps/web/" + leak).replace("../ui", ui))
            self.expect(step("node_layer_source", shape), [sys.executable, ".harness/kit/scripts/check/check-node-adapter.py"])
            self.expect(step("node_layer_boundary", shape), ["npm", "run", "check"], -1, self.repo / "apps/web",
                        "no-restricted-imports")
            self.restore()
        copy = self.work / "node-copy"
        run(["git", "worktree", "add", "-q", "--detach", str(copy)], self.repo)
        run([sys.executable, LOADER, "install"], copy)
        self.expect("node_copy_build", [sys.executable, ".harness/kit/scripts/check/check-all.py", "--base", self.base],
                    cwd=copy)
        self.check("node_copy_deps", (copy / "node_modules").is_dir())
        run(["git", "worktree", "remove", "--force", str(copy)], self.repo)

    def dotnet(self) -> None:
        """Журнал SARIF сборки гейта ловит заглушенное предупреждение компилятора, а гейт целостности диагностики - ослабление
        severity в .editorconfig."""
        apps = [app for app in self.read_json(PROJECT)["apps"] if app["stack"] == "dotnet"]
        project = self.read_json(PROJECT)
        for app in project["apps"]:
            if app["stack"] == "dotnet":
                app["path"] = "."
        self.write_json(PROJECT, project)
        rooted = run(self.harness("verify", "--no-gates"), self.repo)
        self.check("dotnet_pin_beside_solution", installer_msg("verify_global_json", ".", "global.json")
                   .split(" - ")[0] not in rooted.stdout + rooted.stderr)
        self.restore()
        (self.repo / "src/global.json").unlink()
        shown = run(self.harness("apply"), self.repo)
        self.expect("dotnet_unpinned_verify", self.harness("verify", "--no-gates"), reason="WARN  " + installer_msg(
            "verify_global_json", "src", "src/global.json").split(" - ")[0])
        sdk = run(["bash", ".harness/kit/utils/provisioning/scripts/ensure-dotnet-sdk.sh", "--repo", "src", "--no-runtimes"], self.repo)
        stack = run(["bash", ".harness/kit/utils/provisioning/scripts/ensure-stack.sh"], self.repo)
        (self.repo / "src/global.json").write_text("{", encoding="utf-8")
        broken = run(["bash", ".harness/kit/utils/provisioning/scripts/ensure-stack.sh"], self.repo)
        self.restore()
        self.check("dotnet_unpinned", "src/global.json" in shown.stdout and sdk.returncode == 3 and stack.returncode == 3
                   and broken.returncode == 1)
        self.check("dotnet_architecture_off", bool(apps) and all(app["entries"].get("architecture") == {"enabled": False}
                                                                           for app in apps))
        self.check("dotnet_format_off", all(app["entries"].get("format") == {"enabled": False} for app in apps))
        project = self.read_json(PROJECT)
        for app in project["apps"]:
            if app["stack"] == "dotnet":
                app["entries"].pop("format", None)
        self.write_json(PROJECT, project)
        self.write(".config/dotnet-tools.json", json_text({"version": 1, "isRoot": True, "tools": {"csharpier": {
            "version": "1.4.2", "commands": ["csharpier"], "rollForward": False}}}))
        packages = {"NUGET_PACKAGES": str(self.work / "nuget-tools")}
        run(["bash", ".harness/kit/utils/provisioning/scripts/ensure-stack.sh"], self.repo, packages)
        self.expect("dotnet_tools_restored", ["dotnet", "csharpier", "--version"], cwd=self.repo / "src", env=packages)
        if self.answered("dotnet_format_change", self.change()):
            found = [app for app in self.read_json(PROJECT)["apps"] if app["stack"] == "dotnet"]
            self.check("dotnet_format_found", bool(found) and all(app["entries"].get("format", {}).get("command")
                                                                    == "dotnet csharpier check ." for app in found))
        self.restore()
        project = self.read_json(PROJECT)
        for app in project["apps"]:
            if app["stack"] == "dotnet":
                app["entries"].pop("lint", None)
        self.write_json(PROJECT, project)
        self.write("src/Modules/Sample/Sample.Domain/Shared/Quiet.cs",
                   "namespace Sample.Domain.Shared;\n\npublic abstract class Quiet : DiagnosticSuppressor;\n")
        run(["git", "add", "--", "src/Modules/Sample/Sample.Domain/Shared/Quiet.cs"], self.repo)
        if self.answered("dotnet_lint_change", self.change()):
            found = [app for app in self.read_json(PROJECT)["apps"] if app["stack"] == "dotnet"]
            self.check("dotnet_lint_off", bool(found) and all(app["entries"].get("lint") == {"enabled": False} for app in found))
        self.restore()
        self.check("dotnet_no_wiring", not any(path.endswith("Directory.Build.targets")
                                               for path in run(["git", "ls-files", "--cached", "--others"], self.repo).stdout.splitlines()))
        self.plant("Unused.cs", "src/Modules/Sample/Sample.Domain/Shared/Services/Unused.cs")
        self.expect("dotnet_diagnostics", [sys.executable, ".harness/kit/scripts/check/check-build-diagnostics.py",
                                           "--app", apps[0]["id"]], -1, reason="CS0168")
        self.check("dotnet_sarif", bool(list((self.repo / "src").glob("**/obj/Release/**/diagnostics.sarif"))))
        self.write("src/Modules/Sample/Sample.Domain/Shared/Services/Unused.cs", self.read(
            "src/Modules/Sample/Sample.Domain/Shared/Services/Unused.cs").replace("#pragma warning disable CS0168\n", ""))
        self.expect("dotnet_diagnostics_ci", [sys.executable, ".harness/kit/scripts/check/check-all.py", "--gates-only", "--base",
                                              self.base], -1, reason="CS0168", env={"CI": "true"})
        self.restore()
        self.write("src/Directory.Build.props", "<Project><PropertyGroup><CustomAfterMicrosoftCommonTargets>own.targets"
                   "</CustomAfterMicrosoftCommonTargets></PropertyGroup></Project>\n")
        run(["git", "add", "--", "src/Directory.Build.props"], self.repo)
        self.expect("dotnet_own_targets", [sys.executable, ".harness/kit/scripts/check/check-build-diagnostics.py",
                                           "--app", apps[0]["id"]], -1, reason="src/Directory.Build.props")
        self.restore()
        self.write("src/.editorconfig", "[*.cs]\ndotnet_diagnostic.CA1000.severity = none\n")
        self.expect("editorconfig_weakening", [sys.executable, ".harness/kit/scripts/check/check-diagnostic-integrity.py",
                                                         "--base", self.installed_head], -1, reason="CA1000")
        self.restore()
        designer = "src/Modules/Sample/Sample.Domain/Shared/Smoke.Designer.cs"
        self.write(designer, "namespace Smoke;\n")
        run(["git", "add", "--", designer], self.repo)
        unset = self.read_json(PROJECT)
        del unset["ignored"]
        self.write_json(PROJECT, unset)
        self.expect("dotnet_ignored_found", self.apply())
        listed = run([sys.executable, ".harness/kit/scripts/check/check-pr-size.py", "--files", "--base", self.base],
                     self.repo).stdout.splitlines()
        self.check("dotnet_ignored", designer not in listed and "*.Designer.cs" in self.read_json(PROJECT)["ignored"])
        self.restore()

    def gitlab_jira(self) -> None:
        """Код и CI в GitLab, задачи в Jira: файлы GitHub не ставятся, verify проходит, повторный apply ничего не
        меняет, а самопроверки адаптеров GitLab и Jira проходят в установленном дереве."""
        self.bootstrap("git@gitlab.example.com:acme/platform/smoke.git")
        own = ("stages: [build, lint]\n\nworkflow:\n  rules:\n    - if: $CI_COMMIT_BRANCH\n\ninclude:\n  - local: ci/build.yml\n\n"
               "unit:\n  stage: lint\n  script: [make test]\n")
        self.write(".gitlab-ci.yml", own)
        self.write("ci/build.yml", "build:\n  script: [make]\n")
        self.commit("chore: конвейер проекта")
        answers = (SMOKE_ANSWERS[0], "git=gitlab",
                   "git.extensions.gitlab.settings.project=acme/platform/smoke",
                   "git.extensions.gitlab.settings.url=https://gitlab.example.com", "modules.tracker=jira",
                   "modules.tracker.extensions.jira.settings.url=https://example.atlassian.net",
                   "modules.tracker.extensions.jira.settings.projects=PROJ", *GITLAB_ANSWERS)
        if not self.configure("gitlab_configure", *answers):
            return
        include = self.read(".gitlab-ci.yml")
        moved = self.read(".gitlab/ci/project.yml") if (self.repo / ".gitlab/ci/project.yml").is_file() else ""
        self.check("gitlab_own_moved", "local: ci/build.yml" in moved and own[own.index("unit:"):] in moved)
        self.check("gitlab_files", (self.repo / GITLAB_CI).is_file()
                   and not (self.repo / ".github" / "workflows").exists()
                   and all(f"local: .gitlab/ci/{name}.yml" in include for name in GITLAB_PIPELINES))
        form = ".harness/kit/templates/issue/request.md"
        tracked = run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], self.repo).stdout.splitlines()
        self.check("jira_form", (self.repo / form).is_file() and form not in tracked
                   and not (self.repo / ".harness/issue-template.md").exists())
        self.check("jira_form_read", self.drafted("IssueText"))
        self.commit("chore: установка комплекта")
        self.expect("gitlab_verify", self.harness("verify"))
        self.titled()
        doctor = run(self.harness("doctor"), self.repo, {"CI": ""}).stdout.splitlines()
        fake = self.work / "versions"
        fake.mkdir()
        levels_of = {}
        for version in ("99.0.0", "0.0.1"):
            (fake / "claude").write_text(f"#!/bin/sh\necho '{version} (Claude Code)'\n", encoding="utf-8")
            (fake / "claude").chmod(0o755)
            lines = run(self.harness("doctor", "--ci"), self.repo, {"CI": "", "PATH": f"{fake}{os.pathsep}{ENV['PATH']}"}).stdout.splitlines()
            levels_of[version] = next((words[0] for words in map(str.split, lines) if words[1:2] == ["claude"]), "")
        self.check("doctor_newer", levels_of == {"99.0.0": "ok", "0.0.1": "warning"}
                   and not any(words[1:2] == ["claude"] for words in map(str.split, doctor)))
        levels = {words[1]: words[0] for words in map(str.split, doctor) if words[1:2] in (["JIRA_TOKEN"], ["GITLAB_TOKEN"])}
        self.check("tracker_token_optional", levels == {"JIRA_TOKEN": "warning", "GITLAB_TOKEN": "error"})
        read = run([sys.executable, ".harness/kit/lib/tracker.py", "issue", "PROJ-1"], self.repo, {"CI": ""})
        said = read.stderr.strip().splitlines()
        self.check("tracker_unreadable", read.returncode == 0 and len(said) == 1 and "PROJ-1" in said[0]
                   and self.said(".harness/kit/messages.env", "tracker_issue_unreadable", said[0]))
        self.token_source()
        self.settled("gitlab+jira")
        shutil.copytree(KIT / "tests" / "platform", self.repo / ".harness" / "tests", dirs_exist_ok=True)
        self.expect("gitlab_change", [sys.executable, ".harness/tests/gitlab-change.py"])
        self.expect("gitlab_setup", [sys.executable, ".harness/tests/gitlab-setup.py"])
        self.expect("gitlab_release_flow", [sys.executable, ".harness/tests/release-flow.py"])
        settings = self.read_json(PROJECT)["git"]["settings"]
        production, base = settings.get("releaseBranch", "master"), settings.get("baseBranch", "develop")
        rules = self.read(".gitlab/ci/release.yml")
        cases = {("push", production, ""): ["harness-release"], ("web", production, "head"): ["harness-release"],
                 ("web", production, "v1.2.3"): ["harness-release"], ("web", production, "cut"): ["harness-release-cut"],
                 ("web", production, "cut 1.2.4"): ["harness-release-cut"], ("web", base, "cut major"): ["harness-release-cut"],
                 ("web", base, "head"): [], ("web", "release/1.3.0", "rc"): ["harness-release"],
                 ("web", "hotfix/1.2.4", "rc"): ["harness-release"], ("web", "release/1.3.0", "cut"): [],
                 ("push", "release/1.3.0", ""): [], ("web", "feature/login", "rc"): [],
                 ("web", production, "rc"): []}
        chosen = {case: started_jobs(rules, {"CI_PIPELINE_SOURCE": case[0], "CI_COMMIT_BRANCH": case[1], "HARNESS_RELEASE": case[2]})
                  for case in cases}
        self.check("gitlab_release_rules", chosen == cases)
        if chosen != cases:
            print({case: jobs for case, jobs in chosen.items() if jobs != cases[case]}, flush=True)
        self.expect("gitlab_issues", [sys.executable, ".harness/tests/gitlab-issues.py"])

    def gitlab_issues(self) -> None:
        """GitLab с трекером GitLab Issues и разбором алертов: задания алертов ставятся и подключаются, verify
        проходит, а самопроверка адаптера GitLab в этом дереве проходит."""
        self.bootstrap("git@gitlab.example.com:acme/platform/smoke.git")
        answers = (SMOKE_ANSWERS[0], "git=gitlab", "git.extensions.gitlab.settings.project=acme/platform/smoke",
                   "git.extensions.gitlab.settings.url=https://gitlab.example.com", "modules.tracker=gitlab-issues",
                   *GITLAB_ANSWERS, "modules.ci.extensions.alerts=on",
                   "modules.ci.extensions.alerts.settings.grafana=https://telemetry.example.com")
        if not self.configure("gitlab_issues_configure", *answers):
            return
        self.commit("chore: установка комплекта")
        self.expect("gitlab_issues_verify", self.harness("verify"))
        self.settled("gitlab+gitlab-issues")
        shutil.copytree(KIT / "tests" / "platform", self.repo / ".harness" / "tests", dirs_exist_ok=True)
        self.expect("gitlab_alerts_adapter", [sys.executable, ".harness/tests/gitlab-alerts.py"])

    def linted(self, tool: str, title: str) -> str:
        payload = json.dumps({"tool_name": "mcp__gitlab__" + tool, "tool_input": {"title": title}}, ensure_ascii=False)
        done = run(["bash", "-c", f"printf '%s' '{payload}' | {sys.executable} .harness/kit/hooks/forge-text-lint.py"], self.repo)
        return done.stdout.strip() if done.returncode == 0 else "-"

    def titled(self) -> None:
        folder = ".harness/project/templates/"
        message = self.work / "titled-message.txt"
        format_check = ["bash", ".harness/kit/scripts/check/commit-format.sh", str(message)]
        message.write_text("feat: проверка\n", encoding="utf-8")
        self.expect("title_kit_issueless", format_check)
        run(["git", "switch", "-qc", "feat/PROJ-1-smoke"], self.repo)
        for subject, code in (("feat(pms): PROJ-1 проверка", 0), ("feat(pms): проверка", -1)):
            message.write_text(subject + "\n", encoding="utf-8")
            self.expect(step("title_kit", subject), format_check, code)
        self.write(folder + "commit/title.md", "${IssueKey} ${Type}(${Scope}): ${Summary}\n")
        self.write(folder + "issue/title.md", "[${Type}] ${Summary}\n")
        templates = [sys.executable, ".harness/kit/scripts/text_templates.py", "render"]
        rendered = run(templates + ["commit/title", "--set", "Type=feat", "--set", "Scope=pms", "--set", "Summary=проверка"],
                       self.repo)
        self.check("title_issue_key", rendered.returncode == 0 and rendered.stdout.startswith("PROJ-1 feat(pms)"))
        printed = run(templates + ["commit/title", "--set", "Type=feat", "--set", "Summary=проверка"], self.repo).stdout.strip()
        self.check("title_printed", printed == "PROJ-1 feat: проверка")
        keyed = {key: run(templates + ["commit/title", "--set", "Type=feat", "--set", f"IssueKey={key}", "--set", "Summary=ключ"],
                          self.repo) for key in ("PROJ-1", "PROJ-2")}
        self.check("title_issue_given", keyed["PROJ-1"].stdout.strip() == "PROJ-1 feat: ключ" and keyed["PROJ-2"].returncode != 0
                   and "PROJ-2" in keyed["PROJ-2"].stdout + keyed["PROJ-2"].stderr)
        for subject, code in (("PROJ-1 feat(pms): проверка", 0), ("feat: проверка", -1)):
            render = templates + ["commit/message", "--set", f"CommitSubject={subject}", "--set", "CommitBody="]
            self.expect(step("title_message", subject), render, code)
            message.write_text(subject + "\n", encoding="utf-8")
            self.expect(step("title_format", subject), format_check, code)
            said = self.linted("update_merge_request", subject)
            self.check(step("title_lint", subject), not said if code == 0 else bool(said))
        self.check(step("issue_title", "[feat] проверка"), not self.linted("create_issue", "[feat] проверка"))
        self.check("issue_title_bare", bool(self.linted("create_issue", "проверка")))
        run(["git", "switch", "-q", "-"], self.repo)
        self.write(folder + "branch/name.md", "${IssueKey}_${Slug}\n")
        tracker = [sys.executable, ".harness/kit/lib/tracker.py"]
        probe = run(tracker + ["probe-branch"], self.repo).stdout.strip()
        parsed = run(tracker + ["branch-issue", "PROJ-7_smoke-branch"], self.repo).stdout.strip()
        named = run(templates + ["branch/name", "--set", "Type=feat", "--set", "IssueKey=PROJ-7", "--set", "Slug=smoke-branch"],
                    self.repo)
        created = named.stdout.strip() if named.returncode == 0 else ""
        run(["git", "switch", "-qc", "PROJ-7_smoke-branch"], self.repo)
        branched = run(templates + ["commit/title", "--set", "Type=feat", "--set", "Summary=ветка"], self.repo)
        self.check("branch_template", probe == "PROJ-1_probe" and parsed == "PROJ-7" and created == "PROJ-7_smoke-branch"
                   and branched.returncode == 0 and branched.stdout.startswith("PROJ-7 feat"))
        run(["git", "switch", "-q", "-"], self.repo)
        self.restore()

    def token_source(self) -> None:
        """Токен площадки локально берется из .harness/settings.env, без значения там - из переменной окружения, а в CI - только из нее."""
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
        excluded = (self.repo / ".git/info/exclude").read_text(encoding="utf-8").splitlines()
        run(["git", "worktree", "remove", "--force", str(copy)], self.repo)
        self.check("settings_main_clone", seen == "from-settings" and not (copy / SETTINGS).exists()
                   and excluded.count("# harness:begin core") == 1 and excluded.count("# harness:end core") == 1)
        for name, env, said in (("local", {"GITLAB_TOKEN": "from-os", "CI": ""}, "from-settings"),
                                ("ci", {"GITLAB_TOKEN": "from-os", "CI": "true"}, "from-os")):
            done = run(read, self.repo, env)
            self.check(step("token_source", name), done.stdout.strip() == said)
        settings.write_text(kept, encoding="utf-8")
        done = run(read, self.repo, {"GITLAB_TOKEN": "from-os", "CI": ""})
        self.check("token_source_environment", done.stdout.strip() == "from-os")

    def stacked(self, stack: str, absent: tuple[str, ...]) -> None:
        """Проект одного стека: адаптер и гейты другого стека не ставятся, verify проходит, повторный apply ничего
        не меняет."""
        self.bootstrap()
        agents = "cursor" if stack == "node" else "claude-code,codex"
        if not self.configure(step("stack_configure", stack), "modules.agents=" + agents, *stack_answers(self.adapters),
                              *FORGE_ANSWERS, *TOOL_ANSWERS):
            return
        if stack == "node":
            analyze = next(app for app in self.read_json(PROJECT)["apps"] if app["id"] == "web")["entries"]["analyze"]
            self.check("node_build", analyze == {"enabled": True, "command": "npm run build:all"})
            skills = self.repo / ".claude" / "skills"
            self.check("cursor_only_links", not os.path.lexists(skills) and "/.claude/" not in self.read(".gitignore"))
            skills.parent.mkdir()
            skills.symlink_to("../.agents/skills", target_is_directory=True)
            self.expect("cursor_only_apply", self.apply())
            self.check("cursor_only_retired", not os.path.lexists(skills))
            skills.parent.rmdir()
        config = ".cursor/mcp.json" if stack == "node" else ".mcp.json"
        self.check(step("lsp_default", stack), self.read_json(PROJECT)["modules"].get("lsp", {}).get("enabled") is True
                   and [server["id"] for server in self.read_json(LSP_CONFIG)["servers"]] == [LSP_SERVERS[stack]]
                   and "lsp" in self.read_json(config)["mcpServers"])
        self.check(step("stack_ignored", stack), self.read_json(PROJECT)["ignored"] == STACK_IGNORED[stack])
        unplaced = self.read_json(INSTALLED_ABSENT)
        self.check(step("stack_absent", stack), all(not (self.repo / path).exists() and source_of(path) in unplaced
                                                         for path in absent))
        self.commit("chore: установка комплекта")
        if stack == "dotnet":
            own = {"type": "http", "url": "https://docs.example.com/mcp"}
            self.write_json(config, {"mcpServers": {**self.read_json(config)["mcpServers"], "docs": own}})
            self.owner_answers["modules.lsp"] = "off"
            self.answered("lsp_off", self.change())
            self.check("lsp_off_servers", self.read_json(config)["mcpServers"] == {"docs": own}
                       and not (self.repo / LSP_CONFIG).exists())
            del self.owner_answers["modules.lsp"]
            self.restore()
        if stack == "node":
            self.write("web/package-lock.json", "{}\n")
            self.write("web/kept.txt", "kept\n")
            run(["git", "add", "--", "web/package-lock.json", "web/kept.txt"], self.repo)
            listed = run([sys.executable, ".harness/kit/scripts/check/check-pr-size.py", "--files", "--base", "HEAD"],
                         self.repo).stdout.splitlines()
            self.check("node_ignored", "web/kept.txt" in listed and "web/package-lock.json" not in listed)
            self.restore()
        self.expect(step("stack_verify", stack), self.harness("verify"))
        self.settled(stack)
        if stack == "node":
            self.unwired()

    def unwired(self) -> None:
        config = next(app for app in self.read_json(PROJECT)["apps"] if app["id"] == "web")["path"] + "/eslint.config.js"
        lines = [line for line in self.read(config).splitlines() if "eslint-boundaries.js" not in line]
        self.write(config, "const ownBoundaries = () => [];\n" + "\n".join(lines).replace("layerBoundaries", "ownBoundaries") + "\n")
        self.commit("chore: ESLint без адаптера")
        staged = run(self.apply() + ["--stage-gates"], self.repo)
        web = next(app for app in self.read_json(PROJECT)["apps"] if app["id"] == "web")
        self.check("stage_role_ready", staged.returncode == 0 and web["entries"]["architecture"].get("enabled") is False
                   and installer_msg("apply_remediation") not in staged.stdout)
        fresh = self.walk(pairs(("modules.agents=cursor", *stack_answers(self.adapters), *FORGE_ANSWERS, *TOOL_ANSWERS)))
        web = next(app for app in self.read_json(PROJECT)["apps"] if app["id"] == "web")
        self.check("init_role_off", fresh and web["entries"]["architecture"].get("enabled") is False)

    def built(self, kit: Path, name: str) -> Path:
        """Архив сборки, как его собирает kit.py build: каталог комплекта и tar.gz рядом."""
        folder = self.work / "archives" / name / f"agent-harness-{name}"
        shutil.copytree(kit, folder)
        return archive(folder)

    def ciless(self, forge: str) -> None:
        """Без гейтов и ревью в CI и без других модулей с CI комплект не ставит ни одного файла CI."""
        remote, answers = CILESS[forge]
        self.bootstrap(remote)
        if not self.configure(step("ciless_init", forge), "modules.ci.extensions.gates=off", "modules.ci.extensions.review=off", *answers):
            return
        self.check(step("ciless_files", forge), not any((self.repo / path).exists() for path in CI_PATHS))
        self.commit("chore: установка комплекта")
        self.expect(step("ciless_verify", forge), self.harness("verify"))

    def bare(self) -> None:
        """Голая установка: ah init на пустом репозитории без ответов ставит только ядро, verify - без ошибок."""
        self.bootstrap()
        done = self.init()
        if not self.answered("bare_init", done):
            return
        self.check("bare_no_ci", "ci" not in self.read_json(PROJECT)["modules"] and not asked(done, "review", "issue"))
        self.check("bare_no_servers", not any((self.repo / path).exists() for path in (".mcp.json", ".cursor/mcp.json", LSP_CONFIG)))
        self.commit("chore: установка комплекта")
        self.expect("bare_verify", self.harness("verify"))
        pristine = kit_cache() / f"{self.read_json(LOCK)['kit']['name']}-{self.read_json(LOCK)['kit']['version']}" / "kit"
        self.check("cache_pristine", tree_hashes(pristine) == tree_hashes(self.kit))
        done = self.terminal(self.installer() + ["change", "--target", str(self.repo)], keys={ci_question("review"): [b"\x1b[A", ENTER]})
        ci = self.read_json(PROJECT)["modules"].get("ci", {}).get("extensions", {})
        self.check("change_review", done.code == 0 and set(ci) == {"review"})
        pipelines = lambda: set(self.read_json(".harness/kit/methodology.json")["pipelines"])
        idle = "release" not in pipelines()
        self.owner_answers["modules.release"] = "gitflow"
        enabled = self.change()
        questions = [meta["question"] for meta in catalog()["modules"]["release"]["extensions"]["gitflow"]["settings"].values()]
        self.check("release_processes_module", idle and enabled.code == 0 and "release" in pipelines())
        self.check("release_version_asked", all(any(title.startswith(question) for title in enabled.asked) for question in questions))
        holder = "modules.release.extensions.gitflow.settings."
        self.owner_answers.update({holder + "versionFile": "VERSION", holder + "versionField": "(.+)"})
        answered = self.change().code == 0 and self.read_json(PROJECT)["modules"]["release"]["extensions"]["gitflow"]["settings"]
        self.check("release_version_answered", answered == {"versionFile": "VERSION", "versionField": "(.+)"})
        self.expect("release_on_verify", self.harness("verify"))

    def piped(self) -> None:
        self.bootstrap()
        self.owner_answers["modules.agents"] = "claude-code,cursor"
        up, down = b"\x1b[A", b"\x1b[B"
        done = self.init(keys={ci_question("review"): [up, ENTER], agent_question("review"): [down, ENTER]})
        if self.answered("piped_init", done):
            ci = self.read_json(PROJECT)["modules"]["ci"]["extensions"]
            self.check("piped_review_agent", set(ci) == {"review"} and ci["review"]["settings"]["agent"] == "cursor")

    def developed(self) -> None:
        self.bootstrap()
        self.owner_answers.update({"modules.agents": "claude-code,cursor", "modules.tracker": "github-issues"})
        done = self.init()
        if not self.answered("developed_init", done):
            return
        self.check("developed_no_ci", not self.read_json(PROJECT)["modules"].get("ci", {}).get("extensions"))
        self.commit("chore: установка комплекта")
        self.owner_answers["extras"] = "ci/issue"
        done = self.terminal(self.installer() + ["change", "--target", str(self.repo), *self.flags()],
                             keys={agent_question("issue"): [b"\x1b[B", ENTER]})
        if self.answered("developed_change", done):
            ci = self.read_json(PROJECT)["modules"]["ci"]["extensions"]
            self.check("developed_issue_agent", set(ci) == {"issue"} and ci["issue"]["settings"]["agent"] == "cursor"
                       and not asked(done, "review"))

    def relocated(self) -> None:
        self.bootstrap()
        self.owner_answers["docs"] = json.dumps({key: "handbook/" + value.removeprefix("docs/") for key, value in catalog()["docs"].items()})
        if not self.answered("docs_init", self.init()):
            return
        self.check("docs_placed", (self.repo / "handbook" / "README.md").is_file()
                   and not (self.repo / "docs" / "README.md").exists())
        self.commit("chore: установка комплекта")
        self.expect("docs_verify", self.harness("verify"))

    def reseeded(self) -> None:
        """Установка на ветке без слоя в клоне, где слой уже стоял: записи прошлой установки, которые git clean
        оставил, заготовки не прячут."""
        self.bootstrap()
        if not self.answered("reseed_first", self.init()):
            return
        seeds = sorted(path for path, meta in self.read_json(INSTALLED_FILES).items() if meta.get("role") == "seed")
        self.commit("chore: установка комплекта")
        run(["git", "reset", "-q", "--hard", self.base], self.repo)
        run(["git", "clean", "-fdq"], self.repo)
        again = self.init()
        self.check("reseed_seeds", again.code == 0 and bool(seeds) and all((self.repo / path).is_file() for path in seeds))
        self.commit("chore: установка комплекта заново")
        self.seeds_off()

    def seeds_off(self) -> None:
        """Выключенная заготовка не ставится, ссылки комплекта на нее становятся текстом, а включение ставит ее снова."""
        features, adr = "docs/features/README.md", "docs/platform/adr/README.md"
        manifest = self.read_json(PROJECT)
        for key, seeds, reason in (("seed_unknown", {"docs/README.md": {"enabled": False}}, "seeds.docs/README.md"),
                                   ("seed_rule_on", {adr: {"enabled": False}}, "adr-reference"),
                                   ("seed_reason", {features: {"enabled": False, "reason": "smoke"}}, "seeds." + features + ".reason")):
            self.write_json(PROJECT, {**manifest, "seeds": seeds})
            self.expect(key, self.apply(), -1, reason=reason)
            self.restore()
        rules = {**manifest.get("rules", {}), "adr-reference": {"enabled": False}}
        self.write_json(PROJECT, {**manifest, "rules": rules, "seeds": {features: {"enabled": False}, adr: {"enabled": False}}})
        if not self.expect("seeds_off_apply", self.apply()):
            return
        named = ("docs/README.md", ".agents/rules/ah-doc-adr.md", ".agents/rules/ah-doc-structure.md", ".specify/memory/constitution.md",
                 ".agents/skills/ah-research-market/SKILL.md")
        texts = [self.read(path) for path in named if (self.repo / path).is_file()]
        self.check("seeds_off_unlinked", not (self.repo / features).exists() and not (self.repo / adr).exists() and len(texts) == len(named)
                   and not any(name in text for text in texts for name in (features, adr)))
        self.commit("chore: реестры фич и ADR выключены")
        verified = run(self.harness("verify"), self.repo)
        lines = verified.stdout.splitlines()
        self.check("seeds_off_verify", verified.returncode == 0 and any(line.startswith("INFO") and features in line for line in lines)
                   and not any(line.startswith("WARN") for line in lines))
        if verified.returncode:
            print(verified.stdout + verified.stderr, flush=True)
        self.write_json(PROJECT, manifest)
        self.check("seeds_on_again", run(self.apply(), self.repo).returncode == 0 and (self.repo / features).is_file()
                   and (self.repo / adr).is_file() and "features/README.md)" in self.read("docs/README.md")
                   and "adr/README.md)" in self.read(".specify/memory/constitution.md"))

    def fresh(self) -> None:
        self.repo.mkdir(parents=True)
        run(["git", "init", "-q", "-b", "develop"], self.repo)
        run(["git", "remote", "add", "origin", "https://github.com/example/smoke.git"], self.repo)
        self.write("README.md", "# smoke\n")
        stray = self.terminal(self.installer(self.kit) + ["init", "--archive", str(self.archive_of(self.kit)), "--target", str(self.repo),
                                                          *self.flags(), '--answer=apps.extra.entries={"architecture": {"enabled": false}}'])
        self.check("app_stray", stray.code != 0 and not (self.repo / PROJECT).exists())
        done = self.init()
        passed = done.code == 0
        self.check("fresh_init", passed)
        if not passed:
            print(done.output[-4000:], flush=True)
        self.expect("fresh_hint", self.apply() + ["--stage-gates"], reason="apply --stage-gates")
        self.check("fresh_unstaged", not any(entry.get("enabled") is False for entry in self.read_json(PROJECT).get("rules", {}).values()))
        self.write("docs/broken.md", "# Ссылка\n\n[Битая](gone.md).\n")
        manifest = self.read_json(PROJECT)
        manifest["apps"] = [{"id": "svc", "path": ".", "stack": "other",
                             "entries": {"architecture": {"enabled": True, "command": "echo SMOKE_TAIL_MARK; exit 1"}}}]
        self.write_json(PROJECT, manifest)
        self.commit("chore: установка комплекта")
        self.write("tsconfig.tsbuildinfo", "{}\n")
        stage = run(self.apply() + ["--stage-gates"], self.repo)
        self.check("fresh_stage_gates", stage.returncode == 0 and "SMOKE_TAIL_MARK" in stage.stdout + stage.stderr)
        rules = self.read_json(PROJECT).get("rules", {})
        tools = ", ".join(["apps.svc.entries.architecture"] + [f"rules.{rule}" for rule, entry in rules.items() if entry.get("enabled") is False])
        tail = [installer_msg("stage_disabled", tools), installer_msg("stage_request", tools)]
        reported = all(line in stage.stdout.splitlines() for line in tail)
        self.check("stage_report_lines", "rules.docs-structure" in tools and reported)
        verified = run(self.harness("verify", "--no-gates"), self.repo).stdout.splitlines()
        self.check("stage_verify_tail", all(line in verified for line in tail))
        if stage.returncode or not reported:
            print(stage.stdout + stage.stderr, flush=True)
        self.check("stage_role_off", any(entry.get("enabled") is False
                                                    for app in self.read_json(PROJECT).get("apps", [])
                                                    for entry in app.get("entries", {}).values()))
        staged = run(["git", "diff", "--cached", "--name-only"], self.repo).stdout.split()
        self.check("stage_off", any(entry.get("enabled") is False for entry in rules.values())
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
        self.check("vale_absent", done.code == 0 and not (self.repo / ".vale.ini").exists())
        self.check("template_untouched", self.read(f"{template}/.cursor/rules/map.mdc") == rule)
        self.check("unmatched_rule_moved", (self.repo / ".agents/rules/bare.md").is_file())
        if done.code:
            print(done.output[-4000:], flush=True)
        self.commit("chore: установка комплекта")
        staged = run(self.apply() + ["--stage-gates"], self.repo)
        self.check("report_reasons", self.said(".harness/kit/scripts/check/messages.env", "docs_rules_unmatched", staged.stdout)
                   and "doc-symbols" not in staged.stdout)

    def relinked(self) -> None:
        self.bootstrap()
        rule = "---\ndescription: coding\nglobs: README.md\npaths: README.md\nalwaysApply: false\n---\n\n# Coding\n"
        self.write(".cursor/rules/backend/coding.mdc", rule)
        self.write(".cursor/rules/backend/style.mdc", "---\ndescription: style\nglobs: \"**/coding*.mdc\"\nalwaysApply: false\n---\n\n"
                                                      "# Style\n\nПравила лежат в .cursor/rules/ рядом.\n\n[Нет](../shared/gone.md)\n")
        self.write(".claude/skills/own/SKILL.md", "---\nname: own\ndescription: own skill\n---\n\n# Own\n")
        untouched = {"tools/rules.py": "RULE = '.cursor/rules/backend/coding.mdc'\n",
                     "vendor/notes.md": "См. .cursor/rules/backend/coding.mdc\n"}
        for path, text in untouched.items():
            self.write(path, text)
        self.commit("chore: правило Cursor и скилл Claude")
        self.write("notes.txt", "own\n")
        self.write("README.md", "# smoke own\n")
        self.owner_answers.update({"modules.plan": "off", "modules.agents": "claude-code,cursor", "ignored": "vendor/**"})
        done = self.init()
        if not self.answered("rule_init", done):
            return
        self.check("mentions_outside_docs_kept", all(self.read(path) == text and path not in done.output for path, text in untouched.items()))
        style = self.read(".agents/rules/backend/style.md")
        head = style.split("\n---\n", 1)[0]
        self.check("rule_unresolved", any(line.startswith(".agents/rules/backend/style.md:") and "/shared/gone.md)" in line
                                                     for line in done.output.splitlines()))
        self.check("rule_matchers_kept", "**/coding*.mdc" in head and "**/coding*.md\"" in head.replace("'", '"')
                   and "в .cursor/rules/ рядом" in style
                   and any(line.startswith(".agents/rules/backend/style.md:") and "(.cursor/rules/)" in line for line in done.output.splitlines()))
        staged = set(run(["git", "diff", "--cached", "--name-only", "--no-renames"], self.repo).stdout.split())
        unstaged = run(["git", "diff", "--name-only"], self.repo).stdout.split()
        untracked = run(["git", "ls-files", "--others", "--exclude-standard"], self.repo).stdout.split()
        self.check("index_staged", unstaged == ["README.md"] and untracked == ["notes.txt"]
                   and {".agents/rules/backend/coding.md", PROJECT, LOCK} <= staged)
        self.check("skill_moved_staged", {".agents/skills/own/SKILL.md", ".claude/skills/own/SKILL.md"} <= staged)
        (self.repo / "notes.txt").unlink()
        run(["git", "checkout", "-q", "--", "README.md"], self.repo)
        moved, link = self.repo / ".agents/rules/backend/coding.md", self.repo / ".cursor/rules/backend/coding.mdc"
        removed = run(["git", "diff", "--cached", "--name-only", "--no-renames", "--diff-filter=D", "--", ".cursor/rules"], self.repo).stdout.split()
        self.check("rule_linked", moved.is_file() and link.is_file() and link.read_bytes() == moved.read_bytes()
                   and sorted(path.name for path in link.parent.iterdir()) == ["coding.mdc", "style.mdc"]
                   and sorted(removed) == [".cursor/rules/backend/coding.mdc", ".cursor/rules/backend/style.mdc"])
        for key, path, text, reason in (
                ("rule_clash", ".cursor/rules/backend/Coding.mdc", rule,
                 ".cursor/rules/backend/Coding.mdc и .agents/rules/backend/coding.md"),
                ("rule_kit_name", ".cursor/rules/ah-spec-artifacts.mdc", rule, ".cursor/rules/ah-spec-artifacts.mdc и .agents/rules/ah-spec-artifacts.md"),
                ("rule_cursor_md", ".cursor/rules/notes.md", "# Notes\n", ".cursor/rules/notes.md")):
            self.write(path, text)
            run(["git", "add", "-f", "--", path], self.repo)
            self.expect(key, self.apply(), -1, reason=reason)
            run(["git", "rm", "-q", "-f", "--", path], self.repo)
        copied = link.read_bytes()
        link.unlink()
        link.write_bytes(copied)
        moved.unlink()
        self.expect("rule_copy_apply", self.apply())
        self.check("rule_copy_retired", not moved.exists() and not link.exists())
        (self.repo / ".claude/skills").unlink()
        self.write(".claude/skills/notes.txt", "own\n")
        self.expect("skills_link_occupied", self.apply(), -1, reason=".claude/skills")
        self.restore()

    def foreign(self) -> None:
        """Каталог правил невыбранного агента установка не трогает и в .gitignore не вносит."""
        self.bootstrap()
        rule = "---\ndescription: ide\nglobs: README.md\nalwaysApply: false\n---\n\n# IDE\n"
        self.write(".cursor/rules/ide.mdc", rule)
        self.write("src/App.sln", "\n")
        self.commit("chore: правило Cursor IDE")
        if not self.configure("foreign_init", "modules.agents=claude-code", "solutions=-", "extras=-"):
            return
        project = self.read_json(PROJECT)
        self.check("dash_nothing", not project.get("apps")
                   and not any(project["modules"].get(name, {}).get("enabled") for name in catalog()["extras"]))
        tracked = run(["git", "ls-files", "--", ".cursor/rules"], self.repo).stdout.split()
        self.check("foreign_kept", tracked == [".cursor/rules/ide.mdc"] and self.read(".cursor/rules/ide.mdc") == rule
                   and not (self.repo / ".agents/rules/ide.md").exists() and "/.cursor/rules/" not in self.read(".gitignore"))
        done = run([sys.executable, ".harness/kit/scripts/check/check-agent-files.py"], self.repo)
        self.check("foreign_gate", "Traceback" not in done.stderr and ".cursor/rules/ide.mdc" not in done.stdout + done.stderr)

    def ruled(self) -> None:
        self.bootstrap()
        up, down = b"\x1b[A", b"\x1b[B"
        done = self.init(keys={installer_msg("q_extras"): [up, b" ", down, b" ", ENTER, b" ", ENTER]})
        if not self.answered("ruled_init", done):
            return
        modules = self.read_json(PROJECT).get("modules", {})
        self.check("extras_alone", not any(modules.get(name, {}).get("enabled") for name in catalog()["extras"]))
        self.commit("chore: установка комплекта")
        self.check("modules_unpicked", not any((self.repo / path).exists() for path in MODULE_FILES)
                   and all((self.repo / path).is_file() for path in CORE_FILES))
        project = self.read_json(PROJECT)
        gate, ran = ".harness/project/checks/own.sh", self.work / "own-gate-ran"
        self.write(gate, f'touch "{ran}"\n')
        project["rules"] = {**{rule: {"enabled": False} for rule in RULES_OFF},
                            "own-off": {"enabled": False, "doc": "README.md", "gate": gate, "command": ["bash", gate]}}
        self.write_json(PROJECT, project)
        if not self.expect("rules_off", self.apply()):
            return
        prompt = self.read(".harness/kit/prompts/steps/simplification/simplify.md")
        self.check("rules_kept", all((self.repo / path).is_file() for path in CORE_FILES) and "ah-simplify-code" in prompt)
        self.commit("chore: правила выключены")
        verified = run(self.harness("verify"), self.repo)
        self.check("rules_verify", verified.returncode == 0 and any(line.startswith("INFO") for line in verified.stdout.splitlines())
                   and not any(line.startswith("WARN") for line in verified.stdout.splitlines()))
        if verified.returncode or "WARN" in verified.stdout:
            print(verified.stdout + verified.stderr, flush=True)
        checked = run([sys.executable, ".harness/kit/scripts/check/check-all.py"], self.repo)
        self.check("own_rule_off", checked.returncode == 0 and not ran.exists() and "own-off" in self.read_json(PROJECT)["rules"])
        self.owner_answers.update({f"modules.{name}": "on" for name in EXTRA_MODULES})
        self.write(GLOSSARY, "| Термин | Проверка |\n| --- | --- |\n| пользователь | `(?<![\\p{L}\\p{N}_])юзер\\p{L}*` |\n")
        if not self.answered("modules_on", self.change()):
            return
        written = self.read_json(PROJECT)["modules"]["agents"].get("settings") or {}
        self.check("change_defaults", all(key in written for key, meta in catalog()["modules"]["agents"]["settings"].items()
                                                     if meta["kind"] == "decision"))
        self.check("modules_placed", all((self.repo / path).exists() for path in (*MODULE_FILES, GLOSSARY_FILE))
                   and ".vale-work/" in self.read(".gitignore") and ".vale/**" in self.read(".gitattributes"))
        gates = run([sys.executable, ".harness/kit/scripts/check/check-all.py", "--list"], self.repo).stdout
        self.check("shellcheck_absent", "shell-scripts" not in gates and "shellcheck" not in gates
                   and not any((self.repo / path).exists() for path in (PROVISIONING + "ensure-shellcheck.sh",
                                                                        ".harness/kit/scripts/check/check-shell.sh")))

    def release_script(self) -> tuple[list[str], dict[str, str], Path, bytes, dict]:
        """install.sh выпуска сборки: архив в каталоге выпусков без sha256 рядом."""
        shipped = json.loads((self.kit / KIT_MANIFEST).read_text(encoding="utf-8"))
        releases = (self.work / "script-releases").as_uri()
        published = Path(loader().release({**shipped, "repository": releases}).removeprefix("file://"))
        published.parent.mkdir(parents=True, exist_ok=True)
        data = self.archive_of(self.kit).read_bytes()
        published.write_bytes(data)
        env = {"AGENT_HARNESS_NAME": shipped["name"], "AGENT_HARNESS_VERSION": shipped["version"],
               "AGENT_HARNESS_REPOSITORY": releases}
        return ["bash", str(KIT / "installer" / "install.sh")], env, published, data, shipped

    def scripted(self) -> None:
        """install.sh выпуска: архив с чужим sha256 отклоняет, а с верным ставит проект через ah init."""
        self.bootstrap()
        script, env, published, data, shipped = self.release_script()
        checksum = published.with_name(published.name + ".sha256")
        checksum.write_text(f"{'0' * 64}  {published.name}\n")
        self.answered("script_sha", self.terminal(script, env=env), 1, "sha256")
        checksum.write_text(f"{sha256(data)}  {published.name}\n")
        self.seed(pairs(self.answers()))
        self.write(".cursor/rules/bare.mdc", "---\ndescription: bare\nalwaysApply: false\n---\n\n# Bare\n")
        self.write(".harness/own.txt", "own\n")
        self.commit("chore: правило без матчеров и файл проекта в папке комплекта")
        traced_path, log = self.traced("bash")
        traced_env = {**env, "PATH": traced_path, "CI": "", "GITHUB_API_URL": "http://127.0.0.1:9",
                      "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
        refused = self.terminal(script, env=traced_env)
        asked = [title for title in refused.asked if title.startswith("Введите GH_TOKEN")]
        self.check("token_required", refused.code == 1 and len(asked) == 2 and "не введен" in refused.output
                   and "Установка прервана" in refused.output
                   and not any((self.repo / path).exists() for path in (PROJECT, LOCK, ".harness/kit", SETTINGS)))
        kept = kit_cache() / f"{shipped['name']}-{shipped['version']}" / published.name
        retry = next((line for line in refused.output.splitlines() if str(kept) in line and " init " in line), "")
        self.check("script_retry", kept.is_file() and sha256(kept.read_bytes()) == sha256(data) and bool(retry))
        secret = "smoke-token-value"
        done = dialog(script, self.repo, {**ENV, **traced_env, "HTTPS_PROXY": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9"},
                      keys={"Введите GH_TOKEN": (secret + "\r").encode()})
        if self.answered("script", done):
            self.check("script_state", self.linked() and (self.repo / PROJECT).is_file())
            calls = log.read_text(encoding="utf-8")
            self.check("script_no_gates", "install.sh" in calls and "ensure-stack.sh" not in calls and "check-all.py" not in calls)
            self.check("script_rule_moved", (self.repo / ".agents/rules/bare.md").is_file())
            last = [line.strip() for line in done.output.splitlines() if line.strip()][-1]
            wanted = f"{shipped['name']}-{shipped['version']}/kit/skills/harness-init/SKILL.md"
            self.check("script_next", wanted in last)
            if wanted not in last:
                print(done.output[-2000:], flush=True)
            self.expect("script_manual", self.apply(), reason=installer_msg("apply_remediation"))
            cached = kit_cache() / f"{shipped['name']}-{shipped['version']}" / published.name
            sums = cached.with_name(cached.name + ".sha256")
            self.check("script_archive", cached.is_file() and sums.is_file()
                       and sums.read_text(encoding="utf-8").split()[0] == sha256(cached.read_bytes()) == sha256(data))
            self.check("token_stored", f"GH_TOKEN={secret}" in self.read(SETTINGS).splitlines()
                       and secret not in done.output and "GH_TOKEN: " in done.output)
            shown = run(self.harness("doctor"), self.repo, {"CI": "", "HTTPS_PROXY": "http://127.0.0.1:9",
                                                            "https_proxy": "http://127.0.0.1:9"})
            shown = shown.stdout + shown.stderr
            self.check("token_doctor_hidden", "GH_TOKEN" in shown and secret not in shown)
            self.write(SETTINGS, "GH_TOKEN=\n")
            self.expect("token_doctor", self.harness("doctor"), 1, reason="GH_TOKEN", env={"CI": ""})

    def gh_login(self, token: str) -> None:
        """GitHub без GH_TOKEN, с входом gh (token) или без него, когда доступ дает среда: install.sh токен не
        спрашивает и не пишет, doctor при доступе к репозиторию проходит, а при отказе 401 называет GH_TOKEN."""
        name = "gh_login" if token else "tokenless"
        self.bootstrap()
        script, env, published, data, _ = self.release_script()
        published.with_name(published.name + ".sha256").write_text(f"{sha256(data)}  {published.name}\n")
        tools = self.work / "gh-login"
        tools.mkdir()
        (tools / "gh").write_text(f'#!/bin/sh\n[ "$1 $2" = "auth token" ] && [ -n "{token}" ] && echo {token} && exit 0\nexit 1\n')
        (tools / "gh").chmod(0o755)
        with forge_api() as (url, served):
            signed = {**env, "PATH": f"{tools}{os.pathsep}{ENV['PATH']}", "CI": "", "GITHUB_API_URL": url,
                      "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
            done = self.terminal(script, env=signed)
            if not self.answered(f"{name}_install", done):
                return
            self.check(f"{name}_unasked", not any(title.startswith("Введите GH_TOKEN") for title in done.asked))
            origin = self.work / "origin.git"
            run(["git", "init", "-q", "--bare", str(origin)], self.work)
            run(["git", "remote", "set-url", "origin", origin.as_uri()], self.repo)
            self.expect(f"{name}_doctor", self.harness("doctor"), env=signed)
            self.check(f"{name}_probe", served and set(served) == {f"bearer {token}" if token else ""})
            served.clear()
            served.append("refused")
            self.expect(f"{name}_refused", self.harness("doctor"), 1, reason="GH_TOKEN", env=signed)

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
        base = pairs(("modules.agents=cursor", "modules.plan=off", *FORGE_ANSWERS))
        if not self.walk(base):
            return
        trees = {"off": self.snapshot()}
        cases = matrix_cases(base)
        if not full:
            enabled = {key for key, value in base.items() if value != "off"}
            cases = [("all", {key: value for _, on in reversed(cases) if not on.keys() & enabled for key, value in on.items()})]
        for name, on in cases:
            off = {key: base.get(key, "off") for key in on if key.count(".") < 2 or ".extensions." in key and ".settings." not in key}
            installed = self.walk({**base, **on})
            self.check(step("matrix_install", name), installed)
            if not installed:
                continue
            trees["on"] = self.snapshot()
            self.expect(step("matrix_verify", name), self.harness("verify"))
            self.settled(name)
            for state, answers in (("off", off), ("on", on)):
                self.owner_answers = answers
                self.answered(step("matrix_change", f"{name} {state}"), self.change())
                tree, wanted = self.snapshot(), trees[state]
                self.check(step("matrix_tree", f"{name} {state}"), tree == wanted)
                if tree != wanted:
                    print(sorted(set(tree.items()) ^ set(wanted.items())), flush=True)


def smoke(kit_folder: Path, adapters: list[str], full: bool = False) -> list[str]:
    Smoke.step_end = time.monotonic()
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        ENV.update(isolated(root / "home"))
        scenario = Smoke(kit_folder, adapters, root / "main")
        if scenario.install():
            scenario.reinstalled()
            scenario.kit_copy()
            scenario.gates()
            scenario.interpreter()
            scenario.refusals()
            scenario.foreign_agent()
            scenario.templated()
            for adapter in adapters:
                getattr(scenario, adapter)()
            scenario.update()
        bare = Smoke(kit_folder, [], root / "bare")
        bare.bare()
        ciless = [Smoke(kit_folder, [], root / f"ciless-{forge}") for forge in CILESS]
        for each, forge in zip(ciless, CILESS):
            each.ciless(forge)
        report = Smoke(kit_folder, [], root / "reported")
        report.reported()
        fresh = Smoke(kit_folder, [], root / "fresh")
        fresh.fresh()
        reseed = Smoke(kit_folder, [], root / "reseed")
        reseed.reseeded()
        piped = Smoke(kit_folder, [], root / "piped")
        piped.piped()
        developed = Smoke(kit_folder, [], root / "developed")
        developed.developed()
        relocated = Smoke(kit_folder, [], root / "relocated")
        relocated.relocated()
        ruled = Smoke(kit_folder, [], root / "ruled")
        ruled.ruled()
        foreign = Smoke(kit_folder, [], root / "foreign")
        foreign.foreign()
        relinked = Smoke(kit_folder, [], root / "relinked")
        relinked.relinked()
        script = Smoke(kit_folder, [], root / "script")
        script.scripted()
        signed = Smoke(kit_folder, [], root / "gh-login")
        signed.gh_login("smoke-gh-login")
        tokenless = Smoke(kit_folder, [], root / "tokenless")
        tokenless.gh_login("")
        matrix = Smoke(kit_folder, [], root / "matrix")
        matrix.matrix(full)
        hosted = Smoke(kit_folder, [], root / "gitlab")
        hosted.gitlab_jira()
        issues = Smoke(kit_folder, [], root / "gitlab-issues")
        issues.gitlab_issues()
        sides = []
        for stack, absent in (("dotnet", NODE_FILES), ("node", DOTNET_FILES))[:2 * bool(adapters)]:
            sides.append(Smoke(kit_folder, [stack], root / stack))
            sides[-1].stacked(stack, absent)
        runs = (scenario, bare, *ciless, report, fresh, reseed, piped, developed, relocated, ruled, foreign, relinked, script, signed, tokenless, matrix, hosted, issues, *sides)
        times = sorted((taken for each in runs for taken in each.times), reverse=True)
        print(msg("kit_smoke_done", len(times), sum(each.failed for each in runs)))
        print(msg("kit_smoke_slowest"), *(f"{seconds:8.1f}  {title}" for seconds, title in times[:SLOWEST]), sep="\n", flush=True)
        return [problem for each in runs for problem in each.problems]
