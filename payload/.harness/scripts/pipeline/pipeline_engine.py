from __future__ import annotations

from collections.abc import Callable, Iterable

from ci_common import msg, processes
from manifest import methodology, rules_by_id
import pipeline_facts
from pipeline_state import Blocked
import text_templates

READERS = ("reviews", "threads", "checks")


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


def variant_spec(value: dict) -> dict:
    spec = dict(value)
    if "prompt" in spec:
        spec["prompts"] = [spec.pop("prompt")]
    return spec


def variant(step: dict, name: str) -> dict:
    declared = step.get("prompts", {})
    if name in declared:
        return variant_spec(declared[name])
    return session(name)


def render(spec: dict, values: dict) -> str:
    return "\n".join(text_templates.prompt_file(path, values) for path in spec["prompts"])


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


def judged(found: list[dict]) -> list[tuple[dict, dict]]:
    return [(stage, step) for stage, step in pairs(found) if any(fact.verdict for fact in pipeline_facts.facts(step))]


def require_readers(ready: dict, reviewed: bool) -> None:
    required = set(READERS) if reviewed else {"checks"}
    mismatch = {item["reader"] for item in ready.get("readiness", [])} ^ required
    if mismatch:
        raise Blocked(msg("runtime_unsupported_audit_composition") + ": " + ", ".join(sorted(map(str, mismatch))))


def audit_processes(composition: list[str], processes: dict, rules: dict | None = None) -> tuple[str, ...]:
    rules = rules_by_id() if rules is None else rules
    found = stage_list(composition, processes)
    audited = list(dict.fromkeys(stage["process"] for stage in found if processes.get(stage["process"], {}).get("audit")))
    verdicts = judged(found)
    needs = set(verdicts[0][1].get("needs", [])) if len(verdicts) == 1 else set()
    draft = next(((stage, step) for stage, step in pairs(found) if needs & set(step.get("done", []))), None)
    ready = readiness_step(found)
    if len(verdicts) != 1 or not audited or not draft:
        raise Blocked(msg("runtime_unsupported_audit_composition"))
    gates = {rule["gate"] for rule in rules.values() if str(rule.get("gate", "")).endswith(".py")}
    for name in [*audited, draft[0]["process"]]:
        definition = processes.get(name, {})
        if not definition.get("steps"):
            raise Blocked(msg("runtime_missing_process_definition") + name)
        for step in definition["steps"]:
            command = step.get("command") or []
            script = step["executor"] == "script" and bool(command)
            named = [rules[gate]["gate"] for gate in step.get("gates", []) if rules.get(gate, {}).get("gate")]
            if (step["executor"] != "agent" and not script or any(gate not in gates for gate in named)
                    or script and (command[:1] != ["python3"] or len(command) < 2 or command[1] not in gates)):
                raise Blocked(msg("runtime_unsupported_audit_composition") + ": " + name + "/" + step["id"])
    if len(processes[draft[0]["process"]]["steps"]) != 1:
        raise Blocked(msg("runtime_unsupported_audit_composition") + ": " + draft[0]["process"])
    first = ready and processes[ready[0]["process"]]["steps"][0] is ready[1]
    if not ready or not first or ready[1].get("gates") or ready[1]["executor"] != "agent":
        raise Blocked(msg("runtime_unsupported_audit_composition") + ": " + (key(*ready) if ready else "-"))
    require_readers(ready[1], True)
    return tuple(audited)
