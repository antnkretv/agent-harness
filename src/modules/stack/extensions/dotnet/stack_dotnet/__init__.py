"""Code of the extension stack.dotnet."""

import json
import os
import sys
from pathlib import Path

from core.api import ActionResult, Finding, InitIn, InitOut, process
from core.api.types import ApiError
from modules.stack.types import Facts, FactsIn, FindAppsIn, FindAppsOut, PrepareIn, PrepareOut

from .messages import msg
from .repo.defaults import long_tests, own, tool_manifest
from .repo.files import root
from .repo.solutions import argument, found
from .sdk.install import ensure


def find_apps(i: FindAppsIn) -> ActionResult[FindAppsOut]:
    solutions = found(Path(i["root"]).resolve())
    return {"status": "success", "data": {"apps": [
        {"dir": directory, "use": "dotnet", "entry": solution} for directory, solution in solutions.items()]}}


# Конфиг расширения - одна запись stack, поэтому остальные приложения называет находка.
def init(i: InitIn) -> ActionResult[InitOut]:
    first, *others = list(found(root())) or ["."]
    texts = [msg("dotnet_app_more", json.dumps({"use": "dotnet", "dir": directory, **own(directory)})) for directory in others]
    texts += [msg("dotnet_tests_long", command) for command in long_tests(first)]
    findings: list[Finding] = [{"ruleId": "stack.dotnet/init", "message": {"text": text}} for text in texts]
    return {"status": "success", "data": {"questions": [], "files": [], "findings": findings,
                                          "config": {"dir": first, **own(first)}}}


def prepare(i: PrepareIn) -> ActionResult[PrepareOut]:
    directory = i["app"]["dir"]
    steps = ensure(directory)
    _keep_test_artifacts()
    commands = [["dotnet", "tool", "restore"]] if tool_manifest(directory) else []
    for command in (*commands, ["dotnet", "restore", *argument(directory)]):
        done = process.run(command, cwd=str(root() / directory))
        if done["exitCode"]:
            raise ApiError(msg("dotnet_failed", " ".join(command), done["output"].strip()[-2000:]))
        steps.append(" ".join(command))
    return {"status": "success", "data": {"steps": steps}}


def facts(i: FactsIn) -> ActionResult[Facts]:
    return {"status": "success", "data": {
        "comment": [r"^\s*(?://|/\*|\*)"],
        "testFile": ["**/*{Test,Tests}.cs", "**/*.{Test,Tests}/**/*.cs"],
        "suppression": [r"#pragma\s+warning\s+disable", r"\bSuppressMessage(?:Attribute)?\(", r"<NoWarn>"],
        "generated": ["**/*.g.cs", "**/*.g.i.cs", "**/*.generated.cs", "**/*.Designer.cs", "**/Migrations/**",
                      "**/packages.lock.json"],
    }}


# Без каталога сеанса пользователя vstest кладет артефакты в общий временный каталог, где их каталог бывает чужим.
def _keep_test_artifacts() -> None:
    """Gives vstest an own directory of artifacts."""
    name = "VSTEST_ARTIFACTS_BASE_DIRECTORY"
    if sys.platform != "linux" or name in os.environ or Path(f"/run/user/{os.getuid()}").is_dir():
        return
    place = Path(os.environ.get("RUNNER_TEMP") or Path.home() / ".cache") / "vstest"
    place.mkdir(parents=True, exist_ok=True)
    place.chmod(0o700)
    os.environ[name] = str(place)
