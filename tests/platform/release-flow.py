#!/usr/bin/env python3
"""Выпуск глазами конвейера: план отката и уведомление.

Откат идет только на тег с установленным harness: выкат старого дерева ставит комплект из него.
Отчет выпуска называет PR, слитием которого вышел выпуск, а рассылка адресует ему запись канала forge.
Канал, которому некуда писать, пропускается с записью в журнал шага.

    python3 .harness/tests/release-flow.py
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KIT = ROOT / ".harness" / "kit"
if not (KIT / "scripts" / "release.py").is_file():
    print("release-flow: SKIP - выпуск не установлен")
    sys.exit(0)
sys.path.insert(0, str(KIT / "scripts"))
import script_paths  # noqa: E402,F401
from ci_common import forge, msg  # noqa: E402
from manifest import module_paths  # noqa: E402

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


def release(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(KIT / "scripts" / "release.py"), *args], cwd=ROOT, capture_output=True,
                          text=True, encoding="utf-8", env=LOCAL, check=False)


def outputs(mode: str, ref: str, tag: str = "v9.9.9") -> dict[str, str]:
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "output"
        out.touch()
        env = {**LOCAL, "GITLAB_CI": "true", "HARNESS_DOTENV": str(out)} if GITLAB else {
            **LOCAL, "GITHUB_ACTIONS": "true", "GITHUB_OUTPUT": str(out), "GITHUB_STEP_SUMMARY": str(Path(folder) / "summary")}
        done = subprocess.run([sys.executable, str(KIT / "scripts" / "release.py"), "report", "--mode", mode, "--tag", tag,
                               "--ref", ref, "--deploy", "failure", "--tagged", "skipped"], cwd=ROOT, env=env,
                              capture_output=True, text=True, encoding="utf-8", check=False)
        if done.returncode:
            print(done.stdout + done.stderr, file=sys.stderr)
        text = out.read_text(encoding="utf-8")
    if GITLAB:
        return dict(line.partition("=")[::2] for line in text.splitlines())
    return {name: value for name, _, value in re.findall(r"^(\w+)<<(\S+)\n(.*?)\n\2$", text, re.MULTILINE | re.DOTALL)}


print("release-flow.py - откат и уведомление о выпуске:")
empty = subprocess.run(["git", "hash-object", "-t", "tree", "-w", "--stdin"], cwd=ROOT, input="", capture_output=True,
                       text=True, check=True).stdout.strip()
git("tag", "v0.0.1", git("commit-tree", empty, "-m", "chore: до установки"))
git("tag", "v0.0.2", "HEAD")
try:
    before = release("next", "--version", "0.0.1")
    report("откат на тег до установки harness отклонен планом, план назван", (1, True, True),
           (before.returncode, msg("release_rollback_unharnessed", "v0.0.1") in before.stdout + before.stderr,
            "RELEASE_MODE=rollback" in before.stdout))
    refused = outputs("rollback", "v0.0.1", "v0.0.1")
    report("отчет отклоненного отката - провал с причиной", ("rollback-failure", msg("release_rollback_unharnessed", "v0.0.1")),
           (refused.get("status"), refused.get("failed")))
    report("откат на тег с harness спланирован", "RELEASE_MODE=rollback",
           next((line for line in release("next", "--version", "0.0.2").stdout.splitlines() if line.startswith("RELEASE_MODE=")), ""))
finally:
    git("tag", "-d", "v0.0.1", "v0.0.2")

message = f"Merge branch 'feature/login' into 'develop'\n\nSee merge request {forge.repo()}!12" if GITLAB else "feat: вход (#12)"
merged = git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", message)
report("отчет выпуска называет слитый PR", "12", outputs("release", merged).get("change"))
report("откат PR не называет", "", outputs("rollback", merged).get("change"))

if "notifications/forge" in module_paths():
    env = {**LOCAL, "NOTIFY_KIND": "release", "NOTIFY_TITLE": "v9.9.9", "NOTIFY_BODY": "выпуск"}
    env.pop("NOTIFY_FORGE_CHANGE", None)
    done = subprocess.run([sys.executable, str(KIT / "notify" / "notify.py"), "send"], cwd=ROOT, env=env,
                          capture_output=True, text=True, encoding="utf-8", check=False)
    report("канал forge без запроса пропущен с записью в журнал", (0, True),
           (done.returncode, msg("notify_skipped", "release", "forge") in done.stdout))

print()
if failed:
    print(f"release-flow: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"release-flow: {checked} проверок пройдено")
