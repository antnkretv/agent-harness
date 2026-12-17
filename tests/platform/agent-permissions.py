#!/usr/bin/env python3
"""Разрешения проекта у Claude Code в CI.

В CI рабочий каталог не отмечен доверенным, и Claude Code в режиме -p не читает permissions из
.claude/settings.json проекта. Сессия агента получает флагами CLI разрешения доверенной копии проекта и запреты
обеих копий; разрешения ветки задачи ее не расширяют, а сессия разбора и ответа разрешений не получает.

    python3 .harness/tests/agent-permissions.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[2])

failed = 0
checked = 0


def report(name: str, want, got) -> None:
    global failed, checked
    checked += 1
    if want == got:
        return
    failed += 1
    print(f"  FAIL  {name}\n        ждали: {want}\n        было:  {got}", file=sys.stderr)


def flags(work: Path, trusted: Path, mode: str) -> tuple[str, str]:
    repo = work / mode
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / ".claude").mkdir()
    (repo / ".claude" / "settings.json").write_text(json.dumps({"permissions": {
        "allow": ["Bash(make sneak:*)"], "deny": ["Bash(make release:*)"]}}), encoding="utf-8")
    (work / "prompt.md").write_text("Проверка.\n", encoding="utf-8")
    env = {**{name: value for name, value in os.environ.items() if name not in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")},
           "PATH": f"{work / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}", "CI": ""}
    subprocess.run([sys.executable, str(trusted / ".harness" / "kit" / "scripts" / "agent" / "agent-run.py"), "--provider",
                    "claude-code", "--mode", mode, "--detached", "--model", "probe", "--allowed-tools", "Read",
                    "--prompt-file", str(work / "prompt.md"), "--log", str(work / f"{mode}.jsonl"), "--workdir", str(repo)],
                   capture_output=True, text=True, encoding="utf-8", env=env, check=False)
    argv = json.loads((work / "argv.json").read_text(encoding="utf-8"))
    value = lambda flag: argv[argv.index(flag) + 1] if flag in argv else ""
    return value("--allowedTools"), value("--disallowedTools")


print("agent-permissions.py - разрешения проекта у Claude Code:")
with tempfile.TemporaryDirectory() as folder:
    work = Path(folder)
    (work / "bin").mkdir()
    stub = work / "bin" / "claude"
    stub.write_text("#!" + sys.executable + "\nimport json, sys\nfrom pathlib import Path\n"
                    f"Path({str(work / 'argv.json')!r}).write_text(json.dumps(sys.argv[1:]), encoding='utf-8')\n"
                    "print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': 'готово'}))\n",
                    encoding="utf-8")
    stub.chmod(0o755)
    trusted = work / "trusted"
    shutil.copytree(Path(ROOT, ".harness"), trusted / ".harness", ignore=shutil.ignore_patterns("__pycache__", "worktrees", "tests"))
    (trusted / ".claude").mkdir()
    (trusted / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash(make probe:*)"]}}),
                                                       encoding="utf-8")
    allowed, denied = flags(work, trusted, "agent")
    report("сессия агента: allow доверенной копии и deny ветки, без allow ветки", (True, False, True),
           ("Bash(make probe:*)" in allowed, "Bash(make sneak:*)" in allowed, "Bash(make release:*)" in denied))
    allowed, _ = flags(work, trusted, "reply")
    report("сессия ответа разрешений проекта не получает", False, "Bash(make probe:*)" in allowed)

print()
if failed:
    print(f"agent-permissions: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"agent-permissions: {checked} проверок пройдено")
