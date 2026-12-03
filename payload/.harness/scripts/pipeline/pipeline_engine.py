from __future__ import annotations

from collections.abc import Callable, Iterable

from ci_common import msg, processes
from manifest import methodology
from pipeline_state import Blocked
import text_templates


def entries() -> dict[str, dict]:
    return methodology("entries")


def skills() -> dict[str, dict]:
    return {name: entry for name, entry in entries().items() if "flags" in entry}


def skill_of(pipeline: str) -> str:
    return next((name for name, entry in skills().items() if entry["pipeline"] == pipeline), "")


def entry_of(pipeline: str) -> dict:
    return skills().get(skill_of(pipeline), {})


def entry_pipelines() -> tuple[str, ...]:
    return tuple(dict.fromkeys(entry["pipeline"] for entry in skills().values()))


def stops(pipeline: str) -> list[str]:
    return next((entry["until"] for entry in entries().values() if entry["pipeline"] == pipeline and entry.get("until")),
                [])


def session(name: str) -> dict:
    return variant_spec(methodology(f"session.{name}"))


def stage_list(names: list[str], declared: dict) -> list[dict]:
    found, seen = [], {}
    for name in names:
        if name not in declared:
            raise Blocked(msg("runtime_missing_process_definition") + name)
        seen[name] = seen.get(name, 0) + 1
        process = declared[name]
        transitions = {state: dict(transition) for step in process["steps"]
                       for state, transition in step.get("transitions", {}).items()}
        found.append({"id": name if seen[name] == 1 else f"{name}.{seen[name]}", "process": name,
                      "requires": [found[-1]["id"]] if found else [], "transitions": transitions,
                      "definition": process})
    return found


def stages(pipeline: str) -> list[dict]:
    names = methodology("pipelines").get(pipeline)
    if not names:
        raise Blocked(msg("runtime_unknown_or_empty_pipeline") + pipeline)
    return stage_list(names, processes())


def stop_ids(found: list[dict]) -> set[str]:
    ids = {stage["id"] for stage in found}
    for stage in found:
        for step in stage["definition"]["steps"]:
            ids.update((step["id"], f"{stage['id']}/{step['id']}"))
    return ids


def key(stage: dict, step: dict) -> str:
    return stage["process"] + "/" + step["id"]


def pairs(found: list[dict]) -> list[tuple[dict, dict]]:
    seen: set[str] = set()
    result = []
    for stage in found:
        for step in stage["definition"]["steps"]:
            if key(stage, step) not in seen:
                seen.add(key(stage, step))
                result.append((stage, step))
    return result


def walk(found: Iterable[tuple[dict, dict]], visit: Callable[[dict, dict], object]):
    for stage, step in found:
        answer = visit(stage, step)
        if answer is not None:
            return answer
    return None


def variant_spec(value) -> dict:
    if isinstance(value, str):
        return {"prompt": [value]}
    if isinstance(value, list):
        return {"prompt": list(value)}
    return {**value, "prompt": [value["prompt"]]}


def variant(step: dict, name: str) -> dict:
    declared = step.get("prompts", {})
    if name in declared:
        return variant_spec(declared[name])
    return session(name)


def render(spec: dict, values: dict) -> str:
    return "\n".join(text_templates.prompt_file(path, values) for path in spec["prompt"])


def declared(pipeline: str) -> list[tuple[dict, dict, str, dict]]:
    found, pending, seen = [], [pipeline], set()
    while pending:
        name = pending.pop(0)
        if name in seen:
            continue
        seen.add(name)
        for stage, step in pairs(stages(name)):
            for label, value in step.get("prompts", {}).items():
                spec = variant_spec(value)
                found.append((stage, step, label, spec))
                if spec.get("detour"):
                    pending.append(spec["detour"]["pipeline"])
    return found


def transition(pipeline: str, state: str = "changes") -> dict:
    return next((stage["transitions"][state] for stage in stages(pipeline) if state in stage["transitions"]), {})


def readiness_step(found: list[dict]) -> tuple[dict, dict] | None:
    return next(((stage, step) for stage, step in pairs(found) if step.get("readiness")), None)
