#!/usr/bin/env python3
"""Уведомление о выпуске в канал forge.

Отчет выпуска называет PR, слитием которого вышел выпуск, а рассылка адресует ему запись канала forge.
Канал, которому некуда писать, пропускается с записью в журнал шага.

    python3 .harness/tests/release-notify.py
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
if not (KIT / "notify" / "notify.py").is_file() or not (KIT / "scripts" / "release.py").is_file():
    print("release-notify: SKIP - уведомления или выпуск не установлены")
    sys.exit(0)
sys.path.insert(0, str(KIT / "lib"))
from platform_messages import msg  # noqa: E402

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


def outputs(mode: str, ref: str) -> dict[str, str]:
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "output"
        out.touch()
        env = {**os.environ, "GITHUB_ACTIONS": "true", "GITHUB_OUTPUT": str(out),
               "GITHUB_STEP_SUMMARY": str(Path(folder) / "summary")}
        done = subprocess.run([sys.executable, str(KIT / "scripts" / "release.py"), "report", "--mode", mode, "--tag", "v9.9.9",
                               "--ref", ref, "--deploy", "failure", "--tagged", "skipped"], cwd=ROOT, env=env,
                              capture_output=True, text=True, encoding="utf-8", check=False)
        if done.returncode:
            print(done.stdout + done.stderr, file=sys.stderr)
        found = re.findall(r"^(\w+)<<(\S+)\n(.*?)\n\2$", out.read_text(encoding="utf-8"), re.MULTILINE | re.DOTALL)
    return {name: value for name, _, value in found}


print("release-notify.py - уведомление о выпуске:")
merged = git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "feat: вход по паролю (#12)")
report("отчет выпуска называет слитый PR", "12", outputs("release", merged).get("change"))
report("откат PR не называет", "", outputs("rollback", merged).get("change"))

env = {**os.environ, "NOTIFY_KIND": "release", "NOTIFY_TITLE": "v9.9.9", "NOTIFY_BODY": "выпуск"}
env.pop("NOTIFY_FORGE_CHANGE", None)
done = subprocess.run([sys.executable, str(KIT / "notify" / "notify.py"), "send"], cwd=ROOT, env=env,
                      capture_output=True, text=True, encoding="utf-8", check=False)
report("канал forge без запроса пропущен с записью в журнал", (0, True),
       (done.returncode, msg("notify_skipped", "release", "forge") in done.stdout))

print()
if failed:
    print(f"release-notify: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"release-notify: {checked} проверок пройдено")
