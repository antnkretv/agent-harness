from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from installer.resources import payload_module

from .context import KIT, msg

KIT_CODE = Path(".harness/kit")
PROMPT_NAME = re.compile(r"""["']([a-z][\w-]*/[\w-]+)["']""")
PROMPT_ROOTS = ("/.harness/kit/prompts/", "/.harness/prompts/")
PROMPT_LINK = re.compile(r"\]\(([^)#\s]+\.md)")
TEMPLATES = KIT / "payload/.harness/templates"
VARIABLE = payload_module("template_files", ".harness/lib/template_files.py").VARIABLE
SOURCES = ("import sys; sys.path.insert(0, '.harness/kit/scripts'); import json, script_paths, process_validation; "
           "print(json.dumps(process_validation.prompt_sources()))")


def uncalled_prompts(project: Path, run) -> list[str]:
    done = run([sys.executable, "-c", SOURCES], project)
    if done.returncode:
        return [msg("kit_prompt_sources", (done.stderr or done.stdout).strip()[-400:])]
    root, folder = project.resolve(), (project / KIT_CODE / "prompts").resolve()
    named = {(root / path).resolve() for path in json.loads(done.stdout)}
    for code in (project / KIT_CODE).rglob("*.py"):
        named |= {(folder / f"{name}.md").resolve() for name in PROMPT_NAME.findall(code.read_text(encoding="utf-8"))}
    pending = [path for path in named if path.is_relative_to(folder) and path.is_file()]
    while pending:
        current = pending.pop()
        for link in PROMPT_LINK.findall(current.read_text(encoding="utf-8")):
            target = (current.parent / link).resolve()
            if target.is_relative_to(folder) and target not in named and target.is_file():
                named.add(target)
                pending.append(target)
    return [msg("kit_prompt_uncalled", path.relative_to(folder).as_posix())
            for path in sorted(folder.rglob("*.md")) if path.resolve() not in named]


def override_problems() -> list[str]:
    overrides = json.loads((TEMPLATES / "variables.json").read_text(encoding="utf-8")).get("overrides", {})
    return [msg("kit_template_override_variable", template, name)
            for template, given in overrides.items()
            for name in VARIABLE.findall((TEMPLATES / f"{template}.md").read_text(encoding="utf-8")) if name not in given]


def prompt_coverage(kit_folder: Path, trace: Path) -> list[str]:
    harness = kit_folder / "payload/.harness"
    folder = harness / "prompts"
    processes = json.loads((harness / "methodology.json").read_text(encoding="utf-8"))["processes"]
    agent_docs = {f"steps/{name}/{step['id']}.md" for name, process in processes.items() for step in process["steps"]}
    lines = trace.read_text(encoding="utf-8").replace("\\", "/").splitlines() if trace.exists() else []
    loaded = {line.partition(marker)[2] for line in lines for marker in PROMPT_ROOTS if marker in line}
    prompts = {path.relative_to(folder).as_posix() for path in folder.rglob("*.md")} - agent_docs
    missed = sorted(prompts - loaded)
    return [msg("kit_prompt_coverage", len(prompts) - len(missed), len(prompts), len(agent_docs)),
            *(msg("kit_prompt_unloaded", path) for path in missed)]
