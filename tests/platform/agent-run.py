#!/usr/bin/env python3
"""Запуск агента без копии задачи: запасной режим разбора.

Триаж алертов (alert-triage.yml) вызывает agent-run.py в режиме agent с --read-only-fallback.
Если копию задачи выделить нельзя, запуск не падает, а идет режимом ответа: промпт несет запрет
правок, а CLI агента получает запрет пишущих инструментов.

    python3 .harness/tests/agent-run.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[2])
sys.path.insert(0, os.path.join(ROOT, ".harness", "kit", "scripts"))
import script_paths  # noqa: E402,F401
import text_templates  # noqa: E402
from ci_common import msg  # noqa: E402
from permission_policy import WRITE_TOOLS  # noqa: E402

failed = 0
checked = 0


def report(name: str, want, got) -> None:
    global failed, checked
    checked += 1
    if want == got:
        return
    failed += 1
    print(f"  FAIL  {name}\n        ждали: {want}\n        было:  {got}", file=sys.stderr)


print("agent-run.py - запасной режим разбора:")
with tempfile.TemporaryDirectory() as folder:
    work = Path(folder)
    (work / "bin").mkdir()
    (work / "prompt.md").write_text("Разбери алерт.\n", encoding="utf-8")
    repo = work / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=probe", "-c", "user.email=probe@example.com",
                    "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    stub = work / "bin" / "claude"
    stub.write_text("#!" + sys.executable + "\nimport json, sys\nfrom pathlib import Path\n"
                    f"work = Path({str(work)!r})\n"
                    "(work / 'seen.json').write_text(json.dumps({'stdin': sys.stdin.read(), 'argv': sys.argv[1:]}), encoding='utf-8')\n"
                    "print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': 'разбор'}))\n",
                    encoding="utf-8")
    stub.chmod(0o755)
    env = {**{name: value for name, value in os.environ.items() if name not in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")},
           "PATH": f"{work / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}", "CI": ""}
    done = subprocess.run([sys.executable, str(Path(ROOT, ".harness", "kit", "scripts", "agent", "agent-run.py")),
                           "--provider", "claude-code", "--mode", "agent", "--read-only-fallback", "--model", "probe",
                           "--prompt-file", str(work / "prompt.md"), "--log", str(work / "log.jsonl"), "--workdir", str(repo)],
                          capture_output=True, text=True, encoding="utf-8", env=env)
    reason = msg("workspace_identity_required")
    seen = json.loads((work / "seen.json").read_text(encoding="utf-8")) if (work / "seen.json").exists() else {}
    prompt, argv = seen.get("stdin", ""), seen.get("argv", [])
    denied = argv[argv.index("--disallowedTools") + 1].split(",") if "--disallowedTools" in argv else []
    report("копия задачи не выделена - запуск идет разбором и завершается успешно", 0, done.returncode)
    if done.returncode:
        print(done.stdout + done.stderr, file=sys.stderr)
    report("промпт разбора несет причину и запрет правок", True,
           text_templates.prompt("agent/read-only", {"ReadOnlyReason": reason}) in prompt)
    report("CLI агента получает запрет пишущих инструментов", [], [tool for tool in WRITE_TOOLS if tool not in denied])

print()
if failed:
    print(f"agent-run: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"agent-run: {checked} проверок пройдено")
