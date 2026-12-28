"""Texts extensions publish on a hosting and read back."""

import json
import re
from collections.abc import Callable, Mapping
from typing import Any

from core.api import Finding, config, context
from core.api.types import ApiError, Slots

from ..messages import msg
from ..types import GetReviewOut, ReviewFinding, Verdict
from . import local

SIGNATURE = "<!-- agent -->"
"""Hidden line under a text of the kit."""

_EMPTY = "\0"
_VARIABLE = re.compile(r"\$\{(\w+)\}")
_OF_KIT = ("IssueLink", "IssueKey", "Signature")
_BLOCK = re.compile(r"<!-- (\S.*?) -->\n.*?\n<!-- /\1 -->", re.DOTALL)
_FINDING = re.compile(r"\n\n<!-- ah-finding: (\{.*\}) -->$")
_REST = re.compile(r"\n\n<!-- ah-findings: (\[.*\]) -->$")
_LINK = re.compile(r"^(?:Closes|Refs) (?:#(\d+)|([A-Z][A-Z0-9_]*-\d+))\s*$", re.MULTILINE)
_MENTION = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|refs):?\s+#(\d+)\b", re.IGNORECASE)


# Переменная без значения уходит вместе со строкой: release открывает PR без слотов, а без трекера нет связи с задачей.
def fill(setting: str, values: Slots) -> str:
    """Returns a text by the template a setting of the module names."""
    values = {**values, "Signature": SIGNATURE}
    return compose(setting, lambda name, _: _shown(values.get(name)))


# Незнакомое шаблону имя fill молча пропустил бы, и текст PR остался бы пустым.
def wrong(slots: Slots) -> list[str]:
    """Returns what differs in slots of a PR body from its template."""
    known = _VARIABLE.findall(template("change-body"))
    own = [name for name in dict.fromkeys(known) if name not in _OF_KIT]
    found = [msg("slot_unknown", name, ", ".join(own)) for name in slots if name not in known]
    needed = ["Body"] if "Body" in own else own
    if needed and not any(_shown(slots.get(name)).strip() for name in needed):
        found.append(msg("slot_absent", ", ".join(needed)))
    return found


# value получает имя переменной и ее запись в шаблоне.
def compose(setting: str, value: Callable[[str, str], str]) -> str:
    """Returns a text by a template without lines that have an empty variable."""
    text = _VARIABLE.sub(lambda found: value(found[1], found[0]) or _EMPTY, template(setting))
    lines = "\n".join(line for line in text.splitlines() if _EMPTY not in line)
    return re.sub(r"\n{3,}", "\n\n", lines).strip()


# render ищет шаблон по имени, а настройка может назвать любой файл проекта.
def template(setting: str) -> str:
    """Returns the template a setting of the module names."""
    source = config.source(f"git.{setting}")
    if source["source"] == "default":
        return context.render(f"git/{setting}", {})
    try:
        return (local.top() / str(source["value"])).read_text(encoding="utf-8")
    except (OSError, ValueError) as error:
        raise ApiError(msg("template_unreadable", setting, error)) from None


def signed(text: str) -> str:
    """Returns a text with the signature of the kit."""
    text = text.strip()
    return text if text.endswith(SIGNATURE) else f"{text}\n\n{SIGNATURE}"


def reference(key: str) -> str:
    """Returns an issue key as a link in a text."""
    return f"#{key}" if key.isdigit() else key


# Строку связи шаблон ставит после текста, где бывают названы другие задачи.
def issue(text: str) -> str | None:
    """Returns the key of the issue a PR text names."""
    text = _BLOCK.sub("", text)
    links = [number or key for number, key in _LINK.findall(text)]
    mention = _MENTION.search(text)
    return links[-1] if links else mention and mention[1]


def hidden(marker: str) -> str:
    """Returns the hidden line of a marker."""
    return f"<!-- {marker} -->"


def with_block(body: str, marker: str, text: str) -> str:
    """Returns a description where the text of a marker stands in place of its former one."""
    others = [found[0] for found in _BLOCK.finditer(body) if found[1] != marker]
    return "\n\n".join(filter(None, [_BLOCK.sub("", body).strip(), *others, f"{hidden(marker)}\n{text}\n{hidden('/' + marker)}"]))


def with_blocks_of(body: str, old: str) -> str:
    """Returns a new description with texts of markers from the old one."""
    return "\n\n".join([body, *(found[0] for found in _BLOCK.finditer(old) if hidden(found[1]) not in body)])


def place(finding: Finding) -> tuple[str, int] | None:
    """Returns the file and the line of a finding, None without a line."""
    for location in finding.get("locations", []):
        where = location["physicalLocation"]
        if line := where.get("region", {}).get("startLine"):
            return where["artifactLocation"]["uri"], line
    return None


def remark(finding: Finding) -> str:
    """Returns the text of a line comment that keeps the rule of a finding."""
    kept = {key: finding[key] for key in ("ruleId", "level") if key in finding}
    return f"{finding['message']['text']}\n\n<!-- ah-finding: {json.dumps(kept)} -->"


def finding(text: str, path: str, line: int, thread: str | None) -> ReviewFinding | None:
    """Returns the finding of a line comment, None for a comment that is not one."""
    found = _FINDING.search(text)
    if not found:
        return None
    kept: ReviewFinding = json.loads(found[1])
    if thread:
        kept["thread"] = thread
    return {**kept, "message": {"text": text[:found.start()]}, "locations": [
        {"physicalLocation": {"artifactLocation": {"uri": path}, "region": {"startLine": line}}}]}


# Скрытая строка несет замечания целиком: из текста списка их поля не восстановить.
def listed(body: str, findings: list[Finding]) -> str:
    """Returns the text of a review with findings that have no line in the diff."""
    if not findings:
        return body.strip()
    lines = []
    for item in findings:
        where = place(item)
        text = item["message"]["text"].replace("\n", "\n  ")
        lines.append(f"- {where[0]}:{where[1]} - {text}" if where else f"- {text}")
    kept = json.dumps(findings, ensure_ascii=False).replace(">", "\\u003e")   # конец комментария в тексте закрыл бы строку раньше
    return "\n\n".join(filter(None, [body.strip(), "\n".join(lines), f"<!-- ah-findings: {kept} -->"]))


def unlisted(text: str) -> tuple[str, list[ReviewFinding]]:
    """Returns the text of a review without its hidden line and the findings the line keeps."""
    found = _REST.search(text)
    return (text[:found.start()], json.loads(found[1])) if found else (text, [])


# Без находок правка была бы пустой, а новый круг пошел бы на той же голове.
def review(id_: str, verdict: Verdict, body: str, findings: list[ReviewFinding]) -> GetReviewOut:
    """Returns a review whose request for changes has at least its text as a finding."""
    if verdict == "changes" and body and not findings:
        findings = [{"ruleId": "git/review", "message": {"text": body}}]
    return {"id": id_, "verdict": verdict, "body": body, "findings": findings}


# Вид значений задает core.api.types.Slots.
def _shown(value: Any) -> str:
    if isinstance(value, list):
        return "\n".join("- " + _line(item).replace("\n", "\n  ") for item in value)
    return _line(value)


def _line(value: Any) -> str:
    if isinstance(value, Mapping):
        return "; ".join(f"{key}: {_plain(item)}" for key, item in value.items())
    return _plain(value)


def _plain(value: Any) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
