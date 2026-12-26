"""agents.parse-hook and agents.render-hook: hooks of Claude Code in the common form and back."""

import json
import re
from typing import Any, cast

from core.api import ActionResult
from engine.api.types import HookCall, HookIn, HookReply, RenderHookIn

from .tools import exit_code, tool

# Поля об авторе сообщения у хука нет, но все, что пишет не человек, Claude Code заворачивает в свой тег.
_NOT_HUMAN = re.compile(r"\s*(?:\[[^\]]{1,80}\]\s*|Another Claude session sent a message:\s*)?"
                        r"<(?:wake|relay|system-reminder|system-note|task-notification|"
                        r"cross-session-message|agent-message|teammate-message)[\s>]")


def parse_hook(i: HookCall) -> ActionResult[HookIn]:
    return {"status": "success", "data": cast(HookIn, _event(i["event"], i["payload"]) | {"agent": i["agent"]})}


# Пустой ответ оставляет решение самому агенту: явное разрешение отменило бы его вопрос человеку.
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
    elif decision["decision"] == "deny" and event != "SubagentStart":   # запуск субагента хук не останавливает
        reply = {"decision": "block", "reason": decision["reason"]}
    return {"status": "success", "data": {"stdout": json.dumps(reply, ensure_ascii=False) if reply else "", "exitCode": 0}}


def _event(event: str, given: dict[str, Any]) -> dict[str, Any]:
    """Returns the common event without its agent."""
    found = {"session": given["session_id"]}
    if "agent_id" in given:
        found["subagent"] = given["agent_id"]
    match event:
        case "SessionStart":
            return {**found, "event": "session.start"}
        case "Stop":
            return {**found, "event": "stop"}
        case "SubagentStart":
            return {**found, "event": "subagent.start"}
        case "SubagentStop":
            return {**found, "event": "subagent.stop"}
        case "UserPromptSubmit":
            return {**found, "event": "prompt.submit", "prompt": given["prompt"], "human": not _NOT_HUMAN.match(given["prompt"])}
    name, taken = tool(given["tool_name"], given["tool_input"])
    if event == "PreToolUse":
        return {**found, "event": "tool.before", "tool": name, "input": taken}
    response: Any = given.get("tool_response")
    error = given.get("error")
    if event == "PostToolUse" and name == "Read":
        return {**found, "event": "file.read", "path": taken["file_path"]}
    if event == "PostToolUse" and name == "AskUserQuestion" and response.get("answers"):
        return {**found, "event": "prompt.submit", "prompt": "\n".join(response["answers"].values()), "human": True, "asked": True}
    done = {**found, "event": "tool.after", "tool": name, "input": taken}
    if name == "Bash":
        done["output"] = error if response is None else "\n".join(filter(None, (response["stdout"], response["stderr"])))
        if (code := exit_code(response, error)) is not None:
            done["exitCode"] = code
    return done
