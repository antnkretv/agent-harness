from __future__ import annotations

import binascii
import glob
import json
import os
import re
import time
from contextlib import suppress
from datetime import datetime

from agent_hook import Agent, assistant_texts, paired, reply_text, tool_entries, uses
from executables import executable
from manifest import project_root

HANDBACK = "SubagentHandback"
ASYNC = "async_launched"
BACKGROUND = "backgroundTaskId"
QUIET = 600
SED_LINES = re.compile(r"sed (?:-\w+ )*\d+(?:,\d+)?p(?: |$)")
NOTIFIED = re.compile(r"<task-id>([^<]+)</task-id>")


def started(stamp) -> float:
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def narration(block: dict) -> str:
    try:
        spoken = b"narration" in binascii.a2b_base64(str(block.get("signature") or ""))
    except ValueError:
        return ""
    return str(block.get("thinking") or "").strip() if spoken else ""


class ClaudeCode(Agent):
    env = ("CLAUDE_CONFIG_DIR",)

    def notice(self, text: str) -> dict | None:
        return {"systemMessage": text}

    def start_env(self) -> dict[str, str]:
        return {"AGENT_REMOTE": os.environ.get("CLAUDE_CODE_REMOTE") or "false",
                "AGENT_ENV_FILE": os.environ.get("CLAUDE_ENV_FILE", "")}

    def link(self) -> str:
        remote = os.environ.get("CLAUDE_CODE_REMOTE_SESSION_ID", "")
        return "https://claude.ai/code/session_" + remote.removeprefix("cse_") if remote.startswith("cse_") else ""

    def command(self, session) -> list[str]:
        from agent_provider import SCHEMA, deny_hook, write_private

        args, env = session.args, session.env
        command = [executable("claude", path=env.get("PATH")), "-p", "--output-format", "stream-json", "--verbose", "--model", args.model,
                   "--permission-mode", "dontAsk", "--no-session-persistence", "--strict-mcp-config"]
        if args.effort:
            command += ["--effort", args.effort]
        trusted = {} if session.readonly else project_permissions(project_root())
        own = {} if session.readonly else project_permissions(session.workdir)
        allowed = ",".join(dict.fromkeys([*tool_entries(args.allowed_tools), *trusted.get("allow", [])]))
        if allowed:
            command += ["--allowedTools", allowed]
        disallowed = ",".join(dict.fromkeys(filter(None, [*tool_entries(args.disallowed_tools), *trusted.get("deny", []),
                                                         *own.get("deny", []), "Bash" if args.mode == "reply" else ""])))
        if disallowed:
            command += ["--disallowedTools", disallowed]
        for folder in args.add_dir:
            command += ["--add-dir", folder]
        if session.readonly:
            command += ["--setting-sources", "user"]
        settings = session.temp / "settings.json"
        write_private(settings, {"hooks": {"PreToolUse": [
            {"matcher": "*", "hooks": [{"type": "command", "command": deny_hook(session, self.provider["hook"])}]}]}})
        command += ["--settings", str(settings)]
        if session.review:
            command += ["--json-schema", json.dumps(json.loads(SCHEMA.read_text(encoding="utf-8")), separators=(",", ":"))]
        return command

    def subjournals(self, path: str) -> list[str]:
        return sorted(glob.glob(os.path.join(glob.escape(os.path.splitext(path)[0]), "subagents", "*.jsonl")))

    def calls(self, items: list) -> list[tuple[str | None, dict]]:
        return [(str(block.get("name") or ""), block["input"] if isinstance(block.get("input"), dict) else {})
                for item in items for block in uses(item)]

    def subagents(self, items: list) -> list[tuple[str, str]]:
        from session_log import FANOUT_TOOLS

        asked, results, handed, final, notified = {}, {}, {}, {}, set()
        for item in items:
            if not isinstance(item, dict):
                continue
            if item.get("isSidechain") and item.get("type") == "assistant" and (text := reply_text(uses(item, "text"))):
                final[item.get("agentId")] = text
            for block in uses(item):
                if block.get("name") in FANOUT_TOOLS and isinstance(block.get("input"), dict):
                    asked[block.get("id")] = block["input"]
                if item.get("isSidechain") and block.get("name") == HANDBACK and isinstance(block.get("input"), dict):
                    handed[item.get("agentId")] = block["input"].get("message")
            attachment = item.get("attachment") if isinstance(item.get("attachment"), dict) else {}
            origin = attachment.get("origin") if isinstance(attachment.get("origin"), dict) else {}
            if origin.get("handback"):
                handed[origin.get("from")] = origin.get("handbackReportText")
            spoken = reply_text(item.get("message", {}).get("content")) if item.get("type") == "user" and isinstance(item.get("message"), dict) else ""
            notified.update(NOTIFIED.findall(f"{attachment.get('prompt') or ''}{spoken}"))
            result = item.get("toolUseResult") if isinstance(item.get("toolUseResult"), dict) else {}
            for block in uses(item, "tool_result"):
                if result or block.get("tool_use_id") not in results:
                    results[block.get("tool_use_id")] = (result, block.get("content"))
        def answer(result: dict, content) -> str:
            name = result.get("agentId")
            said = reply_text(result.get("handbackReport")) or reply_text(handed.get(name))
            if said or result.get("status") == ASYNC and name not in notified:
                return said
            return final.get(name, "") if name else reply_text(content)

        return paired(asked, {key: answer(result, content) for key, (result, content) in results.items()})

    def pending(self, path: str) -> bool:
        with open(path, encoding="utf-8", errors="replace") as handle:
            raw = handle.read()
        if ASYNC not in raw and BACKGROUND not in raw:
            return False
        done, side, alive = set(NOTIFIED.findall(raw)), os.path.join(os.path.splitext(path)[0], "subagents"), []
        for line in raw.splitlines():
            if ASYNC not in line and BACKGROUND not in line:
                continue
            with suppress(ValueError, AttributeError, TypeError):
                item = json.loads(line)
                result = item.get("toolUseResult") or {}
                name = result.get("agentId") if result.get("status") == ASYNC else result.get(BACKGROUND)
                if name and name not in done:
                    moments = [started(item.get("timestamp"))]
                    for log in (os.path.join(side, f"agent-{name}.jsonl"), str(result.get("backgroundOutputPath") or "")):
                        with suppress(OSError):
                            moments.append(os.path.getmtime(log))
                    alive.append(max(moments))
        return any(time.time() - moment < QUIET for moment in alive)

    def said(self, items: list) -> list[str]:
        return assistant_texts(items) + [text for item in items if isinstance(item, dict) and item.get("type") == "assistant"
                                         and not item.get("isSidechain")
                                         for block in uses(item, "thinking") if (text := narration(block))]

    def chosen(self, items: list) -> bool:
        return any(isinstance(item, dict) and not item.get("isSidechain") and isinstance(item.get("toolUseResult"), dict)
                   and item["toolUseResult"].get("questions") and item["toolUseResult"].get("answers") for item in items)

    def edits(self, command: str) -> bool:
        return command.startswith("sed ") and not SED_LINES.match(command)

    def spent(self, item: dict, facts: dict, early: bool) -> list[tuple[str, dict]]:
        from session_cost import stream_spent

        return [] if early else stream_spent(item, facts)

    def digest(self, items: list, final: dict) -> dict:
        from session_cost import number
        from session_log import cut_session, reads, record, session_tree, vendor_unread, walk
        from session_results import native_result

        native = native_result(items)
        if not native:
            return vendor_unread(cut_session(final))
        notes: dict = {}
        out = record(final, native, notes)
        out["turns"] = number(native.get("num_turns"))
        out["cost_usd"] = number(native.get("total_cost_usd"))
        out["fanout"] = walk(self.calls(items), out["turns"], notes)
        out["documents"] = reads(self, items, session_tree(), skills=True)
        return out if isinstance(native.get("permission_denials"), list) else vendor_unread(out)


def project_permissions(workdir) -> dict[str, list[str]]:
    try:
        with open(os.path.join(workdir, ".claude", "settings.json"), encoding="utf-8") as handle:
            found = json.load(handle).get("permissions") or {}
    except (OSError, ValueError, AttributeError):
        return {}
    return {key: [entry for entry in found[key] if isinstance(entry, str)] for key in ("allow", "deny")
            if isinstance(found, dict) and isinstance(found.get(key), list)}
