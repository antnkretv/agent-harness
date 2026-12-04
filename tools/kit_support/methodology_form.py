"""Форма payload/.harness/methodology.json на языке shape каталога: реестр managed, проверка - при сборке комплекта."""

from __future__ import annotations

from installer.catalog import manifest_defaults

RULE = manifest_defaults().RULE
ID = {"shape": "text", "pattern": "[a-z][a-z0-9-]*", "required": True}
IDS = {"shape": "texts", "pattern": ID["pattern"], "required": True}
TEXT = {"shape": "text", "required": True}
TEXTS = {"shape": "texts", "required": True}
PATH = {"shape": "text", "pattern": r"[^\s#]+(#\S+)?", "required": True}
PATHS = {"shape": "texts", "pattern": PATH["pattern"], "required": True}
COUNT = {"shape": "number", "minimum": 1, "required": True}
CHARS = {"shape": "number", "minimum": 200, "required": True}
FLAG = {"shape": "flag"}
VERDICT = {"shape": "text", "pattern": r"[^A-ZА-ЯЁ\s]+", "required": True}


def record(required: dict, optional: dict | None = None) -> dict:
    return {"shape": "object", "properties": {**{name: {**spec, "required": True} for name, spec in required.items()}, **{name: {**spec, "required": False}
                                                             for name, spec in (optional or {}).items()}}}


def choice(*values: str) -> dict:
    return {"shape": "choice", "values": list(values), "required": True}


def table(each: dict) -> dict:
    return {"shape": "object", "names": ID["pattern"], "each": each, "required": True}


def listed(item: dict, key: str) -> dict:
    return {"shape": "records", "properties": item["properties"], "key": key, "required": True}


RULE_SETTING = record({"shape": choice(*manifest_defaults().SETTING_SHAPES), "title": TEXT}, {
    "default": {"shape": "any"}, "values": TEXTS, "fields": {"shape": "object"}, "each": {"shape": "object"}, "properties": {"shape": "object"},
    "minimum": {"shape": "number"}, "pattern": TEXT})
DETOUR = record({"pipeline": ID, "into": choice("base", "production"), "resume": choice("restart", "none"), "command": TEXTS},
                {"abandon": FLAG})
VARIANT = record({}, {"prompt": PATH, "prompts": PATHS, "text": TEXT, "id": ID, "run": ID, "action": ID, "ack": ID, "detour": DETOUR})
ROLES = {"shape": "choices", "values": ["base", "production", "cut", "back"], "required": True}
STEP = record({"id": ID, "executor": choice("agent", "script", "human")}, {
    "needs": IDS, "done": IDS, "gates": IDS, "command": TEXTS, "base": FLAG, "since": FLAG,
    "workflow": choice("check", "review", "release"),
    "readiness": listed(record({"id": ID, "reader": choice("reviews", "threads", "checks")}, {"doc": PATH}), "id"),
    "handoff": record({"label": TEXT, "actor": choice("agent", "human")}), "method": choice("squash", "merge", "rebase"),
    "scope": choice("round"), "transitions": record({}, {"changes": record({"target": ID, "limit": COUNT})}),
    "prompts": table(VARIANT), "interactive": FLAG, "guard": FLAG, "merges": record({"into": ROLES}, {"from": ROLES})})
PASS = record({"id": ID, "budget": COUNT, "job": ID, "doc": PATH, "prompt": PATH, "runner": ID},
              {"threads": FLAG, "context": FLAG, "prose": record({}, {"except": PATHS})})
POLICIES = record({
    "issues": record({"doc": PATH, "priorities": {**TEXTS, "pattern": "[A-Za-z][A-Za-z0-9-]*"},
                      "types": table(record({"commit": choice(*manifest_defaults().COMMITS)}))}),
    "findings": record({"doc": PATH, "defer": {**TEXTS, "pattern": r"[^A-ZА-ЯЁ]*\S"}}),
    "size": record({"doc": PATH, "files": COUNT, "lines": COUNT, "exclude": TEXTS}),
    "postApprovalFix": record({"doc": PATH, "lines": COUNT, "build": {"shape": "texts", "minimum": 0}}),
    "authorship": record({"doc": PATH, "signatures": TEXTS}),
    "permissions": record({"deny": listed(record({"id": ID, "bash": TEXT, "prefix": {"shape": "flag", "required": True}}), "id")}),
})
METHODOLOGY = record({
    "rules": listed(record({"id": ID, "module": {**RULE["module"], "required": True}},
                           {**RULE, "settings": {"shape": "object", "names": "[a-z][A-Za-z]*", "each": RULE_SETTING}}), "id"),
    "runner": ID, "auditRunner": ID,
    "runners": table(record({}, {"effort": TEXT, "prompt": PATH, "tools": record({"allow": TEXTS, "deny": TEXTS})})),
    "entries": table(record({"kind": choice("skill", "agent"), "pipeline": ID, "workspace": choice("task", "main")}, {
        "default": FLAG, "flags": table(TEXT), "delegate": PATH, "module": RULE["module"],
        "until": {**TEXTS, "pattern": r"[a-z][a-z0-9-]*(\.[0-9]+)?(/[a-z][a-z0-9-]*)?"}})),
    "session": record({name: VARIANT for name in ("ack", "command", "handoff", "watch", "report", "delegate", "wrongCopy")}),
    "pipelines": table(IDS),
    "processes": table(record({"doc": PATH, "steps": listed(STEP, "id")}, {"audit": FLAG})),
    "review": record({
        "module": ID, "doc": PATH, "workflow": choice("review"), "commonPrompt": PATH, "verdict": PATH,
        "labels": record({name: ID for name in ("request", "failed", "managed", "local")}),
        "limits": record({"stallRounds": COUNT, "decidedChars": CHARS, "contextChars": CHARS, "bodyChars": CHARS,
                          "maps": record({"entries": COUNT, "places": COUNT, "frequent": COUNT})}),
        "prose": record({"suffixes": {**TEXTS, "pattern": r"\.[a-z0-9]+"}},
                        {"also": PATHS, "except": PATHS, "machineTextExcept": PATHS}),
        "passes": listed(PASS, "id"),
        "fallback": record({"doc": PATH, "script": PATH, "runner": ID, "prompt": PATH, "waitMinutes": COUNT,
                            "pollMinutes": COUNT, "retries": {"shape": "number", "minimum": 0, "required": True},
                            "timeoutMinutes": COUNT})}),
    "tokens": record({"verdicts": record({"approve": VERDICT, "changes": VERDICT}), "passMarkers": table(TEXT),
                      "localRound": TEXT, "statusPrefix": ID, "findingsWaiver": TEXT, "sizeReason": TEXT}),
    "policies": POLICIES,
})
