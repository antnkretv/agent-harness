"""Project rules and skills are in a directory the selected agents read."""

import json
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

from core.api import Finding, config

from ..gates.result import finding
from ..layout import project, rules
from ..messages import msg

_BUILT_IN = Path(__file__).parents[1] / "extensions"


# Одно имя в двух каталогах - одно правило: копия или ссылка для другого агента.
def check() -> Iterator[Finding]:
    """Names files no enabled agent reads."""
    enabled = config.extensions("agents").values()
    known = [*enabled, *(json.loads(file.read_text(encoding="utf-8")) for file in sorted(_BUILT_IN.glob("*/extension.json")))]
    dirs, formats = ([agent.get("capabilities", {}).get(name, {}) for agent in known] for name in ("dirs", "formats"))
    roots = sorted({rules.SHARED, *(found["native"] for found in dirs if "native" in found)})
    masks = [f"{root}rules/**/{found['rule']['file']}" for root in roots for found in formats if "rule" in found]
    masks += [f"{root}skills/*/{found['skill']['file']}" for root in roots for found in formats if "skill" in found]
    # Каталог агента бывает ссылкой на общий, а git за ссылку не заходит.
    top = project.workdir()
    linked = (path.relative_to(top).as_posix() for mask in rules.masks(enabled) for path in top.glob(mask))
    names = {_name(path) for path in (*rules.of_project(rules.masks(enabled)), *linked)}
    places = sorted({mask.rpartition("rules/")[0] or mask.partition("skills/")[0] for mask in rules.masks(enabled)})
    for path in rules.of_project(masks):
        if _name(path) not in names:
            yield finding("agents/rules-unreachable", msg("rule_unreachable", ", ".join(places)), path)


def _name(path: str) -> str:
    """Returns the kind of a file and its path in the directory of the kind without the format."""
    kind = "rules" if "rules" in PurePosixPath(path).parts[:2] else "skills"
    return kind + PurePosixPath(path.partition(f"{kind}/")[2]).with_suffix("").as_posix()
