from __future__ import annotations
import re
from ci_common import msg
from agent_hook import SHELL_ENTRY, WRITE_TOOLS, tool_entries
from agent_models import SessionError

PREFIX_SUFFIX = re.compile(r"(?::\*| ?\*)$")
GLOB = re.compile(r"[*?\[]")
SHELL_META = re.compile(r"[;&|<>`$\n\r]")


def shell_command(entry: str) -> str:
    match = SHELL_ENTRY.match(entry)
    return PREFIX_SUFFIX.sub("", match.group(1).strip()).strip() if match else ""


def unenforced(provider: str, entries: list[str]) -> None:
    if entries:
        raise SessionError(msg("agent_run_deny_unenforced", provider, ", ".join(entries)))


def declared_denies(records: list[dict]) -> list[str]:
    entries, names = [], set()
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("id"), str) or not record["id"] \
                or not isinstance(record.get("bash"), str) or not record["bash"].strip() \
                or not isinstance(record.get("prefix"), bool):
            raise SessionError(msg("perms_record_invalid", repr(record)))
        if record["id"] in names:
            raise SessionError(msg("perms_record_duplicate", record["id"]))
        names.add(record["id"])
        entries.append("Bash(" + record["bash"] + ("*" if record["prefix"] else "") + ")")
    return entries


def unallowed(provider: str, entries: list[str]) -> None:
    if entries:
        raise SessionError(msg("agent_run_allow_unenforced", provider, ", ".join(entries)))


def executable_denies(spec: str, review: bool, enforced: tuple[str, ...] = ()) -> str:
    entries = tool_entries(spec)
    if review:
        entries = [entry for entry in entries if entry not in (*WRITE_TOOLS, *enforced)]
    return ",".join(entries)
