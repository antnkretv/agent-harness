"""Fields of an issue."""

import re
from hashlib import sha256
from typing import Any

from modules.tracker.types import TitleVars

from .api import settings

KIT = "ah"
"""Label of issues the kit finds by a key."""

_TYPE = "Task"
_VARIABLE = re.compile(r"[(\[{]*(\$\{(\w+)\})[)\]}]*:?[ _/-]?")


# Пустая переменная уходит вместе со скобками, двоеточием и разделителем.
def title(values: TitleVars) -> str:
    """Returns the title by the template of the module."""
    template, known = str(settings()["title"]), {name: str(value) for name, value in values.items() if value}
    text = _VARIABLE.sub(lambda found: found[0].replace(found[1], known[found[2]]) if found[2] in known else "", template).strip()
    # Разделитель перед последней переменной лежит в куске предыдущей.
    names = [name for _, name in _VARIABLE.findall(template)]
    return text.rstrip(" -_/") if names and names[-1] not in known else text


def of_title(values: TitleVars) -> dict[str, Any]:
    """Returns the title, the type, the priority and the component."""
    fields: dict[str, Any] = {"summary": title(values)}
    if values.get("Type"):
        fields["issuetype"] = {"name": values["Type"]}
    if values.get("Priority"):
        fields["priority"] = {"name": values["Priority"]}
    if values.get("Area"):
        fields["components"] = [{"name": values["Area"]}]
    return fields


def created(values: TitleVars, body: str, labels: list[str]) -> dict[str, Any]:
    """Returns fields of a new issue."""
    return {"project": {"key": settings()["project"]}, "issuetype": {"name": _TYPE}, "description": body, "labels": labels,
            **of_title(values)}


# Метку Jira ищет точно и без задержки индекса текста, а пробелов в ней быть не может.
def key_label(key: str) -> str:
    """Returns the label of issues with a key."""
    return f"{KIT}-{sha256(key.encode()).hexdigest()[:16]}"
