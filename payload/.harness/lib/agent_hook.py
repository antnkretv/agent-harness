from __future__ import annotations

import fnmatch
import importlib.util
import json
import os
from pathlib import Path
import re

from manifest import root as project_root  # noqa: E402

SIBLING = Path(__file__).parents[1] / "hooks" / "dispatch.py"
DISPATCH_FILE = SIBLING if SIBLING.is_file() else Path(project_root()) / ".harness" / "hooks" / "dispatch.py"
DISPATCH_SPEC = importlib.util.spec_from_file_location("harness_dispatch", DISPATCH_FILE)
DISPATCH = importlib.util.module_from_spec(DISPATCH_SPEC)
DISPATCH_SPEC.loader.exec_module(DISPATCH)
RELEASE_SKILL, PIPELINE_RUN, EDITS = DISPATCH.RELEASE_SKILL, DISPATCH.PIPELINE_RUN, DISPATCH.EDITS
harness_root, sessions_dir, session_file = DISPATCH.harness_root, DISPATCH.sessions_dir, DISPATCH.session_file
skill_call, tool = DISPATCH.skill_call, DISPATCH.tool

DENIALS_ENV = "AGENT_DENIALS"

WRITE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
SHELLS = {"shell", "bash", "runterminalcmd", "runterminalcommand"}
SHELL_ENTRY = re.compile(r"^Bash\((.+)\)$")


def deny_entries(spec: str) -> list[str]:
    entries, depth, current = [], 0, ""
    for char in spec:
        depth += (char == "(") - (char == ")")
        if depth <= 0 and (char == "," or char.isspace()):
            entries.append(current)
            current, depth = "", 0
        else:
            current += char
    entries.append(current)
    return [entry.strip() for entry in entries if entry.strip()]


def refused(entries: list[str], name: str, inputs: dict) -> str:
    for entry in entries:
        shell = SHELL_ENTRY.match(entry)
        if shell and name in SHELLS:
            hit = fnmatch.fnmatchcase(str(inputs.get("command")).strip(), shell.group(1).strip().replace(":*", "*"))
        else:
            hit = (entry in WRITE_TOOLS and name in EDITS
                   or entry in ("WebSearch", "WebFetch") and name.startswith("web")
                   or re.sub(r"[^a-z]", "", entry.lower()) == name)
        if hit:
            return entry
    return ""


def note(payload: object, denied: bool) -> None:
    ledger = os.environ.get(DENIALS_ENV)
    if not ledger:
        return
    with open(ledger, "a", encoding="utf-8") as handle:
        if denied:
            row = {key: payload.get(key) for key in ("tool_name", "tool_use_id", "tool_input")} \
                if isinstance(payload, dict) else {}
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def answer(agent: str, text: str) -> dict | None:
    if agent == "cursor":
        return {"permission": "deny", "user_message": text, "agent_message": text} if text else {"permission": "allow"}
    if not text:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": text}}
