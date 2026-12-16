from __future__ import annotations

import json


def session_result(log_path: str) -> dict | None:
    with open(log_path, encoding="utf-8", errors="replace") as handle:
        return parse_session_result(handle.read())


def failure_reason(log_path: str) -> str:
    try:
        found = session_result(log_path)
    except (OSError, ValueError):
        return ""
    lines = str(found.get("result") or "").strip().splitlines() if found and found.get("is_error") else []
    return lines[0] if lines else ""


def parse_session_result(text: str) -> dict | None:
    for row in reversed(text.splitlines()):
        try:
            item = json.loads(row)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("type") == "result":
            return item
    return None


def native_result(items: list) -> dict:
    return next((item for item in reversed(items) if isinstance(item, dict) and item.get("type") == "result"
                 and "comments" not in item), {})
