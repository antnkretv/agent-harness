from __future__ import annotations

import glob
import json
import os

from agent_hook import Agent, paired, reply_text
from executables import executable


def uses(item: object, kind: str = "tool_use") -> list:
    if not isinstance(item, dict):
        return []
    message = item.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return []
    return [block for block in content if isinstance(block, dict) and block.get("type") == kind]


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
        if args.allowed_tools:
            command += ["--allowedTools", args.allowed_tools]
        disallowed = ",".join(filter(None, [args.disallowed_tools, "Bash" if args.mode == "reply" else ""]))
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

        asked, results, handed, final = {}, {}, {}, {}
        for item in items:
            if not isinstance(item, dict):
                continue
            if item.get("isSidechain") and item.get("type") == "assistant" and (text := reply_text(uses(item, "text"))):
                final[item.get("agentId")] = text
            for block in uses(item):
                if block.get("name") in FANOUT_TOOLS and isinstance(block.get("input"), dict):
                    asked[block.get("id")] = block["input"]
            attachment = item.get("attachment") if isinstance(item.get("attachment"), dict) else {}
            origin = attachment.get("origin") if isinstance(attachment.get("origin"), dict) else {}
            if origin.get("handback"):
                handed[origin.get("from")] = origin.get("handbackReportText")
            result = item.get("toolUseResult") if isinstance(item.get("toolUseResult"), dict) else {}
            for block in uses(item, "tool_result"):
                results[block.get("tool_use_id")] = (result, block.get("content"))
        answered = {key: reply_text(result.get("handbackReport")) or reply_text(handed.get(result.get("agentId")))
                    or (final.get(result["agentId"], "") if result.get("agentId") else reply_text(content))
                    for key, (result, content) in results.items()}
        return paired(asked, answered)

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
