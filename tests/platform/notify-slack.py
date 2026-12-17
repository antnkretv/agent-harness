#!/usr/bin/env python3
"""Канал Slack по виду уведомления.

Канал Slack для вида уведомления задает настройка channels, вид без своего канала уходит в общий канал
channel. Ответ Slack здесь дает заглушка.

    python3 .harness/tests/notify-slack.py
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[2] / ".harness" / "kit"
if not (KIT / "notify" / "channels" / "slack.py").is_file():
    print("notify-slack: SKIP - уведомления не установлены")
    sys.exit(0)
sys.path.insert(0, str(KIT / "lib"))
spec = importlib.util.spec_from_file_location("notify_channel_slack", KIT / "notify" / "channels" / "slack.py")
slack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(slack)

failed = 0
checked = 0


def report(name: str, want, got) -> None:
    global failed, checked
    checked += 1
    if want == got:
        return
    failed += 1
    print(f"  FAIL  {name}\n        ждали: {want}\n        было:  {got}", file=sys.stderr)


settings = {"token": "xoxb-probe", "channel": "releases", "channels": {"alerts": "oncall"}, "thread": ""}
slack.setting = lambda path, key, default=None: settings.get(key, default)
posted: list[str] = []
slack.call = lambda token, method, message=None, **query: posted.append(message["channel"]) or {"ok": True}


def channel(kind: str) -> str:
    posted.clear()
    os.environ.update({"NOTIFY_KIND": kind, "NOTIFY_TITLE": "заголовок", "NOTIFY_BODY": "текст"})
    slack.deliver()
    return posted[-1] if posted else ""


print("notify-slack.py - канал Slack по виду уведомления:")
report("вид со своим каналом уходит в него", "oncall", channel("alerts"))
report("вид без своего канала уходит в общий", "releases", channel("release"))

print()
if failed:
    print(f"notify-slack: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"notify-slack: {checked} проверок пройдено")
