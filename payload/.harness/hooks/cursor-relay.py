#!/usr/bin/env python3
# Переводит вход и ответ хуков Cursor в формат хуков Claude Code.
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

sys.path[:0] = [str(Path(__file__).parents[1] / "lib")]
from manifest import root as project_root  # noqa: E402
ROOT = Path(project_root())
# Документация Cursor не называет поле пути у инструмента записи.
PATH_KEYS = ("file_path", "path", "target_file")


def edited(payload: dict) -> str:
    tool = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    found = next((str(source[key]) for source in (tool, payload) for key in PATH_KEYS if source.get(key)), "")
    if not found:
        return ""
    path = Path(found)
    return str(path if path.is_absolute() else Path(str(payload.get("cwd") or ROOT)) / path)


def relayed(payload: dict) -> dict:
    tool = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    command = payload.get("command") or tool.get("command") or ""
    return {"session_id": payload.get("conversation_id") or payload.get("session_id") or "",
            "tool_name": payload.get("tool_name") or "", "tool_input": {"file_path": edited(payload), "command": command}}


def main() -> int:
    event, hook = (sys.argv[1:3] + ["", ""])[:2]
    try:
        loaded = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        loaded = {}
    payload = loaded if isinstance(loaded, dict) else {}
    done = subprocess.run([sys.executable, str(ROOT / ".harness" / "hooks" / "dispatch.py"), hook, *sys.argv[3:]],
                          input=json.dumps(relayed(payload)), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", cwd=ROOT, env={**os.environ, "AGENT_PROJECT_DIR": ROOT.as_posix()})
    said = (done.stderr.strip() + "\n" + done.stdout.strip()).strip()
    if said:
        print(said, file=sys.stderr)
    blocked = done.returncode == 2
    if event == "shell":
        answer = {"permission": "deny", "user_message": said, "agent_message": said} if blocked else {"permission": "allow"}
    else:
        answer = {"additional_context": said} if blocked else {}
    print(json.dumps(answer, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
