"""Gate stack.node/architecture: ESLint keeps imports inside the layers of an app."""

import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from core.api import Finding, GateResult, process
from core.api.gates import NOT_STARTED
from core.api.types import ApiError, GateInput

from ..messages import msg
from ..repo.files import SOURCES, apps, listed, root, within
from ..tools import eslint
from .result import finding, result

_SNIPPET = Path(__file__).parents[2] / "snippets" / "eslint-boundaries.js"
_SETTING, _RULE = "ah/layer-boundaries", "no-restricted-imports"


def gate(input: GateInput) -> GateResult:
    return result(input["gate"], (finding(input["gate"], problem, path) for app in apps()
                                  for path, problem in (*_layers(app["dir"]), *_command(app))))


# Правило могла заменить запись конфига ниже, поэтому сверяется собранный конфиг, а не его текст.
def _layers(directory: str) -> Iterator[tuple[str, str]]:
    """Checks that rules of the layers are in force."""
    program, config = eslint.program(directory), eslint.config(directory)
    if program is None or config is None:
        raise ApiError(msg("node_no_eslint", directory))
    probes = (_printed(program, directory, f"ah-probe.{suffix}") for suffix in ("ts", "js"))
    layers: dict[str, list[Any]] = next(filter(None, (probe.get("settings", {}).get(_SETTING) for probe in probes)), {})
    if not layers:
        yield config, msg("node_no_layers", _SNIPPET)
    for layer, patterns in layers.items():
        if not listed(within(directory, f"{layer}/**/*{SOURCES}")):
            yield config, msg("node_layer_empty", layer)
        elif not _holds(_printed(program, directory, f"{layer}/ah-probe.ts").get("rules", {}).get(_RULE), patterns):
            yield config, msg("node_layer_weakened", layer)


def _command(app: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """Runs the command of the project."""
    if not app.get("architecture"):
        return
    done = process.run(app["architecture"], cwd=str(root() / app["dir"]))
    output = done["output"].strip()[-2000:]
    if done["exitCode"] in NOT_STARTED:
        raise ApiError(output)
    if done["exitCode"]:
        yield app["dir"], msg("node_architecture_failed", app["architecture"], done["exitCode"], output)


# Для файла, который конфиг не охватывает, ESLint печатает undefined: в проекте без TypeScript это любой .ts.
def _printed(program: Path, directory: str, file: str) -> dict[str, Any]:
    """Returns the config of ESLint for a file, which does not have to exist, nothing for a file out of its scope."""
    output = eslint.run(program, directory, "--print-config", file)["output"]
    if output.strip() == "undefined":
        return {}
    try:
        found = json.loads(output[output.index("{"):output.rindex("}") + 1])
    except ValueError:
        raise ApiError(msg("node_no_config", file, output.strip()[-2000:])) from None
    return found if isinstance(found, dict) else {}


def _holds(rule: Any, patterns: list[Any]) -> bool:
    """Tells whether a rule is an error that forbids all patterns of a layer."""
    if not isinstance(rule, list) or rule[0] not in (2, "error"):
        return False
    given = [pattern for option in rule[1:] if isinstance(option, dict) for pattern in option.get("patterns", [])]
    return all(pattern in given for pattern in patterns)
