"""agents.parse-hook and agents.render-hook: hooks of Codex in the common form and back."""

import json
import os
import re
from typing import Any, cast

from core.api import ActionResult
from engine.api.types import HookCall, HookIn, HookReply, RenderHookIn

from .transcript import events

_PATCHED = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+?)\s*$", re.MULTILINE)
_TAIL = 1 << 20
"""Bytes at the end of the log that are read first."""


def parse_hook(i: HookCall) -> ActionResult[HookIn]:
    return {"status": "success", "data": cast(HookIn, _event(i["event"], i["payload"]) | {"agent": i["agent"]})}


# Пустой ответ оставляет решение самому агенту.
def render_hook(i: RenderHookIn) -> ActionResult[HookReply]:
    event, decision = i["call"]["event"], i["decision"]
    reply: dict[str, Any] | None = None
    if decision["decision"] == "context":
        reply = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": decision["context"]}}
    elif decision["decision"] == "continue":
        reply = {"decision": "block", "reason": decision["message"]}
    elif decision["decision"] == "deny" and event == "PreToolUse":
        reply = {"hookSpecificOutput": {
            "hookEventName": event, "permissionDecision": "deny", "permissionDecisionReason": decision["reason"]}}
    elif decision["decision"] == "deny":
        reply = {"decision": "block", "reason": decision["reason"]}
    return {"status": "success", "data": {"stdout": json.dumps(reply, ensure_ascii=False) if reply else "", "exitCode": 0}}


# Признака, что сообщение не от человека, Codex не дает.
def _event(event: str, given: dict[str, Any]) -> dict[str, Any]:
    """Returns the common event without its agent."""
    found = {"session": given["session_id"]}
    match event:
        case "SessionStart":
            return {**found, "event": "session.start"}
        case "Stop":
            return {**found, "event": "stop"}
        case "UserPromptSubmit":
            return {**found, "event": "prompt.submit", "prompt": given["prompt"], "human": True}
    if "agent_id" in given:
        found["subagent"] = given["agent_id"]
    name, taken, before = given["tool_name"], given["tool_input"], event == "PreToolUse"
    if name == "apply_patch":
        name, taken = "edit", {**taken, "path": _path(taken["command"], given["cwd"])}
    done = {**found, "event": "tool.before" if before else "tool.after", "tool": name, "input": taken}
    if name == "Bash" and not before:
        done["output"] = given["tool_response"]
        if (code := _exit_code(given["transcript_path"], given["tool_use_id"])) is not None:
            done["exitCode"] = code
    return done


# Файлов в патче бывает несколько, а путь у события один. Файл вне рабочей копии идет первым, чтобы его не прикрыли файлом
# внутри: общий с каталогом сессии путь у него короче всех. Файлы рабочей копии из такого патча правила не видят.
def _path(patch: str, cwd: str) -> str:
    """Returns the file a patch is judged by."""
    paths = [os.path.normpath(os.path.join(cwd, path)) for path in _PATCHED.findall(patch)]

    def shared(path: str) -> int:
        try:
            return len(os.path.commonpath([cwd, path]))
        except ValueError:   # другой диск Windows
            return 0

    return min(paths, key=shared, default="")


# В хуке кода нет, но журнал сессии команду к этому времени уже записал. Строка о ней - среди последних.
def _exit_code(log: str | None, call: str) -> int | None:
    """Returns the exit code of a command, nothing when the log of the session does not tell it."""
    try:
        with open(log or "", "rb") as file:
            size = file.seek(0, os.SEEK_END)
            for part in (_TAIL, size):   # журнал растет до сотен мегабайт, а хуку отведены доли секунды
                file.seek(max(size - part, 0))
                if (code := _told(file.read().decode("utf-8", "replace"), call)) is not None:
                    return code
    except OSError:
        pass
    return None


def _told(text: str, call: str) -> int | None:
    """Returns the exit code of a command the rows of a log tell."""
    for line in reversed(text.split("\n")):
        if call in line and "CommandExecution" in line:
            for row in events(line):
                item = row["payload"].get("item", {})
                if item.get("id") == call and isinstance(item.get("exit_code"), int):
                    return int(item["exit_code"])
    return None
