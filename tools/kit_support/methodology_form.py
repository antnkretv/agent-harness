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
MODULE = {"shape": "text", "pattern": ID["pattern"] + "(/[a-z0-9-]+)?"}


def record(required: dict, optional: dict | None = None) -> dict:
    return {"shape": "object", "properties": {**{name: {**spec, "required": True} for name, spec in required.items()}, **{name: {**spec, "required": False}
                                                             for name, spec in (optional or {}).items()}}}


def choice(*values: str) -> dict:
    return {"shape": "choice", "values": list(values), "required": True}


def table(each: dict) -> dict:
    return {"shape": "object", "names": ID["pattern"], "each": each, "required": True}


def listed(item: dict, key: str) -> dict:
    return {"shape": "records", "properties": item["properties"], "key": key, "required": True}


DETOUR = record({"pipeline": ID, "into": choice("base", "production", "cut"), "resume": choice("restart", "none"), "command": TEXTS},
                {"abandon": FLAG})
VARIANT = record({}, {"prompt": PATH, "id": ID, "run": ID, "action": ID, "ack": ID, "detour": DETOUR, "shared": FLAG, "edits": FLAG})
SESSION = record({}, {"id": ID, "run": ID, "action": ID})
ROLES = {"shape": "choices", "values": ["base", "production", "cut", "hotfix", "back"], "required": True}
STEP = record({"id": ID, "executor": choice("agent", "script", "human")}, {
    "needs": IDS, "done": IDS, "gates": IDS, "command": TEXTS, "angles": TEXTS, "clear": TEXT, "base": FLAG, "since": FLAG,
    "workflow": choice("check", "review", "release"),
    "readiness": listed(record({"id": ID, "reader": choice("reviews", "threads", "checks")}, {"doc": PATH}), "id"),
    "handoff": record({"label": TEXT, "actor": choice("agent", "human")}),
    "transitions": record({}, {"changes": record({"target": ID})}),
    "prompts": table(VARIANT), "interactive": FLAG, "guard": FLAG, "merges": record({"into": ROLES}, {"from": ROLES})})
PASS = record({"id": ID, "budget": COUNT, "job": ID, "runner": ID},
              {"threads": FLAG, "context": FLAG, "prose": record({}, {"except": PATHS})})
POLICIES = record({
    "findings": record({"doc": PATH, "defer": {**TEXTS, "pattern": r"[^A-ZА-ЯЁ]*\S"}}),
    "authorship": record({"doc": PATH, "signatures": TEXTS}),
    "permissions": record({"deny": listed(record({"id": ID, "bash": TEXT, "prefix": {"shape": "flag", "required": True}}), "id")}),
})
METHODOLOGY = record({
    "rules": listed(record({"id": ID},
                           {**RULE, "settings": {"shape": "object", "names": "[a-z][A-Za-z]*", "each": {"shape": "object"}}}), "id"),
    "checks": listed(record({"id": ID, "doc": RULE["doc"], "gate": TEXT}, {"base": FLAG, "copies": RULE["copies"]}), "id"),
    "runner": ID, "auditRunner": ID,
    "runners": table(record({}, {"effort": TEXT, "prompt": PATH, "tools": record({"allow": TEXTS, "deny": TEXTS})})),
    "entries": table(record({"kind": choice("skill", "agent"), "pipeline": ID, "workspace": choice("task", "main")}, {
        "default": FLAG, "flags": table(TEXT), "delegate": PATH, "module": MODULE,
        "until": {**TEXTS, "pattern": r"[a-z][a-z0-9-]*(\.[0-9]+)?(/[a-z][a-z0-9-]*)?"}})),
    "session": record({name: SESSION for name in ("ack", "command", "handoff", "watch", "report", "delegate", "wrong-copy", "commit", "release-wait")}),
    "tasks": record({"root": PATH, "paths": record({name: PATH for name in ("tree", "session", "review")})}),
    "mergeMethods": {"shape": "records", "properties": {"into": ROLES, "from": {**ROLES, "required": False},
                                                        "method": choice("squash", "merge", "rebase")}, "required": True},
    "pipelines": table(IDS),
    "processes": table(record({"doc": PATH, "steps": listed(STEP, "id")}, {"audit": FLAG, "angles": TEXTS})),
    "review": record({
        "module": MODULE, "doc": PATH, "workflow": choice("review"), "verdict": PATH,
        "labels": record({name: ID for name in ("request", "failed", "managed", "local")}),
        "limits": record({"stallRounds": COUNT, "decidedChars": CHARS, "contextChars": CHARS, "bodyChars": CHARS,
                          "maps": record({"entries": COUNT, "places": COUNT, "frequent": COUNT})}),
        "prose": record({"suffixes": {**TEXTS, "pattern": r"\.[a-z0-9]+"}},
                        {"except": PATHS}),
        "passes": listed(PASS, "id"),
        "fallback": record({"doc": PATH, "script": PATH, "waitMinutes": COUNT, "pollMinutes": COUNT,
                            "retries": {"shape": "number", "minimum": 0, "required": True}})}),
    "tokens": record({"verdicts": record({"approve": VERDICT, "changes": VERDICT}), "passMarkers": table(TEXT),
                      "localRound": TEXT, "statusPrefix": ID, "findingsWaiver": TEXT, "sizeReason": TEXT,
                      "report": record({name: TEXT for name in ("change", "finding", "none", "kept", "reverted", "fixed", "rejected")})}),
    "policies": POLICIES,
})
