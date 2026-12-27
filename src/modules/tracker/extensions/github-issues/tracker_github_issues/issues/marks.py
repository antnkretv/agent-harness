"""Hidden lines the kit keeps in texts of issues and comments."""

import json
import re
from typing import Any

# Человек мог дописать текст ниже строки или сохранить его с переводами строк Windows.
_MARK = re.compile(r"^<!-- ah:(\w+) (.*) -->[ \t\r]*$", re.MULTILINE)


def mark(kind: str, value: Any) -> str:
    """Returns a hidden line with a value."""
    text = json.dumps(value, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e")
    return f"<!-- ah:{kind} {text} -->"


# Последняя строка: ее дописал комплект, а строки выше могли прийти из текста агента.
def marked(text: str, kind: str) -> Any:
    """Returns the value of a hidden line or None."""
    found = [value for name, value in _MARK.findall(text) if name == kind]
    try:
        return json.loads(found[-1]) if found else None
    except ValueError:
        return None


def visible(text: str) -> str:
    """Returns a text without hidden lines."""
    return _MARK.sub("", text).rstrip()
