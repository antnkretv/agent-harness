from __future__ import annotations

import re

import forge
from authorship import signatures, signed
from commit_text import BODY_WORDS, HEADER_CHARS, body_words, header_fault
from commit_text import foreign as commit_foreign
from markdown_text import foreign
from manifest import get, methodology, policy, rules_by_id, setting
from platform_messages import msg
from template_files import ISSUE_TITLE, read, title_match
from text_data import altered, marked, rendered

TEXT_FIELDS = ("body", "title", "message", "commit_message", "description")
BODY_FIELDS = ("body", "description")
COMMIT_FIELDS = ("message", "commit_message")

WORD_CAPS = {"comment": 200, "commit": BODY_WORDS}
REPORT_FORMS = ("forms/simplify", "forms/self-check")


def words(field: str, text: str) -> int:
    return body_words(text, title=field == "message") if field in COMMIT_FIELDS else len(text.split())


def word_cap(tools, action: str, field: str) -> int | None:
    if field in COMMIT_FIELDS:
        return WORD_CAPS["commit"]
    if field in ("body", "description") and action in tools.comments:
        return WORD_CAPS["comment"]
    return None


TARGET, LATER = re.compile(r"\bв\s+(?:ветк[уи]\s+(?:релиза|хотфикса)|release/|hotfix/)"), re.compile(r"\b(?:позже|потом|следующ)")


def defer_phrases() -> tuple[str, ...]:
    return tuple(phrase.lower() for phrase in policy("findings.defer"))


def waiver() -> str:
    return methodology("tokens.findingsWaiver")


def own_text(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"`[^`]*`", " ", text)
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(">"))


def deferrals(text: str) -> list[str]:
    phrases, mark = defer_phrases(), waiver()
    if re.search(rf"^\s*{re.escape(mark)}\s*\S", text, re.I | re.M):
        return []
    sentences = re.split(r"[.!?]+(?=\s|$)|\n+", own_text(text).lower())
    return [phrase for phrase in phrases
            if any(phrase in sentence and not (TARGET.search(sentence) and not LATER.search(sentence)) for sentence in sentences)]


def defer_checked() -> bool:
    return setting("agents", "findings") == "same-pr" and "off" not in rules_by_id().get("findings-in-pr", {})


def quoted(text: str) -> str:
    heads = {read(name).splitlines()[0].strip() for name in REPORT_FORMS}
    kept, skipped = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            skipped = line.strip() in heads
        if not skipped:
            kept.append(line)
    return "\n".join(kept)


def deferral(field: str, text: str) -> str:
    found = deferrals(quoted(text) if field in BODY_FIELDS else text)
    return msg("textlint_deferred", field, ', '.join(found)) if found else ""


def defer_note() -> str:
    return msg("textlint_defer_note", f" ({methodology('policies.findings.doc')})", waiver())


def verdict(text: str) -> bool:
    return marked(text, "review/verdict").get("ReviewMode", "").startswith(methodology("tokens.localRound"))


def title_faults(title: str) -> list[str]:
    if "\n" in title.strip():
        return [msg("textlint_title_lines")]
    title = forge.merged_title(title.strip())
    fault = header_fault(title)
    if fault == "format":
        return [msg("textlint_title", title, "commit/title")]
    if fault.startswith("long "):
        return [msg("textlint_title_long", fault[len("long "):], HEADER_CHARS)]
    return []


def foreign_field(field: str, text: str) -> bool:
    if field not in COMMIT_FIELDS and field != "title":
        return foreign(text)
    header = text.strip().splitlines()[0] if text.strip() else ""
    return header_fault(header) != "exempt" and commit_foreign(text)


def project_name() -> str:
    return get("project.name", msg("textlint_repo_fallback"))


def evaluate(payload: dict) -> str | None:
    tool = payload.get("tool_name", "")
    tools = forge.tools
    if tools is None or not tool.startswith(tools.prefix):
        return None

    tool_input = payload.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        return None

    chunks = []
    for field in TEXT_FIELDS:
        value = tool_input.get(field)
        if isinstance(value, str) and value.strip():
            chunks.append((field, value))
    merge = tools.merge if tools.merge and tool[len(tools.prefix):] == tools.merge.action else None
    number = tool_input.get(merge.number) if merge else None
    if merge and (merge.method and tool_input.get(merge.method) == merge.no_commit
                  or tools.foreign(tool_input, forge.repo())):
        number = None
    url = forge.change_url(number) if number else ""
    trailer = "PR: " + url if url else ""
    absent = [] if not trailer or str(tool_input.get(merge.body) or "").strip() else [
        msg("textlint_change_trailer", merge.body, trailer, number)]
    action = tool[len(tools.prefix):]
    if action in tools.opens and not any(field in BODY_FIELDS for field, _ in chunks):
        absent.append(msg("textlint_change_body", "/".join(BODY_FIELDS)))
    if not chunks and not absent:
        return None

    checks_defer = action not in tools.documents and defer_checked()
    style: list[str] = []
    defer: list[str] = []
    unsigned: list[str] = absent
    marks = [] if "off" in rules_by_id().get("agent-signature", {}) else signatures()
    capped = payload.get("capped", True)
    for field, text in chunks:
        reviewed = field == "body" and action in tools.comments and verdict(text)
        cap = word_cap(tools, action, field) if capped and not reviewed else None
        count = words(field, text) if cap is not None else 0
        if cap is not None and count > cap:
            style.append(msg("textlint_words_over", field, count, cap))
        if marks and field == "body" and action in tools.comments and not signed(text, marks):
            unsigned.append(msg("textlint_unsigned", field, marks[0]))
        if field in BODY_FIELDS and not rendered(text):
            unsigned.append(msg("textlint_unmarked", field))
        if field == "title" and action in tools.changes:
            unsigned.extend(title_faults(text))
        elif field == "title" and action in tools.documents and not title_match(ISSUE_TITLE, text.strip()):
            unsigned.append(msg("textlint_title", text.strip(), "issue/title"))
        if foreign_field(field, text):
            unsigned.append(msg("textlint_language", field))
        if template := altered(text):
            unsigned.append(msg("textlint_altered", field, template))
        if trailer and field == merge.body and trailer not in text.splitlines():
            unsigned.append(msg("textlint_change_trailer", field, trailer, number))
        if checks_defer and not reviewed and (found := deferral(field, text)):
            defer.append(found)

    if not style and not defer and not unsigned:
        return None

    reason = msg("textlint_failed", project_name()) + "\n" + "\n".join(defer + unsigned + style)
    if defer:
        reason += "\n\n" + defer_note()
    return reason


def refusal(body: str, document: bool = False, change: bool = False, title: str = "", capped: bool = True,
            edit: bool = False) -> str | None:
    tools = forge.tools
    if tools is None:
        return None
    action = tools.changes[-1] if edit and tools.changes else (tools.opens or ("open_change",))[0] if change else (tools.documents if document and tools.documents else tools.comments)[0]
    return evaluate({"tool_name": tools.prefix + action, "tool_input": {"body": body, **({"title": title} if title else {})},
                   "capped": capped})
