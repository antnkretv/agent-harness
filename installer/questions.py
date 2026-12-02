from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from .catalog import (
    WINDOWS_PATH,
    check_problem,
    full_check,
    setting_problems,
)
from .resources import NONE, OFF, ON, Refusal, msg


class Pending(Exception):
    def __init__(self, question: "Question"):
        super().__init__(question.id)
        self.question = question


MISSING = object()


@dataclass
class Question:
    id: str
    kind: str
    text: str
    options: list = field(default_factory=list)
    default: object = None
    parse: object = None


def value_text(value) -> str:
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return ", ".join(value)
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return "" if value is None else str(value)


def option(value: str, label: str) -> dict:
    return {"value": value, "label": label}


def listed(raw) -> list:
    if isinstance(raw, list):
        return raw
    text = str(raw).strip()
    if text.startswith("["):
        value = json_value(text)
        if not isinstance(value, list):
            raise ValueError(msg("answer_list", text))
        return value
    return [part.strip() for part in text.split(",") if part.strip()]


def object_parser(raw) -> dict:
    value = json_value(raw) if isinstance(raw, str) else raw
    if not isinstance(value, dict):
        raise ValueError(msg("answer_mapping"))
    return value


def json_value(text: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(msg("answer_json", error)) from None


def one_of(values: list[str]):
    def parse(raw):
        if isinstance(raw, list) and len(raw) == 1:
            raw = raw[0]
        if raw not in values:
            raise ValueError(msg("answer_not_option", raw, ", ".join(values)))
        return raw
    return parse


def matching(pattern: str):
    def parse(raw):
        text = str(raw).strip()
        if not re.fullmatch(pattern, text):
            raise ValueError(msg("answer_pattern", text, pattern))
        return text
    return parse


def present(raw) -> str:
    text = str(raw).strip()
    if not text:
        raise ValueError(msg("answer_empty"))
    return text


def optional_text(raw) -> str:
    return str(raw).strip()


PACKED = "packed"
EMPTY = ([], {})


class Session:

    def __init__(self, catalog: dict, root: Path | None, answers: dict, incoming=(), reopened: dict | None = None,
                 inferring: bool = False, settled: bool = False):
        self.catalog, self.root, self.answers = catalog, root, answers
        self.incoming, self.inferring, self.settled = set(incoming), inferring, settled
        self.asked: set[str] = set()
        self.reopened = reopened if reopened is not None else {}
        self.seen: set[str] = set()
        self.decided: dict = {}

    def stored(self, key: str, parse):
        entry = self.answers.get(key)
        if entry is None:
            return MISSING
        try:
            value = parse(entry["raw"] if "raw" in entry else entry["value"])
        except ValueError as error:
            if key in self.incoming:
                raise Refusal(msg("configure_bad_answer", key, error)) from None
            del self.answers[key]
            return MISSING
        self.answers[key] = {"value": value, "by": entry["by"]}
        return value

    def fit(self, question: Question, raw):
        if question.kind != "multi" or not question.options or not isinstance(raw, list):
            return raw
        values = [entry["value"] for entry in question.options]
        kept = [item for item in raw if item in values]
        return kept or ([NONE] if NONE in values and raw else raw)

    def ask(self, question: Question, inferred=None):
        self.seen.add(question.id)
        self.asked.add(question.id)
        if question.id in self.reopened:
            try:
                question.default = question.parse(self.fit(question, self.reopened[question.id]))
            except ValueError:
                pass
            if not self.settled:
                raise Pending(question)
            self.answers[question.id] = {"value": question.default, "by": "owner"}
            del self.reopened[question.id]
        entry = self.answers.get(question.id)
        if entry is not None and "value" in entry and question.id not in self.incoming:
            entry["value"] = self.fit(question, entry["value"])
        value = self.stored(question.id, question.parse)
        if value is not MISSING:
            return value
        if inferred is not None:
            try:
                value = question.parse(self.fit(question, inferred))
            except ValueError:
                value = MISSING
            if value is not MISSING and self.inferring:
                self.answers[question.id] = {"value": value, "by": "owner"}
                return value
            if value is not MISSING:
                question.default = value
        default = parsed_default(question)
        if not self.settled or default is None:
            raise Pending(question)
        self.answers[question.id] = {"value": default, "by": "default"}
        return default

    def value(self, key: str, parse, default, decision: bool = True):
        self.seen.add(key)
        entry = self.answers.get(key)
        value = MISSING if entry is None or entry.get("by") == "default" and key not in self.asked else self.stored(key, parse)
        if value is MISSING:
            if default is not MISSING:
                self.answers[key] = {"value": default, "by": "default"}
                if decision:
                    self.decided[key] = default
            return default
        if decision:
            self.decided[key] = value
        return value

    def pick(self, key: str, value) -> None:
        self.seen.add(key)
        self.answers[key] = {"value": value, "by": "owner"}


def parsed_default(question: Question):
    try:
        return None if question.default is None else question.parse(question.default)
    except ValueError:
        return None


def docs_list(raw) -> list[str]:
    value = listed(raw)
    if not all(isinstance(item, str) and item.strip() for item in value):
        raise ValueError(msg("answer_docs_list"))
    converted = [item for item in value if WINDOWS_PATH.match(item.strip())]
    if converted:
        raise ValueError(msg("answer_windows_path", converted[0]))
    return [item.strip() for item in value]


def module_parser(values: list[str], low: int, high: int | None, multi: bool):
    def parse(raw):
        picked = listed(raw) if multi else [one_of(values)(raw)]
        unknown = [value for value in picked if value not in values]
        if unknown or not picked:
            raise ValueError(msg("answer_not_option", ", ".join(map(str, unknown)) or "-", ", ".join(values)))
        special = [value for value in picked if value in (OFF, NONE, ON)]
        if special and len(picked) > 1:
            raise ValueError(msg("answer_alone", special[0]))
        if not special and (len(picked) < low or high is not None and len(picked) > high):
            raise ValueError(msg("answer_count", len(picked), low, "-" if high is None else high))
        ordered = [value for value in values if value in picked]
        return ordered if multi else ordered[0]
    return parse


class ChoiceGroup(NamedTuple):
    id: str
    slot: str | None
    bounds: dict
    members: list[str]
    multi: bool


def choice_groups(name: str, spec: dict):
    groups = list(spec["slots"].items()) if "slots" in spec else [(None, spec.get("select", {"max": 0}))]
    for index, (slot, bounds) in enumerate(groups):
        members = [extension for extension, meta in spec.get("extensions", {}).items()
                   if slot is None or meta.get("slot") == slot]
        high = bounds.get("max")
        yield ChoiceGroup(f"modules.{name}" if index == 0 else f"modules.{name}:{slot}", slot, bounds, members,
                          high is None or high > 1)


def setting_parser(where: str, key: str, meta: dict):
    def parse(raw):
        value = raw
        if isinstance(raw, str):
            text = raw.strip()
            referenced = set(meta.get("sources", ["literal"])) - {"literal"}
            if text.startswith("{") and (referenced or meta["shape"] == "object"):
                value = json_value(text)
            elif meta["shape"] in ("texts", "choices"):
                value = listed(text)
            elif meta["shape"] in ("records", "object"):
                value = json_value(text or "null")
            elif meta["shape"] == "flag":
                value = {"true": True, "false": False}.get(text.lower(), text)
            else:
                value = text
        if value == "" and meta["shape"] == "text" and not meta.get("required"):
            return value
        problems = setting_problems(where, {key: meta}, {key: value})
        if problems:
            raise ValueError(problems[0])
        return value
    return parse


def rules(*parts: str) -> str:
    return "; ".join(part for part in parts if part)


def app_check(stack: str, scripts: dict | None = None):
    def parse(raw) -> str:
        text = present(raw)
        if not full_check(text):
            raise ValueError(msg("answer_check"))
        problem = check_problem(stack, text, scripts)
        if problem:
            raise ValueError(problem)
        return text
    return parse


def choice_answers(name: str, spec: dict, chosen: list[str]) -> dict:
    found = {}
    for group in choice_groups(name, spec):
        value = [extension for extension in chosen if group.slot is None or extension in group.members] \
            or [NONE if group.members else ON]
        found[group.id] = value if group.multi else value[0]
    return found
