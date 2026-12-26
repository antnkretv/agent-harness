"""Solutions of the project."""

import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath

from .files import folder, inside, listed, root, text

_PROJECT = re.compile(r'^Project\("[^"]*"\)\s*=\s*"[^"]*",\s*"([^"]+)"', re.MULTILINE)


# Общее решение корня собирает чужие приложения. Из .sln и .slnx одного каталога берется новый формат.
def found(start: Path) -> dict[str, str]:
    """Returns the solution of each app by the directory of the app."""
    top = root()
    paths = [path for path in listed("**/*.sln", "**/*.slnx") if (top / path).is_relative_to(start)]
    solutions = {folder(path): path for path in sorted(paths, key=lambda path: path.endswith(".slnx"))}
    others = solutions.keys() - {"."}
    if "." in solutions and others:
        parts = projects(solutions["."])
        if parts and all(any(inside(part, other) for other in others) for part in parts):
            del solutions["."]
    return dict(sorted(solutions.items()))


# Имя пишется, только если dotnet не выберет файл сам: два решения или решение рядом с проектом.
def argument(directory: str) -> list[str]:
    """Returns the solution dotnet has to be told in a directory."""
    solution = found(root()).get(directory)
    beside = PurePosixPath(directory, "*.{sln,slnx,csproj,fsproj,vbproj}").as_posix()
    return [PurePosixPath(solution).name] if solution and len(listed(beside)) > 1 else []


def projects(solution: str) -> list[str]:
    """Returns projects of a solution, nothing for an unreadable one."""
    body = text(solution)
    if solution.endswith(".slnx"):
        try:
            names = [node.get("Path", "") for node in ET.fromstring(body).iter("Project")]
        except ET.ParseError:
            return []
    else:
        names = _PROJECT.findall(body)
    return [os.path.normpath(Path(folder(solution), name.replace("\\", "/"))).replace(os.sep, "/")
            for name in names if name.endswith(("csproj", "fsproj", "vbproj"))]
