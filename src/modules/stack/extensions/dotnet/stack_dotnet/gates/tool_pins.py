"""Gate stack.dotnet/tool-pins: versions of the SDK and packages live in their files."""

import xml.etree.ElementTree as ET
from collections.abc import Iterator

from core.api import Finding, GateResult
from core.api.types import ApiError, GateInput

from ..messages import msg
from ..repo.files import apps, inside, listed, nearest, root, text
from ..repo.solutions import found, projects
from ..sdk.pin import pin
from .result import finding, result

_CENTRAL = "Directory.Packages.props"


def gate(input: GateInput) -> GateResult:
    return result(input["gate"], (finding(input["gate"], problem, path) for path, problem in (*_sdk(), *_packages())))


def _sdk() -> Iterator[tuple[str, str]]:
    problems = {}
    for app in apps():
        file, version = pin(app["dir"])
        if file is None:
            problems[app["dir"]] = msg("dotnet_sdk_absent", app["dir"])
        elif not version:
            problems[file] = msg("dotnet_sdk_form")
    yield from problems.items()


# Пакет, которого нет в центральном файле, называет сам restore.
def _packages() -> Iterator[tuple[str, str]]:
    """Checks versions of packages."""
    shared = listed("**/*.{props,targets}")
    solutions = found(root())
    own = {path for app in apps() for path in (
        *(path for path in listed("**/*.csproj") if inside(path, app["dir"])),
        *(projects(solutions[app["dir"]]) if app["dir"] in solutions else []))}
    used = set()
    for path in listed("**/*.csproj", "**/*.{props,targets}"):
        for reference in _items(path, "PackageReference"):
            package = reference.get("Include") or reference.get("Update") or "?"
            used.add(package)
            if path not in own and path not in shared:
                continue
            if any(name in reference.attrib or reference.find(f"{{*}}{name}") is not None for name in ("Version", "VersionOverride")):
                yield path, msg("dotnet_version_inline", package)
    for path in sorted(own):
        if (root() / path).is_file() and _items(path, "PackageReference") and nearest(path.rpartition("/")[0], _CENTRAL) is None:
            yield path, msg("dotnet_central_absent")
    for path in shared:
        for package in sorted({item.get("Include") or "" for item in _items(path, "PackageVersion")} - used - {""}):
            yield path, msg("dotnet_version_unused", package)


def _items(path: str, name: str) -> list[ET.Element]:
    try:
        return [node for node in ET.fromstring(text(path)).iter() if node.tag.rpartition("}")[2] == name]
    except ET.ParseError as error:
        raise ApiError(msg("dotnet_unreadable", path, error)) from None
