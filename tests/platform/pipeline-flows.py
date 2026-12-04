#!/usr/bin/env python3
"""Ход конвейеров change и release по сценариям: трассы решений движка против эталона.

Движок сессии решает, какой шаг назвать агенту, по фактам ветки, PR, ревью и проверок. Ошибка в решении молча
пропускает ревью, вливает непроверенную голову или навсегда оставляет сессию в ожидании, поэтому таблица ведет
сценарии от взятия задачи до уборки копии и от среза релиза до приемки выкладки и сверяет каждое решение с эталоном
`pipeline-flows.json`.

Поставщик кода и трекер подменены в процессе, origin - локальный bare-репозиторий, часы движка - ручные. Запись
решения: id шага, привязка к голове, терминальность, счет повтора, ожидание опросом, отчет и дайджест текста, в котором
пути, SHA и номера заменены ролями. Переименование id шага при рефакторинге задается картой `RENAMED` (старый id ->
новый): эталон читается через нее, а тексты и поведение остаются прежними.

    python3 .harness/tests/pipeline-flows.py            # в установленном проекте
    python3 tests/platform/pipeline-flows.py [--update] # в репозитории комплекта: ставит пробный проект из дерева

`--update` переписывает эталон текущими трассами: только когда изменение поведения задумано и описано в коммите.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

HERE = Path(__file__).resolve()
GOLDEN = HERE.with_suffix(".json")
# Старый id решения -> новый. Пусто, пока id шагов не переименованы.
RENAMED: dict[str, str] = {}
SESSION = "flow-{}"
EPOCH = datetime(2026, 1, 1, 9, 0, 0, tzinfo=timezone.utc)
IDENTITY = {"GIT_AUTHOR_NAME": "flow", "GIT_AUTHOR_EMAIL": "flow@example.invalid",
            "GIT_COMMITTER_NAME": "flow", "GIT_COMMITTER_EMAIL": "flow@example.invalid",
            "GIT_AUTHOR_DATE": "2026-01-01T09:00:00+00:00", "GIT_COMMITTER_DATE": "2026-01-01T09:00:00+00:00"}
GIT_LOCATION = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")
AGENT_ENV = ("HARNESS_AGENT_RUN", "HARNESS_TASK_BRANCH", "HARNESS_TASK_DETACHED", "CI", "GITHUB_ACTIONS", "GITLAB_CI")


def installed_root() -> Path | None:
    root = HERE.parents[2]
    if not (root / ".harness" / "kit").is_dir():
        root = root.parent
    return root if (root / ".harness" / "kit" / "scripts" / "pipeline" / "pipeline_next.py").is_file() else None


def drive(argv: list[str]) -> int:
    """Запуск из репозитория комплекта: сборка из дерева, установка в пробный проект как в smoke и прогон там."""
    kit = HERE.parents[2]
    if not (kit / "tools" / "kit_support" / "smoke.py").is_file():
        raise SystemExit(f"Installed harness is missing next to {HERE} and {kit} is not the kit repository")
    sys.path.insert(0, str(kit))
    from tools.kit_support import fixtures, smoke

    with tempfile.TemporaryDirectory(prefix="pipeline-flows-") as work:
        out = Path(work) / "build"
        built = subprocess.run([sys.executable, str(kit / "tools" / "kit.py"), "build", "--out", str(out)], cwd=kit,
                               capture_output=True, text=True, check=False)
        if built.returncode:
            print(built.stdout + built.stderr, file=sys.stderr)
            return built.returncode
        folder = next(path for path in out.iterdir() if path.is_dir())
        smoke.ENV["AGENT_HARNESS_CACHE"] = str(Path(work) / "cache")
        scenario = smoke.Smoke(folder, [], Path(work) / "install")
        scenario.bootstrap()
        scenario.seed(dict(pair.split("=", 1) for pair in (*fixtures.FORGE_ANSWERS, *fixtures.TOOL_ANSWERS,
                                                             *fixtures.SMOKE_ANSWERS)))
        done = scenario.init()
        if done.code:
            print(done.output[-3000:], file=sys.stderr)
            return done.code
        target = scenario.repo / ".harness" / "tests"
        shutil.copytree(HERE.parent, target, dirs_exist_ok=True)
        code = subprocess.run([sys.executable, str(target / HERE.name), *argv], cwd=scenario.repo, check=False).returncode
        if "--update" in argv and code == 0:
            shutil.copyfile(target / GOLDEN.name, GOLDEN)
        return code


# ----------------------------------------------------------------------------------------------- окружение


class Clock:
    """Часы движка: ожидания кругов и выкладки идут по ним, а не по настоящему времени."""

    def __init__(self):
        self.at = EPOCH

    def time(self) -> float:
        return self.at.timestamp()

    def sleep(self, seconds: float) -> None:
        self.at += timedelta(seconds=seconds)

    def iso(self) -> str:
        return self.at.isoformat(timespec="seconds")

    def later(self, minutes: float) -> None:
        self.at += timedelta(minutes=minutes)


class Names:
    """Изменчивое в тексте - в роли: пути, SHA, сессии. Две прогонки на одном коде дают один дайджест."""

    def __init__(self):
        self.pairs: list[tuple[str, str]] = []
        self.shas: dict[str, str] = {}
        self.seen: dict[str, str] = {}

    def path(self, real: Path | str, token: str) -> None:
        for form in {str(real), str(Path(real).resolve())}:
            self.pairs.append((form, token))
        self.pairs.sort(key=lambda item: -len(item[0]))

    def sha(self, sha: str, name: str) -> str:
        self.shas.setdefault(sha, name)
        return sha

    def __call__(self, text: object) -> str:
        text = str(text)
        for real, token in self.pairs:
            text = text.replace(real, token)

        def known(found: re.Match) -> str:
            value = found.group(0)
            for sha, name in self.shas.items():
                if len(value) >= 7 and sha.startswith(value):
                    return f"<{name}>"
            return "<sha>" if len(value) == 40 else value

        return re.sub(r"\b[0-9a-f]{40}\b|\b[0-9a-f]{9}\b", known, text)

    def digest(self, text: object) -> str:
        shown = self(text)
        found = hashlib.sha256(shown.encode("utf-8")).hexdigest()[:12]
        self.seen[found] = shown
        return found


def git_env() -> dict:
    return {**{key: value for key, value in os.environ.items() if key not in GIT_LOCATION + AGENT_ENV}, **IDENTITY}


def git(cwd: Path, *args: str, check: bool = True) -> str:
    done = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args], cwd=cwd,
                          capture_output=True, text=True, encoding="utf-8", env=git_env(), check=False)
    if check and done.returncode:
        raise AssertionError(f"git {' '.join(args)} in {cwd}: {done.stderr.strip()}")
    return done.stdout.strip()


# ----------------------------------------------------------------------------------------------- подмены


def fakes(forge, tracker, names: Names, origin: Path):
    """Поставщик кода и трекер в процессе: состояние PR, ревью, заметки, проверки и запуски держит тест."""

    class Forge(forge.Forge):
        name = "gitlab"

        def __init__(self):
            self.pulls: dict[int, dict] = {}
            self.reviewed: dict[int, list] = {}
            self.noted: dict[int, list] = {}
            self.statuses: dict[str, dict] = {}
            self.jobs_of: dict[str, list] = {}
            self.runs: dict[str, tuple[str, bool]] = {}
            self.requests: list[int] = []
            self.refuse_review = ""
            self.number = 40

        def ref(self, branch: str) -> str:
            return git(origin, "rev-parse", "--verify", "--quiet", "refs/heads/" + branch, check=False)

        def open(self, head: str, base: str, title: str, body: str = "", draft: bool = True) -> int:
            self.number += 1
            self.pulls[self.number] = {"title": title, "body": body, "state": "open", "draft": draft, "labels": [],
                                       "base": base, "head": head, "merge_sha": "", "head_sha": ""}
            return self.number

        def change(self, number: int):
            pull = self.pulls.get(int(number))
            if pull is None:
                return None
            head = pull["head_sha"] if pull["state"] != "open" else self.ref(pull["head"])
            return forge.Change(number=int(number), title=pull["title"], body=pull["body"], state=pull["state"],
                                draft=pull["draft"], labels=tuple(pull["labels"]), base=pull["base"], head=pull["head"],
                                head_sha=head, fetch_ref=f"refs/heads/{pull['head']}", author="agent",
                                url=f"https://forge.invalid/pr/{number}", files=None, base_sha=self.ref(pull["base"]),
                                merge_sha=pull["merge_sha"], created=EPOCH.isoformat())

        def merge(self, number: int, method: str = "squash") -> str:
            pull, change = self.pulls[number], self.change(number)
            tree = git(origin, "rev-parse", change.head_sha + "^{tree}")
            parents = ["-p", change.base_sha] + (["-p", change.head_sha] if method == "merge" else [])
            sha = git(origin, "commit-tree", tree, *parents, "-m", f"{pull['title']} (#{number})")
            git(origin, "update-ref", "refs/heads/" + pull["base"], sha)
            pull.update(state="merged", merge_sha=names.sha(sha, f"merge#{number}"), head_sha=change.head_sha)
            return sha

        def close(self, number: int) -> None:
            self.pulls[number].update(state="closed", head_sha=self.change(number).head_sha)

        def open_changes(self, branch: str) -> list[int]:
            return [number for number, pull in self.pulls.items()
                    if pull["state"] == "open" and branch in (pull["head"], pull["base"])]

        def merged_changes(self, branch: str) -> list[int]:
            return [number for number, pull in self.pulls.items() if pull["state"] == "merged" and pull["base"] == branch]

        def change_files(self, number: int) -> list[str]:
            change = self.change(number)
            return git(origin, "diff", "--name-only", change.base_sha + "..." + change.head_sha).splitlines()

        def change_body(self, number: int) -> str:
            return self.pulls[int(number)]["body"]

        def edit_change(self, number: int, body: str) -> None:
            self.pulls[number]["body"] = body

        def change_link(self, number) -> str:
            return f"https://forge.invalid/pr/{number}"

        def change_url(self, number) -> str:
            return self.change_link(number)

        def change_ref(self, number) -> str:
            return f"!{number}"

        def login(self) -> str:
            return "agent"

        def in_ci(self) -> bool:
            return False

        def run_url(self) -> str:
            return ""

        def reviews(self, number: int) -> list:
            return list(self.reviewed.get(number, []))

        def notes(self, number: int) -> list:
            return list(self.noted.get(number, []))

        def task_notes(self, number: int) -> list:
            return []

        def review_threads(self, number: int) -> list:
            return []

        def commit_results(self, sha: str) -> dict:
            return dict(self.statuses.get(sha, {}))

        def checks(self, sha: str) -> list:
            return list(self.jobs_of.get(sha, []))

        def jobs(self, sha: str) -> list:
            return self.checks(sha)

        def job_log(self, job: str) -> str:
            return ""

        def run_of(self, url: str) -> str:
            return url.rpartition("/runs/")[2] if "/runs/" in url else ""

        def run_path(self, run: str) -> str:
            return self.runs.get(run, ("", True))[0]

        def run_finished(self, run: str) -> bool:
            return self.runs.get(run, ("", True))[1]

        def request_review(self, number: int) -> None:
            if self.refuse_review:
                raise forge.ForgeError(self.refuse_review)
            self.requests.append(number)

        def mark_ready(self, number: int) -> None:
            self.pulls[number]["draft"] = False

        def add_label(self, number: int, name: str) -> None:
            self.pulls[number]["labels"].append(name)

        def close_noted(self, number: int, body: str) -> None:
            self.noted.setdefault(number, []).append(forge.Note("close", "agent", True, EPOCH.isoformat(), body))
            self.close(number)

        def delete_branch(self, branch: str) -> None:
            if not self.ref(branch):
                raise forge.ForgeError("404", 404)
            git(origin, "update-ref", "-d", "refs/heads/" + branch)

        def branch_head(self, branch: str) -> str:
            return self.ref(branch)

    class Tracker(tracker.Tracker):
        """Трекер без задач: сценарии ведут задачи без номера, ссылки в теле PR не разбираются."""
        name = ""

    return Forge(), Tracker()


# ----------------------------------------------------------------------------------------------- стенд


class Bench:
    """Временный проект с origin, сессией и подменами; каждое решение движка пишется в трассу сценария."""

    def __init__(self, source: Path, work: Path):
        self.work = work
        self.origin = work / "origin.git"
        self.root = work / "repo"
        shutil.copytree(source / ".harness", self.root / ".harness", symlinks=False,
                        ignore=shutil.ignore_patterns("__pycache__", "tests", "obj", "bin"))
        git(work, "init", "-q", "--bare", "-b", "develop", str(self.origin))
        git(self.root, "init", "-q", "-b", "develop")
        (self.root / ".git" / "info" / "exclude").write_text(".harness/\n", encoding="utf-8")
        (self.root / "README.md").write_text("# flow\n", encoding="utf-8")
        git(self.root, "add", "README.md")
        git(self.root, "commit", "-q", "-m", "chore: начало")
        git(self.root, "remote", "add", "origin", str(self.origin))
        git(self.root, "tag", "v1.0.0")
        git(self.root, "push", "-q", "origin", "develop", "develop:master", "--tags")
        self.names = Names()
        self.names.path(work, "<work>")
        self.names.path(self.root, "<repo>")
        self.names.sha(git(self.root, "rev-parse", "HEAD"), "start")
        sys.path.insert(0, str(self.root / ".harness" / "kit" / "scripts"))
        import script_paths  # noqa: F401
        import ci_common
        import facts_release
        import forge
        import pipeline_next
        import task_workspace
        import tracker

        from manifest import methodology

        self.forge_module, self.engine, self.tasks, self.methodology = forge, pipeline_next, task_workspace, methodology
        self.ci = ci_common
        self.forge, self.tracker = fakes(forge, tracker, self.names, self.origin)
        forge.active = lambda: self.forge
        tracker.active = lambda: self.tracker
        self.clock = Clock()
        pipeline_next.time = SimpleNamespace(time=self.clock.time, sleep=self.clock.sleep)
        pipeline_next.now = self.clock.iso
        self.gates = {"code": 0}
        real = subprocess.run

        def run(argv, *args, **kwargs):
            if any(str(part).endswith("check-all.py") for part in argv):
                stdout = kwargs.get("stdout")
                if stdout is not None and hasattr(stdout, "write"):
                    stdout.write("OK  check-all (0 s)\n")
                return subprocess.CompletedProcess(argv, self.gates["code"])
            return real(argv, *args, **kwargs)

        pipeline_next.subprocess = SimpleNamespace(**{name: getattr(subprocess, name) for name in dir(subprocess)
                                                      if not name.startswith("_")})
        pipeline_next.subprocess.run = run
        facts_release.subprocess = pipeline_next.subprocess
        self.trace: list[dict] = []
        self.session = ""
        self.scenario = ""

    # ---------------------------------------------------------------- сессия

    def begin(self, name: str, prompt: str = "") -> None:
        self.session = SESSION.format(name)
        self.trace = []
        index = list(SCENARIOS).index(self.scenario) + 1
        self.clock.at = EPOCH + timedelta(days=index)
        self.forge.number = 100 * index
        # Голова базы зависит от мержей прежних сценариев: роль у нее одна, и сценарий можно гнать отдельно.
        self.names.shas[self.forge.ref("develop")] = "base"
        for number, pull in self.forge.pulls.items():
            if pull["state"] == "open":
                self.forge.close(number)
        if prompt:
            self.engine.on_prompt(self.root, self.session, prompt=prompt)
        self.engine.engage(self.root, self.session, "claude")

    def state(self) -> dict:
        return self.engine.live(self.root, self.session) or self.engine.closed(self.root, self.session)

    def record(self, label: str, step) -> None:
        self.trace.append({"do": label, "id": step.id, "head": self.names(step.head) if step.head else "",
                           "terminal": step.terminal, "counted": step.counted,
                           "poll": step.poll,
                           "report": self.names.digest(json.dumps(step.report, sort_keys=True, ensure_ascii=False))
                           if step.report is not None else None,
                           "text": self.names.digest(step.text)})

    def look(self, label: str = "look") -> object:
        """Решение движка, как его видит остановка сессии."""
        with contextlib.redirect_stderr(io.StringIO()):
            state = self.engine.enter(self.root, self.engine.live(self.root, self.session))
            step = self.engine.evaluate(self.root, state)
        self.record(label, step)
        return step

    def cli(self, *flags: str, pipeline: str = "change", label: str = "") -> int:
        """Вызов `pipeline-run.py next` агентом: ответ - решение после действия или отказ."""
        seen = []
        original = self.engine.waited

        def waited(root, state, args):
            step = original(root, state, args)
            seen.append(step)
            return step

        self.engine.waited = waited
        out, err, cwd = io.StringIO(), io.StringIO(), os.getcwd()
        os.chdir(self.root)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = self.engine.cli([pipeline, "--session", self.session, *flags])
        finally:
            os.chdir(cwd)
            self.engine.waited = original
        label = self.names(label or " ".join(flags) or "next")
        if seen:
            self.record(label, seen[-1])
        else:
            noise = self.engine.msg("cost_journal_missing", self.session)
            error = "\n".join(line for line in err.getvalue().strip().splitlines() if line != noise)
            self.trace.append({"do": label, "exit": code, "error": self.names.digest(error)})
        return code

    def entry(self, release: bool = False, **flags: str) -> str:
        from pipeline_engine import skill_of

        skill = skill_of("release" if release else "change")
        return " ".join(["/" + skill, *(f"--{key} {value}" for key, value in flags.items()), "задача"])

    # ---------------------------------------------------------------- задача

    def start(self, key: str) -> Path:
        workspace = self.tasks.Workspace(self.root)
        with contextlib.redirect_stderr(io.StringIO()):
            base = self.engine.entry_base(self.root, self.session, "", workspace.find("", key, "feat", ""))
            data = workspace.start(key=key, kind="feat", base=base)
        self.engine.attach(self.root, self.session, data)
        self.names.path(data["path"], f"<copy:{key}>")
        return Path(data["path"])

    def commit(self, path: Path, files: dict[str, str], message: str, name: str) -> str:
        for relative, text in files.items():
            (path / relative).parent.mkdir(parents=True, exist_ok=True)
            (path / relative).write_text(text, encoding="utf-8")
        git(path, "add", "--", *files)
        git(path, "commit", "-q", "-m", message)
        return self.names.sha(git(path, "rev-parse", "HEAD"), name)

    def push(self, path: Path) -> None:
        git(path, "push", "-q", "origin", "HEAD")

    def draft(self, path: Path, title: str) -> int:
        branch = git(path, "branch", "--show-current")
        body = "Описание\n\n" + self.engine.text_templates.mark("change/description", {
            "Session": self.session, "Dev": json.dumps({"in": 10, "out": 5, "seconds": 60}, sort_keys=True),
            "Digest": "0"})
        number = self.forge.open(branch, "develop", title, body)
        self.tasks.Workspace(path).bind(number)
        return number

    def verdict(self, number: int, sha: str, states: dict[str, str], local: bool = False, direct: bool = True) -> None:
        """Вердикты проходов: удаленные - ревью площадки, локальные - заметки агента с меткой локального круга."""
        import review_policy

        tokens = self.methodology("tokens")
        mark = tokens["localRound"]
        for entry in review_policy.passes():
            state = states.get(entry["id"])
            if not state:
                continue
            self.clock.later(1)
            data = {"ReviewType": tokens["passMarkers"][entry["id"]], "ReviewVerdict": tokens["verdicts"][state], "SHA": sha}
            if local:
                data.update(ReviewMode=mark, LocalReasonKey="direct" if direct else "timeout")
                body = "Вердикт\n\n" + self.engine.text_templates.mark("review/verdict", data)
                self.forge.noted.setdefault(number, []).append(self.forge_module.Note(
                    f"n{len(self.forge.noted.get(number, []))}", "agent", True, self.clock.iso(), body))
            else:
                body = "Вердикт\n\n" + self.engine.text_templates.mark("review/verdict", data)
                self.forge.reviewed.setdefault(number, []).append(self.forge_module.Review(
                    self.clock.iso(), "approved" if state == "approve" else "changes", sha, "review-bot", body))

    def status(self, sha: str, name: str, state: str, kind: str = "status") -> None:
        self.forge.statuses.setdefault(sha, {})[name] = self.forge_module.Check(name, state, "", "review-bot", kind)

    def job(self, sha: str, name: str, state: str, url: str = "") -> None:
        found = [item for item in self.forge.jobs_of.get(sha, []) if item.name != name]
        self.forge.jobs_of[sha] = [*found, self.forge_module.Check(name, state, url, "", "job")]

    def approve_statuses(self, sha: str) -> None:
        import review_policy
        import review_verdict

        for entry in review_policy.passes():
            self.status(sha, review_verdict.context(entry["id"]), "success")

    def watch(self, number: int) -> None:
        beat = self.engine.watch_file(self.root, number)
        self.engine.write_json(beat, {"pid": os.getpid(), "beat": self.clock.iso()})

    def cleanup(self, number: int) -> None:
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.tasks.Workspace(self.root).cleanup(number)
        self.trace.append({"do": "cleanup", "id": "-"})


# ----------------------------------------------------------------------------------------------- сценарии change


def develop(bench: Bench, key: str, **flags: str) -> tuple[Path, int, str]:
    """От взятия задачи до чернового PR: шаги разработки, аудиты, упрощение, пуш и описание."""
    bench.begin(key, bench.entry(**flags))
    bench.look("before claim")
    path = bench.start(key)
    bench.look("claimed")
    bench.cli("--clarified")
    bench.commit(path, {f"src/{key}.py": "print('flow')\n"}, f"feat: {key}", f"{key}-1")
    head = git(path, "rev-parse", "HEAD")
    audits(bench)
    bench.push(path)
    bench.look("pushed")
    number = bench.draft(path, f"feat: {key}")
    return path, number, head


def audits(bench: Bench) -> None:
    """Подтверждения агента на текущей голове: аудиты и упрощение."""
    for step in ("test-audit", "finding-audit", "pre-draft-audit", "simplify"):
        bench.cli("--done", step)


def to_gates(bench: Bench, head: str) -> None:
    """Check в CI: ожидание, затем шаг команды гейтов и ее запуск."""
    bench.job(head, bench.ci.check_context(), "pending")
    bench.look("check pending")
    bench.job(head, bench.ci.check_context(), "success")
    bench.look("check green")
    bench.cli("--run", "gates")


def remote_approve(bench: Bench, number: int, head: str) -> None:
    bench.verdict(number, head, dict.fromkeys(("code", "requirements", "architecture"), "approve"))
    bench.approve_statuses(head)
    bench.status(head, bench.ci.READY_STATUS, "success")


def scenario_remote(bench: Bench) -> None:
    path, number, head = develop(bench, "remote", review="ci")
    bench.look("drafted")
    bench.cli("--run", "review")
    bench.look("round requested")
    remote_approve(bench, number, head)
    to_gates(bench, head)
    bench.look("gates passed")
    bench.forge.mark_ready(number)
    bench.look("ready, human merge")
    bench.watch(number)
    bench.look("watcher alive")
    bench.cli("--run", "handoff")
    bench.forge.merge(number)
    bench.look("merged")
    bench.cleanup(number)
    bench.look("retired")


def scenario_local(bench: Bench) -> None:
    path, number, head = develop(bench, "local", review="local")
    bench.cli("--run", "review")
    bench.look("local round")
    bench.verdict(number, head, dict.fromkeys(("code", "requirements", "architecture"), "approve"), local=True)
    to_gates(bench, head)
    bench.look("local approvals")
    bench.cli("--run", "ready")
    bench.look("ready")
    bench.forge.close(number)
    bench.look("closed")


def scenario_indirect(bench: Bench) -> None:
    """Локальные вердикты не по прямому порядку: Ready не просится, шаг готовности считается пройденным."""
    path, number, head = develop(bench, "indirect", review="ci")
    bench.cli("--run", "review", "--local", "unavailable")
    bench.verdict(number, head, dict.fromkeys(("code", "requirements", "architecture"), "approve"), local=True,
                  direct=False)
    to_gates(bench, head)
    bench.look("indirect approvals")


def scenario_silent(bench: Bench) -> None:
    path, number, head = develop(bench, "silent", review="ci")
    bench.cli("--run", "review")
    bench.clock.later(30)
    bench.look("waiting")
    bench.clock.later(20)
    bench.look("retry")
    bench.cli("--run", "review")
    bench.clock.later(50)
    bench.look("fallback to local")
    bench.forge.refuse_review = "503"
    bench.cli("--run", "review")
    bench.look("forge refused")
    bench.forge.refuse_review = ""


def scenario_unreviewed(bench: Bench) -> None:
    path, number, head = develop(bench, "unreviewed", rounds="0")
    bench.look("drafted")
    to_gates(bench, head)
    bench.look("ready unreviewed")
    bench.cli("--run", "ready")


def scenario_round_limit(bench: Bench) -> None:
    path, number, head = develop(bench, "limit", review="local", rounds="1")
    bench.cli("--run", "review")
    bench.verdict(number, head, {"code": "changes"}, local=True)
    bench.look("limit reached")


def scenario_changes(bench: Bench) -> None:
    path, number, head = develop(bench, "changes", review="local")
    bench.cli("--run", "review")
    bench.verdict(number, head, {"code": "changes", "requirements": "approve", "architecture": "approve"}, local=True)
    bench.look("changes")
    bench.commit(path, {"src/changes.py": "print('fixed')\n"}, "fix: правка по ревью", "changes-2")
    bench.look("fix committed")
    audits(bench)
    bench.push(path)
    bench.look("pushed fix")
    bench.cli("--run", "review")
    bench.look("second round")
    bench.cli("--done", "release-cut")


def scenario_carry(bench: Bench) -> None:
    path, number, head = develop(bench, "carry", review="ci")
    bench.cli("--run", "review")
    remote_approve(bench, number, head)
    bench.commit(path, {"tests/test_carry.py": "def test_ok():\n    assert True\n"}, "test: тест после апрува",
                 "carry-2")
    audits(bench)
    bench.push(path)
    bench.look("accepted fix, no statuses")
    bench.cli("--run", "review")
    bench.look("carry round")
    bench.clock.later(50)
    bench.look("carry timed out")
    bench.cli("--run", "review", "--local", "unavailable")
    bench.look("carry failed")


def scenario_stale(bench: Bench) -> None:
    path, number, head = develop(bench, "stale", review="ci")
    bench.cli("--run", "review")
    remote_approve(bench, number, head)
    bench.commit(path, {"src/stale.py": "print('changed after approval')\n"}, "fix: правка после апрува", "stale-2")
    audits(bench)
    bench.push(path)
    bench.look("stale approval")


def scenario_handoff(bench: Bench) -> None:
    path, number, head = develop(bench, "handoff", review="ci", merge="agent")
    bench.cli("--run", "review")
    remote_approve(bench, number, head)
    to_gates(bench, head)
    bench.forge.mark_ready(number)
    bench.look("handoff asked")
    bench.cli("--run", "handoff")
    bench.look("labelled")
    bench.forge.merge(number)
    bench.look("merged")


def scenario_label(bench: Bench) -> None:
    path, number, head = develop(bench, "label", review="ci")
    bench.cli("--run", "review")
    remote_approve(bench, number, head)
    to_gates(bench, head)
    bench.forge.mark_ready(number)
    bench.forge.add_label(number, next(step["handoff"]["label"] for _, step in bench.engine.engine.pairs(
        bench.engine.engine.stages("change")) if step.get("handoff")))
    bench.look("label set by human")


def scenario_gates(bench: Bench) -> None:
    path, number, head = develop(bench, "gates", review="ci")
    bench.cli("--run", "review")
    remote_approve(bench, number, head)
    bench.look("check missing")
    for _ in range(bench.engine.STALL + 1):
        stop(bench, "stop on missing check")
    bench.job(head, bench.ci.check_context(), "failure", "https://forge.invalid/jobs/1")
    bench.look("check red")
    bench.job(head, bench.ci.check_context(), "success")
    bench.gates["code"] = 1
    bench.cli("--run", "gates")
    bench.gates["code"] = 0
    bench.cli("--run", "gates")


def stop(bench: Bench, label: str) -> None:
    """Остановка хода агента: тот же шаг подряд считается, на пороге застоя сессия сообщает человеку."""
    with contextlib.redirect_stderr(io.StringIO()):
        told = bench.engine.on_stop(bench.root, bench.engine.live(bench.root, bench.session))
    bench.trace.append({"do": label, "id": "stop", "text": bench.names.digest(told) if told else ""})


def scenario_guard(bench: Bench) -> None:
    """Правка файла до взятия задачи, до уточнения, вне копии и в копии."""
    bench.begin("guard", bench.entry())
    main = bench.root / "README.md"

    def guard(label: str, *paths: Path) -> None:
        text = bench.engine.before_edit(bench.root, bench.state(), list(paths))
        bench.trace.append({"do": label, "id": "edit", "text": bench.names.digest(text) if text else ""})

    guard("main before claim", main)
    path = bench.start("guard")
    guard("copy before clarify", path / "README.md")
    bench.cli("--question", "Какой формат?")
    guard("copy with open question", path / "README.md")
    bench.engine.on_prompt(bench.root, bench.session, prompt="Формат JSON.")
    bench.look("question answered")
    bench.cli("--clarified")
    guard("copy after clarify", path / "README.md")
    guard("main after clarify", main)
    guard("outside the project", bench.work / "other.txt")


def scenario_delegate(bench: Bench) -> None:
    """Сообщение после законченной задачи уходит новому исполнителю; без режима без вопросов - отказ."""
    bench.begin("delegate", bench.entry(review="local"))
    bench.engine.close(bench.root, bench.state())
    told = bench.engine.on_prompt(bench.root, bench.session, prompt="следующая задача", mode="acceptEdits")
    bench.trace.append({"do": "prompt after close", "id": "delegate", "text": bench.names.digest(told)})
    task = bench.work / "delegated.md"
    task.write_text("следующая задача\n", encoding="utf-8")
    bench.cli("--delegate", str(task), label="--delegate <file>")


# ----------------------------------------------------------------------------------------------- сценарии release


def released(bench: Bench) -> None:
    """Текущая база уже выпущена: срез после нее видит только новые коммиты сценария."""
    git(bench.root, "fetch", "-q", "--tags", "origin")
    tags = git(bench.root, "tag", "--list", "v1.0.*").split()
    tag = f"v1.0.{len(tags)}"
    git(bench.root, "tag", tag, "origin/develop")
    git(bench.root, "push", "-q", "origin", tag)


def release_pr(bench: Bench) -> tuple[int, str]:
    git(bench.root, "fetch", "-q", "origin")
    branch = f"release/{bench.session}"
    git(bench.root, "push", "-q", "origin", f"origin/develop:refs/heads/{branch}")
    head = bench.names.sha(bench.forge.ref(branch), "release-head:" + bench.session)
    return bench.forge.open(branch, "master", "release: " + bench.session), head


def feature_on_base(bench: Bench, name: str) -> str:
    released(bench)
    git(bench.root, "checkout", "-q", "--detach", "origin/develop")
    (bench.root / f"{name}.txt").write_text(name + "\n", encoding="utf-8")
    git(bench.root, "add", f"{name}.txt")
    git(bench.root, "commit", "-q", "-m", f"feat: {name}")
    sha = bench.names.sha(git(bench.root, "rev-parse", "HEAD"), name)
    git(bench.root, "push", "-q", "origin", "HEAD:refs/heads/develop")
    git(bench.root, "checkout", "-q", "develop")
    git(bench.root, "reset", "-q", "--hard", "origin/develop")
    return sha


def scenario_release_empty(bench: Bench) -> None:
    released(bench)
    bench.begin("release-empty", bench.entry(release=True))
    bench.cli(pipeline="release")
    bench.cli("--done", "release-cut", pipeline="release")
    bench.cli("--done", "release-accept", pipeline="release")


def scenario_release_missing(bench: Bench) -> None:
    feature_on_base(bench, "pending")
    bench.begin("release-missing", bench.entry(release=True))
    bench.cli("--done", "release-cut", pipeline="release")


def scenario_release(bench: Bench) -> None:
    """Срез, зеленый Check, Ready, ожидание человека, мерж, выкладка и приемка."""
    feature_on_base(bench, "human")
    bench.begin("release", bench.entry(release=True))
    bench.cli(pipeline="release")
    number, head = release_pr(bench)
    bench.cli("--done", "release-cut", pipeline="release")
    bench.job(head, bench.ci.check_context(), "pending")
    bench.look("checks running")
    bench.job(head, bench.ci.check_context(), "success")
    bench.look("checks green")
    bench.cli("--run", "ready", pipeline="release")
    bench.look("ready, human merge")
    sha = bench.forge.merge(number, "merge")
    bench.look("merged, nothing started")
    url = "https://forge.invalid/runs/7"
    bench.forge.runs["7"] = (".github/workflows/release.yml", False)
    bench.forge.jobs_of[sha] = [bench.forge_module.Check("deliver", "pending", url, "", "job")]
    bench.look("delivery running")
    bench.forge.runs["7"] = (".github/workflows/release.yml", True)
    bench.forge.jobs_of[sha] = [bench.forge_module.Check("deliver", "success", url, "", "job")]
    bench.look("delivered")
    bench.cli("--done", "release-accept", pipeline="release")
    bench.look("accepted")


def scenario_release_agent(bench: Bench) -> None:
    feature_on_base(bench, "agent")
    bench.begin("release-agent", bench.entry(release=True, merge="agent"))
    number, head = release_pr(bench)
    bench.forge.mark_ready(number)
    bench.job(head, bench.ci.check_context(), "success")
    bench.look("agent merges")
    bench.job(head, "lint", "failure")
    bench.look("other check red")


def scenario_release_fix(bench: Bench) -> None:
    """Красный Check, правка в базу, ее проверки и круг, мерж правки, закрытие среза и новый срез."""
    feature_on_base(bench, "fixable")
    bench.begin("release-fix", bench.entry(release=True, merge="agent"))
    number, head = release_pr(bench)
    bench.job(head, bench.ci.check_context(), "failure", "https://forge.invalid/jobs/9")
    bench.look("check red")
    git(bench.root, "fetch", "-q", "origin")
    git(bench.root, "checkout", "-q", "-b", "fix/release-check", "origin/develop")
    (bench.root / "fix.txt").write_text("fix\n", encoding="utf-8")
    git(bench.root, "add", "fix.txt")
    git(bench.root, "commit", "-q", "-m", "fix: Check релиза")
    fix_head = bench.names.sha(git(bench.root, "rev-parse", "HEAD"), "fix-head")
    git(bench.root, "push", "-q", "origin", "HEAD")
    fix = bench.forge.open("fix/release-check", "develop", "fix: Check релиза", draft=False)
    bench.cli("--fix", str(fix), pipeline="release", label="--fix <fix>")
    bench.job(fix_head, "lint", "failure")
    bench.look("fix checks red")
    bench.job(fix_head, "lint", "success")
    bench.look("fix needs review")
    bench.cli("--run", "review", pipeline="release")
    bench.status(fix_head, bench.ci.READY_STATUS, "pending")
    bench.look("fix review running")
    bench.clock.later(50)
    bench.look("fix review silent")
    bench.look("retry still asked")
    bench.cli("--run", "review", pipeline="release")
    bench.clock.later(50)
    bench.look("fix review stalled")
    bench.status(fix_head, bench.ci.READY_STATUS, "success")
    bench.job(fix_head, bench.ci.check_context(), "success")
    bench.look("fix approved")
    bench.forge.merge(fix)
    bench.look("fix merged")
    git(bench.root, "checkout", "-q", "develop")
    bench.cli("--run", "close", pipeline="release")
    bench.look("recut")


def scenario_release_fix_closed(bench: Bench) -> None:
    feature_on_base(bench, "abandoned")
    bench.begin("release-fix-closed", bench.entry(release=True))
    number, head = release_pr(bench)
    bench.job(head, bench.ci.check_context(), "failure")
    git(bench.root, "fetch", "-q", "origin")
    git(bench.root, "checkout", "-q", "-b", "fix/abandoned", "origin/develop")
    (bench.root / "abandoned.txt").write_text("fix\n", encoding="utf-8")
    git(bench.root, "add", "abandoned.txt")
    git(bench.root, "commit", "-q", "-m", "fix: брошенная правка")
    git(bench.root, "push", "-q", "origin", "HEAD")
    fix = bench.forge.open("fix/abandoned", "develop", "fix: брошенная правка", draft=False)
    bench.cli("--fix", str(fix), pipeline="release", label="--fix <fix>")
    git(bench.root, "checkout", "-q", "develop")
    bench.forge.close(fix)
    bench.look("fix closed")


def scenario_hotfix(bench: Bench) -> None:
    """Выкладка упала: хотфикс в рабочую ветку, выкладка на его мерже и приемка."""
    feature_on_base(bench, "hotfixed")
    bench.begin("release-hotfix", bench.entry(release=True))
    number, head = release_pr(bench)
    bench.look("release open")
    sha = bench.forge.merge(number, "merge")
    url = "https://forge.invalid/runs/8"
    bench.forge.runs["8"] = (".github/workflows/release.yml", True)
    bench.forge.jobs_of[sha] = [bench.forge_module.Check("deliver", "failure", url, "", "job")]
    bench.look("delivery failed")
    git(bench.root, "fetch", "-q", "origin")
    git(bench.root, "checkout", "-q", "-b", "hotfix/deliver", "origin/master")
    (bench.root / "hotfix.txt").write_text("hotfix\n", encoding="utf-8")
    git(bench.root, "add", "hotfix.txt")
    git(bench.root, "commit", "-q", "-m", "fix: выкладка")
    bench.names.sha(git(bench.root, "rev-parse", "HEAD"), "hotfix-head")
    git(bench.root, "push", "-q", "origin", "HEAD")
    fix = bench.forge.open("hotfix/deliver", "master", "fix: выкладка", draft=False)
    bench.cli("--fix", str(fix), pipeline="release", label="--fix <fix>")
    git(bench.root, "checkout", "-q", "develop")
    bench.look("hotfix open")
    fixed = bench.forge.merge(fix)
    bench.look("hotfix merged, nothing started")
    bench.forge.runs["9"] = (".github/workflows/release.yml", True)
    bench.forge.jobs_of[fixed] = [bench.forge_module.Check("deliver", "success", "https://forge.invalid/runs/9", "",
                                                           "job")]
    bench.cli("--done", "release-accept", pipeline="release")
    bench.look("accepted")


def scenario_delivery_missing(bench: Bench) -> None:
    feature_on_base(bench, "silent-delivery")
    bench.begin("release-silent", bench.entry(release=True))
    number, head = release_pr(bench)
    bench.look("release open")
    bench.forge.merge(number, "merge")
    bench.look("merged")
    bench.clock.later(120)
    bench.look("two hours")
    bench.clock.later(61)
    bench.look("over three hours")


def plan_projection(bench: Bench) -> dict:
    """Состав конвейеров, который читает движок: стадия, шаг, исполнитель, факты, гейты, варианты и переходы."""
    from pipeline_engine import stages

    found = {}
    for pipeline in bench.methodology("pipelines"):
        rows = []
        for stage in stages(pipeline):
            for step in stage["definition"]["steps"]:
                rows.append({"stage": stage["id"], "step": step["id"], "executor": step["executor"],
                             "needs": step.get("needs", []), "done": step.get("done", []), "gates": step.get("gates", []),
                             "workflow": step.get("workflow", ""), "command": step.get("command", []),
                             "readiness": [item.get("id") for item in step.get("readiness", [])],
                             "method": step.get("method", ""), "handoff": step.get("handoff", {}),
                             "merges": step.get("merges", {}), "transition": step.get("transitions", {}),
                             "scope": step.get("scope", ""), "interactive": bool(step.get("interactive")),
                             "guard": bool(step.get("guard")), "prompts": step.get("prompts", {})})
        found[pipeline] = rows
    return found


SCENARIOS = {
    "change/remote": scenario_remote,
    "change/local": scenario_local,
    "change/indirect-local": scenario_indirect,
    "change/remote-silent": scenario_silent,
    "change/rounds-0": scenario_unreviewed,
    "change/round-limit": scenario_round_limit,
    "change/changes-round": scenario_changes,
    "change/carry": scenario_carry,
    "change/stale-approval": scenario_stale,
    "change/handoff-agent": scenario_handoff,
    "change/label-merge": scenario_label,
    "change/gates": scenario_gates,
    "change/edit-guard": scenario_guard,
    "change/delegate": scenario_delegate,
    "release/empty": scenario_release_empty,
    "release/cut-missing": scenario_release_missing,
    "release/human": scenario_release,
    "release/agent": scenario_release_agent,
    "release/fix": scenario_release_fix,
    "release/fix-closed": scenario_release_fix_closed,
    "release/hotfix": scenario_hotfix,
    "release/delivery-missing": scenario_delivery_missing,
}


def renamed(trace: list[dict]) -> list[dict]:
    return [{**item, "id": RENAMED.get(item["id"], item["id"])} if "id" in item else item for item in trace]


def compare(name: str, want: list[dict], got: list[dict], shown: dict[str, str]) -> list[str]:
    want = renamed(want)
    if want == got:
        return []
    for index in range(max(len(want), len(got))):
        old = want[index] if index < len(want) else None
        new = got[index] if index < len(got) else None
        if old != new:
            text = shown.get((new or {}).get("text") or (new or {}).get("error") or "", "")
            return [f"{name}: решение {index + 1}\n        ждали: {json.dumps(old, ensure_ascii=False)}\n"
                    f"        было:  {json.dumps(new, ensure_ascii=False)}" + (f"\n        текст: {text}" if text else "")]
    return []


def main(argv: list[str]) -> int:
    root = installed_root()
    if root is None:
        return drive(argv)
    update = "--update" in argv
    only = [arg for arg in argv if not arg.startswith("--")]
    failed: list[str] = []
    traces: dict[str, list[dict]] = {}
    print("pipeline-flows.py - решения конвейеров change и release:")
    with tempfile.TemporaryDirectory(prefix="pipeline-flows-", ignore_cleanup_errors=True) as work:
        bench = Bench(root, Path(work).resolve())
        seen = bench.names.seen
        projection = plan_projection(bench)
        for name, scenario in SCENARIOS.items():
            if only and name not in only:
                continue
            bench.scenario = name
            try:
                scenario(bench)
            except Exception as error:  # noqa: BLE001 - сбой сценария - находка, а не трассировка прогона
                bench.trace.append({"do": "crash", "error": f"{type(error).__name__}: {bench.names(error)}"})
            traces[name] = bench.trace
    golden = json.loads(GOLDEN.read_text(encoding="utf-8")) if GOLDEN.is_file() else {"plan": {}, "scenarios": {}}
    if update:
        kept = golden.get("scenarios", {}) if only else {}
        golden = {"plan": projection, "scenarios": {**kept, **traces}}
        GOLDEN.write_text(json.dumps(golden, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"  эталон переписан: {GOLDEN.name}")
        return 0
    if golden.get("plan") != projection:
        failed.append("состав конвейеров отличается от эталона")
    for name, trace in traces.items():
        problems = compare(name, golden.get("scenarios", {}).get(name, []), trace, seen)
        failed += problems
        print(f"  {'FAIL' if problems else 'ok  '}  {name}: {len(trace)} решений")
    for problem in failed:
        print("  FAIL  " + problem, file=sys.stderr)
    print()
    if failed:
        print(f"pipeline-flows: расхождений {len(failed)}", file=sys.stderr)
        return 1
    print(f"pipeline-flows: {len(traces)} сценариев совпали с эталоном")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
