"""Values of text registries."""

import json
import re

# Значение с пометкой "# machine" читает программа.
_MESSAGE = re.compile(r"^MSG_[a-z][a-z0-9_]*='([^']*)'(?![ \t]+# machine[ \t]*$)", re.MULTILINE)
# Двоеточие после строки - признак ключа.
_STRING = re.compile(r'("(?:\\.|[^"\\])*")(\s*:)?')


# Не JSON - ValueError.
def entries(path: str, text: str) -> list[tuple[int, str]]:
    """Returns lines and one-line values of messages.env or of a JSON dictionary."""
    if path.endswith(".env"):
        found = [(match.start(1), match[1]) for match in _MESSAGE.finditer(text)]
    else:
        json.loads(text)
        found = [(match.start(), json.loads(match[1])) for match in _STRING.finditer(text) if not match[2]]
    values, line, previous = [], 1, 0
    for start, value in found:
        line += text.count("\n", previous, start)
        previous = start
        values.append((line, " ".join(value.split()) + "\n"))
    return values
