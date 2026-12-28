"""Commands of an app that differ from the defaults of the settings."""

import json
import re
import shlex

from .files import inside, listed, nearest, text
from .solutions import argument

# dotnet format не видит подавителей и того, что пишет генератор: он предлагает правку, которая ломает сборку.
_BLIND = {
    ".cs": re.compile(r":\s*DiagnosticSuppressor\b|\[Generator\b|:\s*I(?:Incremental|Source)Generator\b"),
    ".csproj": re.compile(r'OutputItemType="Analyzer"|<PackageReference\s+Include="[^"]*(?:Generator|Mapperly)[^"]*"'),
}
_BLIND[".props"] = _BLIND[".csproj"]
_LONG = re.compile(r'\[\s*(?:(Trait)\(\s*"Category"\s*,|(?:Test)?Category\()\s*'
                   r'"([^"]*(?:integration|e2e|endtoend|acceptance|smoke|slow)[^"]*)"', re.IGNORECASE)


def own(directory: str) -> dict[str, str]:
    """Returns settings with commands."""
    solution = [_quoted(name) for name in argument(directory)]
    named = {name: " ".join(["dotnet", name, *solution]) for name in ("build", "test") if solution}
    if _csharpier(directory):
        return {**named, "format": "dotnet csharpier check ."}
    blind = ["whitespace"] if _blind(directory) else []
    if blind or solution:
        named["format"] = " ".join(["dotnet", "format", *blind, *solution, "--verify-no-changes"])
    return named


def long_tests(directory: str) -> list[str]:
    """Returns commands of long tests by the categories of the tests."""
    names = {("Category" if trait else "TestCategory", name) for path in listed("**/*.cs") if inside(path, directory)
             for trait, name in _LONG.findall(text(path))}
    return [" ".join(["dotnet", "test", *map(_quoted, argument(directory)), "--filter", _quoted(f"{key}={name}")])
            for key, name in sorted(names)]


def tool_manifest(directory: str) -> str | None:
    """Returns the manifest of local .NET tools."""
    return nearest(directory, ".config/dotnet-tools.json", "dotnet-tools.json")


# Команда уходит в общий конфиг, а cmd.exe одинарных кавычек не знает. Внутри двойных sh подставил бы $ и `.
def _quoted(word: str) -> str:
    quoted = shlex.quote(word)
    return quoted if quoted == word or re.search(r'["$`\\]', word) else f'"{word}"'


def _csharpier(directory: str) -> bool:
    manifest = tool_manifest(directory)
    try:
        return manifest is not None and "csharpier" in json.loads(text(manifest))["tools"]
    except (ValueError, KeyError, TypeError):
        return False


def _blind(directory: str) -> bool:
    paths = [path for path in listed(*(f"**/*{suffix}" for suffix in _BLIND)) if inside(path, directory)]
    return any(pattern.search(text(path)) for suffix, pattern in _BLIND.items() for path in paths if path.endswith(suffix))
