from __future__ import annotations

import fnmatch
import json
import os
import re

import manifest

PIPELINE_RUN = "pipeline-run.py"
EDITS = {"edit", "write", "multiedit", "notebookedit", "applypatch", "strreplace", "delete"}

DENIALS_ENV = "AGENT_DENIALS"

WRITE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
SHELLS = {"shell", "bash", "runterminalcmd", "runterminalcommand"}
SHELL_ENTRY = re.compile(r"^Bash\((.+)\)$")


def skill_call(prompt: str) -> "re.Match | None":
    try:
        skills = list(manifest.skills())
        prefixes = {str(spec["provider"]["skillPrefix"])
                    for spec in manifest.catalog_module("agents")["extensions"].values()}
    except (OSError, ValueError, LookupError, TypeError, AttributeError):
        return None
    names = "|".join(re.escape(str(name)) for name in skills)
    marks = "|".join(re.escape(mark) for mark in sorted(prefixes))
    return re.match(rf"\s*(?:{marks})(?P<skill>{names})(?=\s|$)", prompt) if names and marks else None


def strings(value: object) -> list[str]:
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [text for item in value for text in strings(item)]
    return [value] if isinstance(value, str) else []


def tool(payload: dict) -> str:
    return re.sub(r"[^a-z]", "", str(payload.get("tool_name") or "").lower())


def tool_entries(spec: str) -> list[str]:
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


class Agent:
    kind = ""
    env: tuple[str, ...] = ()

    def __init__(self, settings: dict):
        self.settings = settings

    @property
    def provider(self) -> dict:
        return extensions().get(self.kind, {}).get("provider") or {}

    def reply(self, event: str, text: str) -> dict | None:
        if not text:
            return None
        if event == "tool":
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                           "permissionDecisionReason": text}}
        if event == "prompt":
            return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}}
        return {"decision": "block", "reason": text}

    def refuse(self, event: str, text: str) -> tuple[dict | None, int]:
        return None, 0 if event == "stop" else 2

    def notice(self, text: str) -> dict | None:
        return None

    def start_env(self) -> dict[str, str]:
        return {}

    def link(self) -> str:
        return ""

    def command(self, session) -> list[str]:
        raise NotImplementedError(self.kind)

    def outcome(self, session, log, code: int):
        from agent_results import stream_outcome

        return stream_outcome(session, log, code)

    def note(self, slot: dict, transcript: str) -> bool:
        if not transcript or transcript in slot.get("journals", []):
            return False
        slot.setdefault("journals", []).append(transcript)
        return True

    def transcript(self, slot: dict) -> str:
        found = slot.get("journals", [])
        living = [path for path in found if os.path.isfile(path)]
        return max(living, key=os.path.getmtime) if living else next(iter(found[::-1]), "")

    def subjournals(self, path: str) -> list[str]:
        return []

    def calls(self, items: list) -> list[tuple[str | None, dict]]:
        return []

    def executions(self, items: list) -> list[dict]:
        return []

    def subagents(self, items: list) -> list[tuple[str, list[str]]]:
        return []

    def spent(self, item: dict, facts: dict, early: bool) -> list[tuple[str, dict]]:
        return []

    def merge_methods(self, root) -> list[tuple[str, str]]:
        return []

    def digest(self, items: list, final: dict) -> dict:
        from session_log import cut_session

        return cut_session(final)


def extensions() -> dict[str, dict]:
    return manifest.catalog_module(manifest.AGENTS).get("extensions") or {}


def agent(kind: str) -> Agent:
    try:
        found = manifest.adapter(manifest.AGENTS, kind) if kind in extensions() else None
    except ImportError:
        found = None
    found = found or Agent({})
    found.kind = kind
    return found


def hooked(name: str) -> Agent:
    return agent(next((kind for kind, spec in extensions().items() if (spec.get("provider") or {}).get("hook") == name), ""))
