#!/usr/bin/env python3
"""Отрицательные пробы схемы манифеста: читатель манифеста отказывает на каждом классе нарушения формы.

Каждая проба меняет одно место копии `.harness/project/manifest.json` и зовет `manifest.problems` - ту же проверку
схемы, что делают установщик и гейт check-pipeline. Отказ должен назвать место.

    python3 .harness/tests/manifest-shape.py
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

ROOT = Path(__file__).resolve().parents[2]
if not (ROOT / ".harness" / "kit").is_dir():
    ROOT = ROOT.parent
SOURCE = ROOT / ".harness" / "project" / "manifest.json"
if not SOURCE.is_file():
    raise SystemExit(f"Installed harness file is missing: {SOURCE}")
sys.path.insert(0, str(ROOT / ".harness" / "kit" / "lib"))
import manifest  # noqa: E402

BASE = json.loads(SOURCE.read_text(encoding="utf-8"))


def unknown_key(data: dict) -> str:
    data["project"]["owner"] = "x"
    return "project.owner"


def unknown_setting(data: dict) -> str:
    data["modules"]["agents"].setdefault("settings", {})["model"] = "x"
    return "modules.agents.settings.model"


def unknown_module(data: dict) -> str:
    data["modules"]["backend"] = {}
    return "modules.backend"


def wrong_type(data: dict) -> str:
    data["modules"]["agents"].setdefault("settings", {})["findings"] = 5
    return "modules.agents.settings.findings"


def text_for_number(data: dict) -> str:
    data["modules"]["alert-triage"] = {"settings": {"grafana": "https://grafana.example.com", "limit": "3"}}
    return "modules.alert-triage.settings.limit"


def missing_required(data: dict) -> str:
    del data["project"]["name"]
    return "project.name"


def missing_setting(data: dict) -> str:
    data["modules"]["alert-triage"] = {"settings": {"limit": 3}}
    return "modules.alert-triage.settings"


def off_without_reason(data: dict) -> str:
    data["modules"]["release"] = {"off": {"replacement": "x"}}
    return "modules.release.off.reason"


def off_with_settings(data: dict) -> str:
    data["modules"]["agents"]["off"] = {"reason": "x"}
    return "modules.agents.extensions"


def rule_record(data: dict) -> str:
    data["rules"] = {"team-rule": {"doc": "README.md", "title": "x"}}
    return "rules.team-rule.title"


PROBES = {"неизвестный ключ": unknown_key, "неизвестная настройка": unknown_setting, "неизвестный модуль": unknown_module,
          "неверный тип": wrong_type, "строка вместо числа": text_for_number, "пропуск обязательного": missing_required,
          "пропуск обязательной настройки": missing_setting, "выключение без причины": off_without_reason,
          "выключение вместе с настройками": off_with_settings, "свое правило вне формы записи реестра": rule_record}


def main() -> int:
    print("manifest-shape.py - отказы схемы манифеста:")
    failed = 0
    clean = manifest.problems(copy.deepcopy(BASE))
    print(f"  {'ok  ' if not clean else 'FAIL'}  исходный манифест принят")
    if clean:
        print("        отказ: " + "; ".join(clean), file=sys.stderr)
    failed += bool(clean)
    for name, probe in PROBES.items():
        data = copy.deepcopy(BASE)
        place = probe(data)
        found = manifest.problems(data)
        passed = any(place in line for line in found)
        failed += not passed
        print(f"  {'ok  ' if passed else 'FAIL'}  {name}: {place}")
        if not passed:
            print("        отказ: " + ("; ".join(found) or "нет"), file=sys.stderr)
    print()
    if failed:
        print(f"manifest-shape: проб не прошло {failed}", file=sys.stderr)
        return 1
    print(f"manifest-shape: проб пройдено {len(PROBES) + 1}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
