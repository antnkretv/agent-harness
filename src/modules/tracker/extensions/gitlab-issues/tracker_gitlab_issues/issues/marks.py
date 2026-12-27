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
    name, value = next(reversed(_MARK.findall(text)), ("", ""))
    try:
        return json.loads(value) if name == kind else None
    except ValueError:
        return None


def visible(text: str) -> str:
    """Returns a text without hidden lines."""
    return _MARK.sub("", text).rstrip()
