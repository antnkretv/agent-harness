"""Code of the extension stack.node."""

import json
from functools import cache
from pathlib import Path

from core.api import ActionResult, Finding, InitIn, InitOut
from modules.stack.types import Facts, FactsIn, FindAppsIn, FindAppsOut, PrepareIn, PrepareOut

from .messages import msg
from .repo.defaults import absent, long_tests, own
from .repo.files import root
from .repo.packages import found, place
from .tools.node import call, ensure


def find_apps(i: FindAppsIn) -> ActionResult[FindAppsOut]:
    packages = found(Path(i["root"]).resolve())
    return {"status": "success", "data": {"apps": [
        {"dir": directory, "use": "node", "entry": path} for directory, path in packages.items()]}}


# Конфиг расширения - одна запись stack, поэтому остальные приложения называет находка.
def init(i: InitIn) -> ActionResult[InitOut]:
    packages = found(root()) or {".": "package.json"}
    [first, path], *others = packages.items()
    texts = [msg("node_app_more", json.dumps({"use": "node", "dir": directory, **own(file)})) for directory, file in others]
    texts += [msg("node_script_absent", first, f"stack.node/{role}") for role in absent(path)]
    texts += [msg("node_tests_long", command) for command in long_tests(path)]
    findings: list[Finding] = [{"ruleId": "stack.node/init", "message": {"text": text}} for text in texts]
    return {"status": "success", "data": {"questions": [], "files": [], "findings": findings,
                                          "config": {"dir": first, **own(path)}}}


def prepare(i: PrepareIn) -> ActionResult[PrepareOut]:
    directory = i["app"]["dir"]
    return {"status": "success", "data": {"steps": [*ensure(directory), _installed(root() / place(directory), i["ci"])]}}


def facts(i: FactsIn) -> ActionResult[Facts]:
    sources = "{ts,tsx,mts,cts,js,jsx,mjs,cjs}"
    return {"status": "success", "data": {
        "comment": [r"^\s*(?://|/\*|\*|<!--)"],
        "testFile": [f"**/*.{{test,spec}}.{sources}", f"**/__tests__/**/*.{sources}"],
        "suppression": [r"(?://|/\*+|<!--)\s*eslint-disable", r"/\*+\s*eslint\s", r"(?://|/?\*+)\s*@ts-(?:ignore|nocheck|expect-error)\b"],
        "generated": ["**/*.gen.ts", "**/*.generated.ts", "**/package-lock.json", "**/pnpm-lock.yaml", "**/yarn.lock"],
    }}


# Приложения одного workspace ставятся одной командой. npm ci держится lock-файла и стирает node_modules.
@cache
def _installed(directory: Path, ci: bool) -> str:
    """Installs dependencies, returns the command."""
    command = "ci" if ci and (directory / "package-lock.json").is_file() else "install"
    call("npm", command, "--no-audit", "--no-fund", cwd=directory)
    return f"npm {command}"
