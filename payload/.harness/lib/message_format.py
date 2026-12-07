from __future__ import annotations

import re

LINE = re.compile(r"^MSG_([a-z][a-z0-9_]*)='([^']*)'", re.MULTILINE)
MACHINE_MARK = "# machine"
MACHINE = re.compile(rf"^MSG_([a-z][a-z0-9_]*)='[^']*'[ \t]+{MACHINE_MARK}[ \t]*$", re.MULTILINE)


def load(path: str) -> dict[str, str]:
    try:
        with open(path, encoding="utf-8") as handle:
            return dict(LINE.findall(handle.read()))
    except OSError:
        return {}


def format_message(templates, key: str, *args: object) -> str:
    template = templates.get(key)
    if template is None:
        return " ".join(["@" + key, *map(str, args)])
    return template % args


def machine_keys(text: str) -> set[str]:
    return set(MACHINE.findall(text))
