"""ah-* files the enabled agents have to have."""

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from string import Template
from typing import Any

from core.api import config
from engine.api import workflows

from .rules import SHARED

_MODULE = Path(__file__).parents[1]


# Пути - от корня проекта, а если каталог агента ведет ссылкой наружу - абсолютные.
@dataclass
class Layout:
    """Files with their texts and links with the files they lead to."""

    files: dict[str, str] = field(default_factory=dict)
    links: dict[str, str] = field(default_factory=dict)

    @property
    def texts(self) -> dict[str, str]:
        """Text a reader gets at each path."""
        return {**self.files, **{path: self.files[target] for path, target in self.links.items()}}


# Агент один - файлы лежат в его каталогах. Несколько - копия одна, в .agents/, у остальных ссылки на нее.
def wanted(root: Path) -> Layout:
    """Returns the files of the enabled agents."""
    agents: list[dict[str, Any]] = [found["capabilities"]["dirs"] for found in config.extensions("agents").values()]
    skills, subagents = dict(_skills()), {file.name: _read(file) for file in sorted((_MODULE / "agents").glob("*.md"))}

    def places(dirs: dict[str, Any]) -> Iterator[tuple[str, str, str]]:
        for kind, texts in (("skills", skills), ("subagents", subagents)):
            if kind in dirs:
                yield from ((_real(root, dirs[kind] + name), f"{kind}/{name}", text) for name, text in texts.items())

    found = Layout()
    if len(agents) == 1:
        found.files = {path: text for path, _, text in places(agents[0])}
        return found
    shared = {}
    for path, name, text in places({"skills": f"{SHARED}skills/", "subagents": f"{SHARED}agents/"}):
        found.files[path], shared[name] = text, path
    for dirs in agents:
        if not dirs["readsAgentsDir"]:
            # Каталог агента сам бывает ссылкой на .agents/.
            found.links |= {path: shared[name] for path, name, _ in places(dirs) if path != shared[name]}
    return found


def _skills() -> Iterator[tuple[str, str]]:
    """Returns the skill of the registry and the launch skill of every workflow."""
    yield "ah-registry/SKILL.md", _read(_MODULE / "skills" / "ah-registry" / "SKILL.md")
    launch = Template(_read(_MODULE / "skills" / "ah-workflow" / "SKILL.md"))
    for workflow, declared in workflows.declared().items():
        name = f"ah-{declared.get('alias', workflow)}"
        about = ": ".join(filter(None, (f"Workflow {workflow}", declared.get("description"))))
        yield f"{name}/SKILL.md", launch.substitute(Name=name, Workflow=workflow, Description=json.dumps(about, ensure_ascii=False))


def _read(file: Path) -> str:
    return file.read_text(encoding="utf-8")


def _real(root: Path, path: str) -> str:
    """Returns a path without links among its directories."""
    place = root / path
    real = place.parent.resolve() / place.name
    return (real.relative_to(root) if real.is_relative_to(root) else real).as_posix()
