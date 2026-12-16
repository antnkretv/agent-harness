#!/usr/bin/env python3
"""Установка CLI агента в CI: ensure-agent-cli.sh на заглушках npm и CLI.

Шаг CI зовет ensure-agent-cli.sh для claude-code; codex идет тем же путем. Скрипт отдает путь к CLI закрепленной версии:
уже стоящему на PATH или поставленному npm в префикс окружения.

    python3 .harness/tests/agent-cli.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[2])
SCRIPT = os.path.join(ROOT, ".harness", "kit", "utils", "provisioning", "scripts", "ensure-agent-cli.sh")
VERSION = "9.9.9"

failed = 0
checked = 0


def report(name: str, want, got) -> None:
    global failed, checked
    checked += 1
    if want == got:
        return
    failed += 1
    print(f"  FAIL  {name}\n        ждали: {want}\n        было:  {got}", file=sys.stderr)


def executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def cli() -> str:
    return f"#!/bin/sh\necho '{VERSION} (Claude Code)'\n"


def ensure(work: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "HOME": str(work / "home"), "CI": "",
           "PATH": os.pathsep.join((str(work / "bin"), str(work / "python"), "/usr/bin", "/bin"))}
    return subprocess.run(["bash", SCRIPT, "claude-code", "--version", VERSION], capture_output=True, text=True,
                          encoding="utf-8", env=env, check=False)


def outcome(done: subprocess.CompletedProcess) -> tuple[int, str]:
    if done.returncode:
        print(done.stderr, file=sys.stderr)
    return done.returncode, (done.stdout.strip().splitlines() or [""])[-1]


print("agent-cli.py - установка CLI агента:")
with tempfile.TemporaryDirectory() as folder:
    work = Path(folder)
    (work / "python").mkdir()
    (work / "python" / "python3").symlink_to(sys.executable)
    prefix = work / "npm-global"
    executable(work / "bin" / "npm",
               "#!/bin/sh\n"
               f"[ \"$1\" = prefix ] && {{ echo '{prefix}'; exit 0; }}\n"
               "while [ $# -gt 0 ]; do [ \"$1\" = --prefix ] && into=$2; shift; done\n"
               f"mkdir -p \"${{into:?}}/bin\" && printf '%s' \"{cli()}\" > \"$into/bin/claude\" && chmod +x \"$into/bin/claude\"\n")
    executable(work / "bin" / "claude", cli())
    report("стоящий CLI закрепленной версии принят", (0, str(work / "bin" / "claude")), outcome(ensure(work)))
    (work / "bin" / "claude").unlink()
    report("без CLI ставит npm в префикс окружения", (0, str(prefix / "bin" / "claude")), outcome(ensure(work)))

print()
if failed:
    print(f"agent-cli: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"agent-cli: {checked} проверок пройдено")
