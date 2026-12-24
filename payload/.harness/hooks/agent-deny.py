#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import re
import shlex
from pathlib import Path
import sys

KIT = Path(__file__).parents[1]
sys.path[:0] = [str(KIT / "lib")]
from manifest import root as project_root  # noqa: E402
ROOT = Path(project_root())
import agent_hook
from platform_messages import msg


PREFIXES = {"if", "then", "else", "elif", "do", "while", "until", "{", "!", "time", "nohup", "exec", "env", "command"}
ASSIGNMENT = re.compile(r"[A-Za-z_]\w*=")
CACHED = re.compile(r"/\.cache/agent-harness-[^/]+/")
DELIMITER = re.compile(r"[A-Za-z_][\w.-]*")


def scripts() -> None:
    if str(KIT / "scripts") not in sys.path:
        sys.path[:0] = [str(KIT / "scripts")]
    import script_paths  # noqa: F401


def declared() -> list[str]:
    scripts()
    from manifest import methodology
    from permission_policy import declared_denies
    return declared_denies(methodology("policies.permissions.deny"))


def heredoc_end(row: str) -> str | None:
    lexer = shlex.shlex(row, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        words = list(lexer)
    except ValueError:
        return None
    for index, word in enumerate(words[:-1]):
        if word == "<<":
            rest = words[index + 1:]
            end = rest[1] if rest[0] == "-" and len(rest) > 1 else rest[0].removeprefix("-")
            if DELIMITER.fullmatch(end):
                return end
    return None


def unheredoc(script: str) -> str:
    kept, end = [], None
    for row in script.splitlines():
        if end is not None:
            if row.strip() == end:
                end = None
            continue
        kept.append(row)
        end = heredoc_end(row)
    return "\n".join(kept)


def segments(command: str) -> list[str]:
    scripts()
    from session_log import SHELL_WRAPPERS, shell_command, shell_segments
    script, _ = shell_command(command, False)
    found = []
    for words in shell_segments(unheredoc(script)):
        while words and (words[0] in PREFIXES or ASSIGNMENT.match(words[0])):
            words = words[1:]
        if len(words) >= 3 and Path(words[0]).name.lower() in SHELL_WRAPPERS and words[1] in ("-c", "-lc"):
            found += segments(words[2])
        elif words:
            found.append(" ".join(words))
    return found


def commands(inputs: dict) -> list:
    return [inputs, *({**inputs, "command": line} for line in segments(inputs["command"]))]


def kit_refusal(agent: str, payload: dict, inputs: dict) -> str:
    cwd = str(payload.get("cwd") or ROOT)
    for line in segments(inputs["command"]):
        words = line.split() or [""]
        if words[0] == "cd" and len(words) > 1:
            cwd = os.path.join(cwd, os.path.expanduser(words[1]))
        elif agent_hook.hooked(agent).edits(line):
            for path in (os.path.realpath(os.path.join(cwd, word)) for word in words[1:]):
                if os.path.isfile(path) and (CACHED.search(path) or Path(path).is_relative_to(KIT.resolve())):
                    return msg("perms_kit_edit", words[0])
    return ""


def merge_refusal(payload: dict, name: str, inputs: dict) -> str:
    scripts()
    import merge_policy
    return merge_policy.refusal(name, inputs, Path(str(payload.get("cwd") or ROOT)), name in agent_hook.SHELLS)


def main() -> int:
    agent, spec = (sys.argv[1:3] + ["", ""])[:2]
    payload: object = {}
    try:
        entries = agent_hook.tool_entries(spec) if spec else declared()
        if not entries:
            raise ValueError(msg("perms_hook_no_denies"))
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict) or not isinstance(payload.get("tool_name"), str):
            raise ValueError(msg("perms_tool_name_missing"))
        name, inputs = agent_hook.tool(payload), payload.get("tool_input") or {}
        if not isinstance(inputs, dict):
            raise ValueError(msg("perms_tool_input_invalid"))
        if name in agent_hook.SHELLS and not isinstance(inputs.get("command"), str):
            raise ValueError(msg("perms_shell_missing"))
        given = commands(inputs) if name in agent_hook.SHELLS else [inputs]
        entry = next(filter(None, (agent_hook.refused(entries, name, each) for each in given)), "")
        reason = msg("perms_required_deny", entry) if entry else merge_refusal(payload, name, inputs)
        if not reason and name in agent_hook.SHELLS:
            reason = kit_refusal(agent, payload, inputs)
    except Exception as error:
        reason = str(error) or type(error).__name__
    try:
        if spec:
            agent_hook.note(payload, bool(reason))
    except OSError as error:
        print(msg("perms_ledger_unwritten", error), file=sys.stderr)
    output = agent_hook.hooked(agent).reply("tool", reason)
    if output:
        print(json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
