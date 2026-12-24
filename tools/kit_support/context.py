from __future__ import annotations

import functools
import json
import os
import sys
from pathlib import Path

from installer.catalog import load_catalog, load_kit
from installer.resources import LINE, format_message, runtime_files

KIT = Path(__file__).resolve().parents[2]
SHIPPED = runtime_files(KIT)
TREES = ("payload", "fragments", "skills")
TEMPLATES = dict(LINE.findall((KIT / "tools" / "messages.env").read_text(encoding="utf-8")))
msg = functools.partial(format_message, TEMPLATES)


def manifest() -> dict:
    """Шаблоны следов проекта, который шлет правки в комплект, лежат вне репозитория: их файл называет
    AGENT_HARNESS_LEAKS, и сверка добавляет их к шаблонам kit.json."""
    kit = load_kit(KIT)
    extra = os.environ.get("AGENT_HARNESS_LEAKS")
    if extra:
        try:
            patterns = json.loads(Path(extra).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise SystemExit(msg("kit_leaks_unreadable", extra, error)) from None
        if patterns:
            kit["leaks"] = kit["leaks"] + patterns
        else:
            print(msg("kit_leaks_empty", extra), file=sys.stderr)
    return kit


catalog = load_catalog

REFERENCE = "docs/reference/harness-parameters.md"


