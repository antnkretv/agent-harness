from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

from agent_hook import WRITE_TOOLS, Agent, paired, tool_entries
from agent_links import linked
from executables import executable

READ = ("Read", "Grep", "Glob")
SESSION = ("TodoWrite", "Task", "Skill")
WORKSPACE_CONFIG = (".cursor", ".claude/settings.json", ".claude/settings.local.json")


TOOL_SUFFIX = "ToolCall"


def body(event: dict) -> tuple[str, dict] | None:
    call = event.get("tool_call")
    if not isinstance(call, dict):
        return None
    tool = call.get("tool")
    if isinstance(tool, dict) and isinstance(tool.get("case"), str):
        named = [(tool["case"], tool.get("value"))]
    else:
        named = list(call.items())
    named = [(key, value) for key, value in named if key.endswith(TOOL_SUFFIX)]
    if len(named) != 1 or not isinstance(named[0][1], dict):
        return None
    name, found = named[0]
    base = name[:-len(TOOL_SUFFIX)]
    return base[:1].upper() + base[1:], found


def arguments(found: dict) -> dict:
    args = found.get("args")
    if not isinstance(args, dict):
        return {}
    return {**args, "subagent_type": args["subagentType"]} if args.get("subagentType") else args


def denied(text: str) -> dict:
    return {"permission": "deny", "user_message": text, "agent_message": text}


def shell(entry: str) -> str:
    from permission_policy import PREFIX_SUFFIX, SHELL_META, shell_command

    command = shell_command(entry)
    if not command or ":" in command or SHELL_META.search(command):
        return ""
    binary, _, arguments = command.partition(" ")
    suffix = PREFIX_SUFFIX.search(entry[5:-1])
    tail = suffix.group().replace(":", "") if suffix else ""
    return "Shell(" + binary + (":" + arguments + tail if arguments else "") + ")"


def read_object(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def hide(session, name: str) -> None:
    path = session.workdir / name
    if not os.path.lexists(path):
        return
    aside = session.temp / "workspace" / name
    aside.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(path), str(aside))

    def restore() -> None:
        if os.path.lexists(path):
            if path.is_dir() and not linked(path):
                shutil.rmtree(path)
            else:
                path.unlink()
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(aside), str(path))

    session.undo.append(restore)


class Cursor(Agent):
    def reply(self, event: str, text: str) -> dict | None:
        if event == "read":
            return {"permission": "allow"}
        if event == "tool":
            return denied(text) if text else {"permission": "allow"}
        if event == "prompt":
            return {"continue": True}
        return {"followup_message": text} if text else {}

    def refuse(self, event: str, text: str) -> tuple[dict | None, int]:
        return {"continue": False, "user_message": text} if event == "prompt" else denied(text), 0

    def allow(self, spec: str) -> list[str]:
        from permission_policy import GLOB, shell_command, unenforced

        allow, skipped = [], []
        for entry in tool_entries(spec):
            found = shell(entry) if not GLOB.search(shell_command(entry)) else ""
            if found:
                allow.append(found)
            elif entry in READ:
                allow.append("Read(**)")
            elif entry in WRITE_TOOLS:
                allow.append("Write(**)")
            elif tool := re.fullmatch(r"mcp__([A-Za-z0-9-]+(?:_[A-Za-z0-9-]+)*)(?:__([\w-]+))?", entry):
                allow.append("Mcp(" + tool.group(1) + ":" + (tool.group(2) or "*") + ")")
            elif entry not in SESSION:
                skipped.append(entry)
        unenforced(self.kind, skipped, allow=True)
        return list(dict.fromkeys(allow))

    def deny(self, spec: str) -> list[str]:
        from permission_policy import unenforced

        deny, skipped = [], []
        for entry in tool_entries(spec):
            found = shell(entry)
            if found:
                deny.append(found)
            elif entry in WRITE_TOOLS:
                deny.append("Write(**)")
            elif entry == "WebFetch":
                deny.append("WebFetch(*)")
            elif entry == "WebSearch":
                continue
            else:
                skipped.append(entry)
        unenforced(self.kind, skipped)
        return list(dict.fromkeys(deny))

    def home(self, session) -> Path:
        from agent_provider import deny_hook, write_private
        from permission_policy import executable_denies

        real = Path(os.environ.get("HOME") or Path.home())
        home = session.temp / "home"
        config = home / ".cursor"
        config.mkdir(parents=True)
        if os.name == "nt":
            session.env["HOME"] = str(real)
            session.env["USERPROFILE"] = str(home)
        else:
            session.env["HOME"] = str(home)
            if real.is_dir():
                for entry in real.iterdir():
                    if entry.name != ".cursor":
                        (home / entry.name).symlink_to(entry)

        xdg = os.environ.get("XDG_CONFIG_HOME")
        source = Path(os.environ.get("CURSOR_CONFIG_DIR") or (Path(xdg) / "cursor" if xdg else real / ".cursor"))
        settings = read_object(source / "cli-config.json")
        permissions = settings.get("permissions") if isinstance(settings.get("permissions"), dict) else {}
        deny = [item for item in permissions.get("deny") or [] if isinstance(item, str)]
        deny += self.deny(executable_denies(session.args.disallowed_tools, session.readonly))
        settings["permissions"] = {**permissions, "deny": list(dict.fromkeys(deny))}
        if session.args.allowed_tools and not session.readonly:
            settings["permissions"]["allow"] = self.allow(session.args.allowed_tools)
        settings.setdefault("version", 1)
        write_private(config / "cli-config.json", settings)
        write_private(config / "hooks.json", {"version": 1, "hooks": {"preToolUse": [
            {"command": deny_hook(session, self.provider["hook"]), "failClosed": True}]}})
        return home

    def command(self, session) -> list[str]:
        args = session.args
        model = args.model
        if args.effort and "[" not in model and model != "auto":
            model += f"[effort={args.effort}]"
        home = self.home(session)
        session.env["CURSOR_CONFIG_DIR"] = str(home / ".cursor")
        if session.review:
            for name in WORKSPACE_CONFIG:
                hide(session, name)
        command = [executable("cursor-agent", path=session.env.get("PATH")), "-p", "--output-format", "stream-json", "--model", model,
                   "--workspace", str(session.workdir), "--trust", "--disable-project-configs"]
        if session.readonly:
            command += ["--mode", "ask"]
        elif not args.allowed_tools:
            command.append("--force")
        for folder in args.add_dir:
            command += ["--add-dir", folder]
        return command

    def calls(self, items: list) -> list[tuple[str | None, dict]]:
        seen, found = set(), []
        for index, item in enumerate(items):
            if not isinstance(item, dict) or item.get("type") != "tool_call":
                continue
            key = item.get("call_id") or f"#{index}"
            if key in seen:
                continue
            seen.add(key)
            call = body(item)
            found.append((call[0], arguments(call[1])) if call else (None, {}))
        return found

    def subagents(self, items: list) -> list[tuple[str, str]]:
        from session_log import FANOUT_TOOLS

        asked, answered = {}, {}
        for index, item in enumerate(items):
            call = body(item) if isinstance(item, dict) and item.get("type") == "tool_call" else None
            if call and call[0] in FANOUT_TOOLS:
                key = item.get("call_id") or f"#{index}"
                asked.setdefault(key, arguments(call[1]))
                if isinstance(call[1].get("result"), dict):
                    answered[key] = call[1]["result"].get("success")
        return paired(asked, answered)

    def spent(self, item: dict, facts: dict, early: bool) -> list[tuple[str, dict]]:
        from session_cost import stream_spent

        return [] if early else stream_spent(item, facts)

    def digest(self, items: list, final: dict) -> dict:
        from session_log import cut_session, reads, record, session_tree, walk
        from session_results import native_result

        native = native_result(items)
        if not native:
            return cut_session(final)
        notes: dict = {}
        out = record(final, native, notes)
        out["fanout"] = walk(self.calls(items), None, notes)
        out["documents"] = reads(self, items, session_tree(), skills=True)
        return out
