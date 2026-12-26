"""agents.transcript: calls of a session of Codex."""

import json
from collections.abc import Iterator, Mapping
from typing import Any

from core.api import ActionResult
from engine.api.types import ToolCall, TranscriptIn, TranscriptOut, Usage

from ..messages import msg
from .permissions import home


# Субагентов расширение не различает: возможности parallel у него нет.
def transcript(i: TranscriptIn) -> ActionResult[TranscriptOut]:
    file = next((home() / "sessions").rglob(f"rollout-*-{i['session']}.jsonl"), None)
    if file is None:
        return {"status": "failure", "findings": [
            {"ruleId": "agents.codex/transcript", "message": {"text": msg("codex_no_session", i["session"])}}]}
    out: TranscriptOut = {"calls": [], "subagents": []}
    # Последнюю строку живой сессии агент мог не дописать, а негодная среди других - порча журнала: судить по нему нельзя.
    *lines, _ = file.read_text(encoding="utf-8").split("\n")
    for row in map(json.loads, lines):
        payload = row["payload"]
        if row["type"] == "turn_context":
            out["model"] = payload["model"]
        elif payload.get("type") == "item_completed":
            out["calls"] += _calls(row["timestamp"], payload["item"])
        elif payload.get("type") == "token_count" and payload.get("info"):
            out["usage"] = usage(payload["info"]["total_token_usage"])   # счет от начала сессии
    return {"status": "success", "data": out}


# Рядом с событиями в выводе есть строки stderr, а последнюю строку журнала живой сессии агент мог не дописать.
# splitlines здесь не годится: внутри строки JSON бывает U+2028.
def events(text: str) -> Iterator[dict[str, Any]]:
    """Returns the JSON objects among the lines of a text."""
    for line in text.split("\n"):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


# Во входе Codex считает и токены кеша.
def usage(spent: Mapping[str, int]) -> Usage:
    """Returns the usage in the common form."""
    cached = spent.get("cached_input_tokens", 0)
    return {"inputTokens": spent["input_tokens"] - cached, "outputTokens": spent["output_tokens"], "cacheTokens": cached}


def _calls(time: str, item: Mapping[str, Any]) -> Iterator[ToolCall]:
    """Returns the calls an item tells about."""
    if item["type"] == "CommandExecution":
        words = item["command"]
        call: ToolCall = {"tool": "Bash", "input": {"command": words[-1] if words[1:-1] in (["-lc"], ["-c"]) else " ".join(words)}, "time": time}
        if isinstance(item.get("exit_code"), int):
            call["exitCode"] = item["exit_code"]
        yield call
    elif item["type"] == "FileChange" and item.get("status", "completed") == "completed":
        for path in item["changes"]:
            yield {"tool": "edit", "input": {"path": path}, "time": time}
