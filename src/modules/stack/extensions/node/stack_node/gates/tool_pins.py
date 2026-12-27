"""Gate stack.node/tool-pins: apps pin one Node and one npm."""

import re
from collections.abc import Iterator, Mapping

from core.api import Finding, GateResult
from core.api.types import GateInput

from ..messages import msg
from ..repo.files import apps, nearest, text, within
from ..repo.packages import npm, package, place
from .result import finding, result


def gate(input: GateInput) -> GateResult:
    return result(input["gate"], (finding(input["gate"], problem, path) for path, problem in dict.fromkeys(_problems())))


def _problems() -> Iterator[tuple[str, str]]:
    versions: dict[str, str] = {}
    managers: dict[str, str] = {}
    for app in apps():
        directory = place(app["dir"])
        manifest = within(directory, "package.json")
        if wanted := npm(directory):
            managers[manifest] = wanted
        file = nearest(app["dir"], ".node-version")
        if file is None:
            yield app["dir"], msg("node_version_absent", app["dir"])
            continue
        versions[file] = version = text(file).strip()
        if not re.fullmatch(r"\d+\.\d+\.\d+", version):
            yield file, msg("node_version_form")
            continue
        major = int(version.partition(".")[0])
        expected = f">={major}.0.0 <{major + 1}"
        if (package(manifest).get("engines") or {}).get("node") != expected:
            yield manifest, msg("node_engine", expected)
    if len(set(versions.values())) > 1:
        yield list(versions)[-1], msg("node_versions_differ", _named(versions))
    if len(set(managers.values())) > 1:
        yield list(managers)[-1], msg("node_npm_differ", _named(managers))


def _named(versions: Mapping[str, str]) -> str:
    """Names the version of each file."""
    return ", ".join(f"{file} {version}" for file, version in versions.items())
