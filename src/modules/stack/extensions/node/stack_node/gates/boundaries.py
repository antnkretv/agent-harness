"""Gate stack.node/architecture: ESLint keeps imports inside the layers of an app."""

from collections.abc import Iterator, Mapping
from pathlib import Path, PurePosixPath
from typing import Any

from core.api import Finding, GateResult, process
from core.api.gates import NOT_STARTED
from core.api.types import ApiError, GateInput

from ..messages import msg, tail
from ..repo.files import SOURCES, apps, folder, listed, root, within
from ..tools import eslint
from .result import finding, result

_SNIPPET = Path(__file__).parents[2] / "snippets" / "eslint-boundaries.js"


def gate(input: GateInput) -> GateResult:
    return result(input["gate"], (finding(input["gate"], problem, path) for app in apps()
                                  for path, problem in (*_layers(app["dir"]), *_command(app))))


# Правило могла заменить запись конфига ниже, поэтому сверяется собранный конфиг каждого исходника, а не его текст.
def _layers(directory: str) -> Iterator[tuple[str, str]]:
    """Checks that rules of the layers are in force."""
    program, config = eslint.program(directory), eslint.config(directory)
    if program is None or config is None:
        raise ApiError(msg("node_no_eslint", directory))
    base, app = PurePosixPath(folder(config)), PurePosixPath(directory)
    paths = listed(within(directory, f"**/*{SOURCES}"))
    found = eslint.rules(program, base.as_posix(), [PurePosixPath(path).relative_to(base).as_posix() for path in paths])
    # ESLint 10 берет конфиг, ближайший к файлу: у вложенного приложения слои свои. Файл в слое этого конфига сверяется всегда.
    nested = [PurePosixPath(folder(path)) for path in listed(within(directory, f"**/eslint.config{SOURCES}")) if path != config]
    # Общий конфиг корня называет слои и других приложений.
    layers = {layer: patterns for file, item in found.items() if not any((base / file).is_relative_to(place) for place in nested)
              for layer, patterns in item["layers"].items()
              if (base / layer).is_relative_to(app) or app.is_relative_to(base / layer)}
    if not layers:
        yield config, msg("node_no_layers", _SNIPPET)
    for layer in layers:
        if not any(PurePosixPath(file).is_relative_to(layer) for file in found):
            yield config, msg("node_layer_empty", layer)
    for file, item in found.items():
        own = max((layer for layer in layers if PurePosixPath(file).is_relative_to(layer)),
                  key=lambda layer: len(PurePosixPath(layer).parts), default=None)
        if own is not None and not _holds(item["rule"], layers[own]):
            yield (base / file).as_posix(), msg("node_layer_weakened", own)


def _command(app: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """Runs the command of the project."""
    if not app.get("architecture"):
        return
    done = process.run(app["architecture"], cwd=str(root() / app["dir"]))
    output = tail(done["output"])
    if done["exitCode"] in NOT_STARTED:
        raise ApiError(output)
    if done["exitCode"]:
        yield app["dir"], msg("node_architecture_failed", app["architecture"], done["exitCode"], output)


def _holds(rule: Any, patterns: list[Any]) -> bool:
    """Tells whether a rule is an error that forbids all patterns of a layer."""
    if not isinstance(rule, list) or rule[0] not in (2, "error"):
        return False
    given = [pattern for option in rule[1:] if isinstance(option, dict) for pattern in option.get("patterns", [])]
    return all(pattern in given for pattern in patterns)
