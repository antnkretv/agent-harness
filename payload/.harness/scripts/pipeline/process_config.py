from __future__ import annotations
import os
import re
from collections.abc import Mapping
from ci_common import ROOT, msg, processes
from text_templates import fill
from manifest import catalog_module, extensions, methodology, rules_by_id, setting
from agent_provider import KINDS
from review_inputs import body_chars
from review_policy import PHRASES


RUNNER_KINDS = tuple(KINDS)

BASH_RULE = re.compile(r"Bash\(([^:()]+):\*\)")

PHRASE = re.compile(r"^## ([a-z0-9-]+)[ \t]*$", re.M)


def passes() -> list[dict]:
    return methodology("review.passes")


def marker(name: str) -> str:
    return methodology("tokens.passMarkers").get(name, "")


def runners() -> dict[str, dict]:
    return methodology("runners")


def agent_prompts() -> list[dict]:
    return [{"id": name, **entry} for name, entry in runners().items() if entry.get("prompt")]


def phrase_texts(text: str) -> dict[str, str]:
    parts = PHRASE.split(text)
    return {name: body.strip() for name, body in zip(parts[1::2], parts[2::2])}


def phrases(root: str = ROOT) -> dict[str, str]:
    try:
        with open(os.path.join(root, PHRASES), encoding="utf-8") as handle:
            return phrase_texts(handle.read())
    except OSError:
        return {}


def dev_kind() -> str:
    return next(iter(extensions("agents")), "")


def ci_kind() -> str:
    return os.environ.get("AGENT_PROVIDER") or next(iter(extensions("ci-agent")), "") or dev_kind()


def runner_of(process: dict, field: str, declared: dict | None = None) -> str:
    return process.get(field) or (methodology(field) if declared is None else declared[field])


def effort(name: str) -> str:
    return runners().get(name, {}).get("effort", "")


def tools(name: str) -> dict[str, list[str]]:
    kit = runners().get(name, {}).get("tools", {})
    own = setting(name, "tools", {}) if catalog_module(name) else {}
    return {kind: list(dict.fromkeys([*kit.get(kind, []), *own.get(kind, [])])) for kind in ("allow", "deny")}


def runner_for(name: str, kind: str) -> dict:
    if kind not in RUNNER_KINDS:
        raise ValueError(msg("pipeline_runner_kind_unknown", name, repr(kind), ', '.join(RUNNER_KINDS)))
    spec = KINDS[kind]
    found = {"kind": kind, "model": spec["model"], "effort": spec["efforts"].get(effort(name), ""), "tools": tools(name)}
    if spec.get("commonPrompt"):
        found["commonPrompt"] = spec["commonPrompt"]
    return found


def selected_runner(name: str) -> dict:
    return runner_for(name, ci_kind())


def phrase(name: str) -> str:
    return phrases().get(name, "")


def process_entries() -> list[dict]:
    return [{"id": name, **entry} for name, entry in processes().items()]


def fallback(key: str):
    return methodology(f"review.fallback.{key}")


def gate_paths(step: dict) -> list[tuple[str, bool]]:
    known = rules_by_id()
    return [(known[name]["gate"], bool(known[name].get("base"))) for name in step.get("gates", [])
            if known.get(name, {}).get("gate")]


def prompt_text(entry: dict) -> str:
    parts = []
    for path in (methodology("review.commonPrompt"), entry["prompt"]):
        with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
            parts.append(handle.read().strip())
    return "\n\n".join(parts) + "\n"


def pass_values(entry: dict, change: str = "", data: str = "", decided: str = "") -> dict[str, str]:
    return {
        "ReviewType": marker(entry["id"]),
        "ReviewBase": ROOT,
        "ReviewBodyChars": str(body_chars()),
        "ChangeLink": change,
        "ReviewInput": data or phrase("input-missing"),
        "ReviewDecided": decided.strip() or phrase("decided-missing"),
    }


def session(name: str, change: str = "", data: str = "", decided: str = "") -> dict:
    entry = next((p for p in passes() if p["id"] == name), None)
    if entry is None:
        raise ValueError(msg("pipeline_no_pass", name))
    values = pass_values(entry, change, data, decided)
    try:
        prompt = prompt_text(entry)
    except OSError:
        raise ValueError(msg("pipeline_no_prompt_files", name)) from None
    runner = selected_runner(entry["runner"])
    return {
        "kind": runner["kind"],
        "model": runner["model"],
        "effort": runner["effort"],
        "prompt": fill(prompt, values),
        "context": bool(entry.get("context")),
        "context_chars": methodology("review.limits.contextChars"),
        "tools": runner["tools"],
    }


def agent_text(entry: dict, runner: dict | None = None) -> str:
    parts = []
    common = (runner or {}).get("commonPrompt", entry.get("commonPrompt"))
    for path in (entry.get("prompt", ""), common):
        if path is None:
            continue
        try:
            with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
                parts.append(handle.read().strip())
        except OSError:
            raise ValueError(msg("pipeline_no_agent_prompt", entry.get("id"), path)) from None
    return "\n\n".join(parts) + "\n"


def agent_values(entry: dict) -> dict[str, str]:
    rules = (BASH_RULE.fullmatch(item) for item in tools(entry["id"])["allow"])
    return {"BashPrefixes": ", ".join(f"`{rule.group(1)}`" for rule in rules if rule),
            "ReviewLabel": methodology("review.labels.request"),
            "ManagedLabel": methodology("review.labels.managed")}


def agent_session(name: str, values: Mapping[str, str]) -> tuple[dict, str]:
    entry = next((item for item in agent_prompts() if item["id"] == name), None)
    if not entry:
        raise ValueError(msg("pipeline_no_agent_runner", name))
    chosen = selected_runner(name)
    if not chosen["tools"]["allow"]:
        raise ValueError(msg("pipeline_agent_tools_unset", name, "allow"))
    fields = {
        "kind": chosen["kind"],
        "model": chosen["model"],
        "effort": chosen["effort"],
        "allowed_tools": ",".join(chosen["tools"]["allow"]),
        "disallowed_tools": ",".join(chosen["tools"]["deny"]),
    }
    text = agent_text(entry, chosen)
    return fields, fill(text, {**agent_values(entry), **values}, os.environ)
