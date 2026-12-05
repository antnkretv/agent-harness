from __future__ import annotations

import json
import os
from pathlib import Path

from installer.catalog import load_catalog, load_kit
from installer.resources import LINE, format_message, kit_documents, runtime_files

KIT = Path(__file__).resolve().parents[2]
KIT_DOCUMENTS = kit_documents(KIT)
SHIPPED = (*KIT_DOCUMENTS, *runtime_files(KIT))
TREES = ("payload", "fragments", "skills")
TEMPLATES = dict(LINE.findall((KIT / "tools" / "messages.env").read_text(encoding="utf-8")))


def msg(key: str, *args: object) -> str:
    return format_message(TEMPLATES, key, *args)


def manifest() -> dict:
    """Шаблоны следов проекта, который шлет правки в комплект, лежат вне репозитория: их файл называет
    AGENT_HARNESS_LEAKS, и сверка добавляет их к шаблонам kit.json."""
    kit = load_kit(KIT)
    extra = os.environ.get("AGENT_HARNESS_LEAKS")
    if extra:
        kit["leaks"] = kit["leaks"] + json.loads(Path(extra).read_text(encoding="utf-8"))
    return kit


catalog = load_catalog

REFERENCE = "docs/reference/harness-parameters.md"


