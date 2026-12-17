#!/usr/bin/env python3
"""Выпуск глазами конвейера: gitflow, план отката и отчет.

Срез ведет ветку release/X.Y.Z от базовой, хотфикс - hotfix/X.Y.Z от выпускной; версию берет файл версии проекта.
Предвыпуск с ветки релиза ставит следующий vX.Y.Z-rc.N и пропускает уже помеченную голову.

Откат идет только на тег с установленным harness: выкат старого дерева ставит комплект из него.
Отчет выпуска называет PR, слитием которого вышел выпуск.

    python3 .harness/tests/release-flow.py
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KIT = ROOT / ".harness" / "kit"
if not (KIT / "scripts" / "release.py").is_file():
    print("release-flow: SKIP - выпуск не установлен")
    sys.exit(0)
sys.path.insert(0, str(KIT / "scripts"))
import script_paths  # noqa: E402,F401
from ci_common import forge, msg, release_branches  # noqa: E402
from manifest import set_root  # noqa: E402
import release as releases  # noqa: E402

GITLAB = forge.name == "gitlab"

failed = 0
checked = 0


def report(name: str, want, got) -> None:
    global failed, checked
    checked += 1
    if want == got:
        return
    failed += 1
    print(f"  FAIL  {name}\n        ждали: {want}\n        было:  {got}", file=sys.stderr)


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()


LOCAL = {name: value for name, value in os.environ.items()
         if name not in ("CI", "GITHUB_ACTIONS", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "GITLAB_CI", "HARNESS_DOTENV")}


def run(*args: str, env: dict | None = None, stdin: str | None = None) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True,
                          env=env, input=stdin).stdout.strip()


def committed(files: dict[str, str], message: str = "chore: версия") -> str:
    with tempfile.TemporaryDirectory() as folder:
        env = {**LOCAL, "GIT_INDEX_FILE": str(Path(folder) / "index")}
        run("read-tree", "HEAD", env=env)
        for path, text in files.items():
            blob = run("hash-object", "-w", "--stdin", stdin=text)
            run("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=env)
        tree = run("write-tree", env=env)
    return git("commit-tree", tree, "-p", "HEAD", "-m", message)


def line(done: subprocess.CompletedProcess, name: str) -> str:
    return next((item.partition("=")[2] for item in done.stdout.splitlines() if item.startswith(name + "=")), "")


def release(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(KIT / "scripts" / "release.py"), *args], cwd=ROOT, capture_output=True,
                          text=True, encoding="utf-8", env=LOCAL, check=False)


def outputs(mode: str, ref: str, tag: str = "v9.9.9") -> dict[str, str]:
    return ci_outputs("report", "--mode", mode, "--tag", tag, "--ref", ref, "--deploy", "failure", "--tagged", "skipped")


def ci_outputs(*args: str) -> dict[str, str]:
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "output"
        out.touch()
        env = {**LOCAL, "GITLAB_CI": "true", "HARNESS_DOTENV": str(out)} if GITLAB else {
            **LOCAL, "GITHUB_ACTIONS": "true", "GITHUB_OUTPUT": str(out), "GITHUB_STEP_SUMMARY": str(Path(folder) / "summary")}
        done = subprocess.run([sys.executable, str(KIT / "scripts" / "release.py"), *args], cwd=ROOT, env=env,
                              capture_output=True, text=True, encoding="utf-8", check=False)
        if done.returncode:
            print(done.stdout + done.stderr, file=sys.stderr)
        text = out.read_text(encoding="utf-8")
    if GITLAB:
        return dict(line.partition("=")[::2] for line in text.splitlines())
    return {name: value for name, _, value in re.findall(r"^(\w+)<<(\S+)\n(.*?)\n\2$", text, re.MULTILINE | re.DOTALL)}


print("release-flow.py - откат и отчет выпуска:")
empty = subprocess.run(["git", "hash-object", "-t", "tree", "-w", "--stdin"], cwd=ROOT, input="", capture_output=True,
                       text=True, check=True).stdout.strip()
git("tag", "v0.0.1", git("commit-tree", empty, "-m", "chore: до установки"))
git("tag", "v0.0.2", "HEAD")
git("tag", "v0.0.3", git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "chore: выпуск"))
try:
    before = release("next", "--version", "0.0.1")
    report("откат на тег до установки harness отклонен планом, план назван", (1, True, True),
           (before.returncode, msg("release_rollback_unharnessed", "v0.0.1") in before.stdout + before.stderr,
            "RELEASE_MODE=rollback" in before.stdout))
    refused = outputs("rollback", "v0.0.1", "v0.0.1")
    report("отчет отклоненного отката - провал с причиной", ("rollback-failure", msg("release_rollback_unharnessed", "v0.0.1")),
           (refused.get("status"), refused.get("failed")))
    rollback = release("next", "--version", "0.0.2")
    report("откат на тег с harness спланирован с текущего выпуска", ("rollback", "v0.0.3"),
           (line(rollback, "RELEASE_MODE"), line(rollback, "RELEASE_PREVIOUS")))
finally:
    git("tag", "-d", "v0.0.1", "v0.0.2", "v0.0.3")

MANIFEST = ROOT / ".harness" / "project" / "manifest.json"
kept_manifest = MANIFEST.read_bytes()
production, base = release_branches()
remote = git("remote", "get-url", "origin")
try:
    rc = release("next", "--branch", "release/9.8.7")
    report("предвыпуск с ветки релиза - первый rc", ("prerelease", "v9.8.7-rc.1"), (line(rc, "RELEASE_MODE"), line(rc, "RELEASE_TAG")))
    report("план предвыпуска уходит в выход задания CI", ("prerelease", "v9.8.7-rc.1"),
           tuple(ci_outputs("next", "--branch", "release/9.8.7").get(name) for name in ("RELEASE_MODE", "RELEASE_TAG")))
    git("tag", "v9.8.7-rc.1", "HEAD")
    again = release("next", "--branch", "release/9.8.7")
    report("помеченная голова ветки релиза повторно не выпускается", ("released", "v9.8.7-rc.1"),
           (line(again, "RELEASE_MODE"), line(again, "RELEASE_TAG")))
    git("tag", "-f", "v9.8.7-rc.1", committed({"rc.txt": "1\n"}))
    report("следующий предвыпуск получает rc.2", "v9.8.7-rc.2", line(release("next", "--branch", "release/9.8.7"), "RELEASE_TAG"))
    for args in (("--branch", "feature/login"), ("--branch", "release/9.8.7", "--major"), ("--branch", "release/next")):
        refused = release("next", *args)
        report(f"план с {' '.join(args)} отклонен", 1, refused.returncode)
    side = committed({"side.txt": "1\n"})
    merge = git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-p", side, "-m", "Merge branch 'release/9.9.1' into 'main'")
    report("без файла версии выпуск берет номер слитой ветки релиза", "v9.9.1", line(release("next", "--ref", merge), "RELEASE_TAG"))
    task = git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-p", side, "-m", "Merge branch 'hotfix/9.9.2-login' into 'main'")
    report("ветка задачи с номером в имени версию выпуска не задает", False, line(release("next", "--ref", task), "RELEASE_TAG") == "v9.9.2")
    data = json.loads(kept_manifest)
    holder = data["modules"]["release"]["extensions"]["gitflow"]
    engines = '{\n  "engines": {"version": "9.8.7"},\n  "app": {"name": "demo", "version": "%s"}\n}\n'
    for path, text, field, expected in (
            ("app/version.json", engines % "9.8.7", "app.version", engines % "9.9.0"),
            ("Directory.Build.props", "<Project>\n  <Version>9.8.7</Version>\n</Project>\n", "<Version>(.+)</Version>",
             "<Project>\n  <Version>9.9.0</Version>\n</Project>\n")):
        holder["settings"] = {"versionFile": path, "versionField": field}
        MANIFEST.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        sha = committed({path: text})
        pinned = release("next", "--ref", sha)
        report(f"выпуск берет версию из {path}", ("release", "v9.8.7"), (line(pinned, "RELEASE_MODE"), line(pinned, "RELEASE_TAG")))
        set_root(str(ROOT))
        report(f"срез пишет версию в {path}, не трогая остальное", expected, releases.written(sha, "9.9.0")[1])
    git("tag", "v9.8.7", "HEAD")
    report("предвыпуск выпущенной версии отклонен", 1, release("next", "--branch", "release/9.8.7").returncode)
    taken = release("next", "--ref", sha)
    report("версия файла с уже занятым тегом отклонена", (1, True), (taken.returncode, msg("release_version_taken", "v9.8.7") in taken.stdout + taken.stderr))
    git("tag", "-d", "v9.8.7")
    with tempfile.TemporaryDirectory() as folder:
        run("init", "-q", "--bare", folder)
        git("tag", "v9.8.6", "HEAD")
        feature = committed({"feature.txt": "1\n", path: text}, "feat: вход")
        run("push", "-q", folder, f"{feature}:refs/heads/{base}", f"{sha}:refs/heads/{production}", "v9.8.6")
        git("remote", "set-url", "origin", folder)
        cut = release("cut", "--branch", base)
        report("срез ведет release/9.9.0 от базовой ветки и планирует файл версии", (0, True, True),
               (cut.returncode, msg("release_cut_branch", "release/9.9.0", feature) in cut.stdout,
                msg("release_version_planned", holder["settings"]["versionFile"], "chore(release): версия v9.9.0") in cut.stdout))
        hotfix = release("cut", "--branch", production)
        report("хотфикс ведет hotfix/9.8.7 от выпускной ветки", (0, True),
               (hotfix.returncode, msg("release_cut_branch", "hotfix/9.8.7", sha) in hotfix.stdout))
        report("срез с чужой ветки отклонен", 1, release("cut", "--branch", "feature/login").returncode)
        cut_branch = "release/9.9.0"
        reference = f"Merge branch 'fix' into '{cut_branch}'\n\nSee merge request {forge.repo()}!12" if GITLAB else "fix: правка (#12)"
        version = git("commit-tree", f"{feature}^{{tree}}", "-p", feature, "-m", msg("release_version_commit", "v9.9.0"))
        fixed = git("commit-tree", f"{feature}^{{tree}}", "-p", version, "-m", reference)
        foreign = git("commit-tree", f"{feature}^{{tree}}", "-p", fixed, "-m", "fix: прямой push")
        import facts_release
        verdicts = []
        for merged_sha, head in ((fixed, fixed), ("0" * 40, fixed), (fixed, foreign)):
            facts_release.forge.change = lambda number, sha=merged_sha: SimpleNamespace(state="merged", base=cut_branch, merge_sha=sha)
            verdicts.append(facts_release.cut_of(head, base, cut_branch))
        del facts_release.forge.change
        report("ветка релиза без ревью: только коммит версии и слитые в нее PR, ссылка сверена с merge-коммитом",
               [True, False, False], verdicts)
finally:
    MANIFEST.write_bytes(kept_manifest)
    git("remote", "set-url", "origin", remote)
    for tag in ("v9.8.7-rc.1", "v9.8.7", "v9.8.6"):
        subprocess.run(["git", "tag", "-d", tag], cwd=ROOT, capture_output=True, check=False)

message = f"Merge branch 'feature/login' into 'develop'\n\nSee merge request {forge.repo()}!12" if GITLAB else "feat: вход (#12)"
merged = git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", message)
report("отчет выпуска называет слитый PR", "12", outputs("release", merged).get("change"))
failed_deploy = ci_outputs("report", "--mode", "release", "--tag", "v9.9.9", "--ref", merged, "--deploy", "failed")
report("отказ выкладки по статусу задания GitLab называет этап выкладки", msg("release_stage_deploy"), failed_deploy.get("failed"))

if (KIT / "lib" / "github_adapter.py").is_file():
    import github_adapter

    spec = importlib.util.spec_from_file_location("forge_setup", KIT / "scripts" / "release" / "forge-setup.py")
    setup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(setup)
    verdicts, kept_forge = [], setup.forge
    try:
        for found in ("master", release_branches()[1]):
            adapter = github_adapter.GitHubForge({"repo": "example/smoke"})
            adapter._call = lambda method, *parts, payload=None, found=found: {"default_branch": found}
            setup.forge = adapter
            said = io.StringIO()
            with contextlib.redirect_stderr(said):
                verdicts.append((setup.dispatch_branch(), "code-review.yml" in said.getvalue() and release_branches()[1] in said.getvalue()))
    finally:
        setup.forge = kept_forge
    report("ветка по умолчанию GitHub не базовая: владельцу названы она и workflow модулей ci, базовая - тишина", [(1, True), (0, False)], verdicts)
    print()
if failed:
    print(f"release-flow: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"release-flow: {checked} проверок пройдено")
