"""agents.transcript: calls and subagents of a session of Claude Code."""

import json
import os
import re
from collections.abc import Collection, Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

from core.api import ActionResult
from engine.api.types import SubagentSpan, ToolCall, TranscriptIn, TranscriptOut

from ..messages import msg
from .tools import exit_code, tool

_NOTIFIED = re.compile(r"<task-id>([^<]+)</task-id>")

_Row = dict[str, Any]


def transcript(i: TranscriptIn) -> ActionResult[TranscriptOut]:
    # Сессию без хуков движок не знает, а команде, которую она зовет, ее называет сам агент.
    session = i["session"] or os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    file = next((home / "projects").glob(f"*/{session}.jsonl"), None) if session else None
    if file is None:
        return {"status": "failure", "findings": [
            {"ruleId": "agents.claude-code/transcript", "message": {"text": msg("claude_no_session", session)}}]}
    subagents = {path.stem.removeprefix("agent-"): list(_rows(path))
                 for path in sorted((file.with_suffix("") / "subagents").glob("agent-*.jsonl"))}
    everything = [*_rows(file), *(row for rows in subagents.values() for row in rows)]
    ended = _ended(everything)
    out: TranscriptOut = {
        "calls": _calls(everything), "subagents": [_span(name, rows, name in ended) for name, rows in subagents.items() if rows]}
    # Строк с одним ответом модели столько, сколько в нем блоков, и расход стоит в каждой.
    answers = {row["message"]["id"]: row["message"] for row in everything if row["type"] == "assistant"}
    if answers:
        spent = [message["usage"] for message in answers.values()]
        out["usage"] = {"inputTokens": total(spent, "input_tokens"), "outputTokens": total(spent, "output_tokens"),
                        "cacheTokens": total(spent, "cache_read_input_tokens", "cache_creation_input_tokens")}
        out["model"] = next(iter(answers.values()))["model"]
    return {"status": "success", "data": out}


def total(spent: Collection[Mapping[str, Any]], *names: str) -> int:
    """Returns the sum of counters over several usages."""
    return sum(usage.get(name, 0) for usage in spent for name in names)


# Последнюю строку живой сессии агент мог не дописать, а негодная среди других - порча журнала: судить по нему нельзя.
# splitlines здесь не годится: внутри строки JSON бывает U+2028.
def _rows(file: Path) -> Iterator[_Row]:
    """Returns messages of a transcript."""
    *lines, _ = file.read_text(encoding="utf-8").split("\n")
    for line in lines:
        row = json.loads(line)
        if row.get("type") in ("user", "assistant"):
            yield row


def _ended(rows: Iterable[_Row]) -> set[str]:
    """Returns the subagents whose end the sessions that started them know."""
    found = set()
    for row in rows:
        result, content = row.get("toolUseResult"), row["message"]["content"]
        if isinstance(result, dict) and result.get("status") == "completed" and "agentId" in result:
            found.add(result["agentId"])
        if row["type"] == "user" and isinstance(content, str):   # субагент работал в фоне
            found.update(_NOTIFIED.findall(content))
    return found


def _calls(rows: list[_Row]) -> list[ToolCall]:
    """Returns the calls of tools with what they returned."""
    results = {block["tool_use_id"]: (row, block) for row, block in _blocks(rows, "tool_result")}
    found: list[ToolCall] = []
    for row, block in _blocks(rows, "tool_use"):
        name, given = tool(block["name"], block["input"])
        done = results.get(block["id"])
        if name != "Bash" and done and done[1].get("is_error"):   # отклонен или упал: файл не прочитан и не изменен
            continue
        call: ToolCall = {"tool": name, "input": given, "time": row["timestamp"]}
        if "agentId" in row:
            call["subagent"] = row["agentId"]
        if name == "Bash" and done:
            code = _code(*done)
            if code is not None:
                call["exitCode"] = code
        found.append(call)
    return found


def _span(name: str, rows: list[_Row], ended: bool) -> SubagentSpan:
    found: SubagentSpan = {"id": name, "start": rows[0]["timestamp"]}
    if ended:
        found["end"] = rows[-1]["timestamp"]
    return found


def _blocks(rows: Iterable[_Row], kind: str) -> Iterator[tuple[_Row, dict[str, Any]]]:
    """Returns blocks of a kind with their messages."""
    for row in rows:
        content = row["message"]["content"]
        yield from ((row, block) for block in (content if isinstance(content, list) else []) if block["type"] == kind)


# У вызовов субагента toolUseResult нет: 0 это, 1 без ошибки или команда еще идет в фоне, агент не говорит.
def _code(row: _Row, block: dict[str, Any]) -> int | None:
    return exit_code(row.get("toolUseResult"), str(block["content"]) if block.get("is_error") else None)
