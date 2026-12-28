"""Extension stack.dotnet: apps, init, preparation and facts."""

import hashlib
import json
import os
import re

import pytest

from core.config import current
from core.registry.calls import invoke
from tests.modules.stack.extensions.conftest import PLATFORMS, archive, put

SDK = """
if args == ["--version"]:
    print("10.0.100")
elif args == ["--list-runtimes"]:
    print("Microsoft.AspNetCore.App 10.0.0 [/x]")
"""


def solution(project, path, *projects):
    """Writes a solution of these project directories, given from the solution."""
    body = "".join(f'<Project Path="{item}/{item.rpartition("/")[2]}.csproj" />' for item in projects)
    project.write(path, f"<Solution>{body}</Solution>\n")


@pytest.mark.parametrize("solutions, apps", [
    ({"App.slnx": ["src/Api"]}, ["."]),
    ({"src/App.slnx": ["Api"], "tools/Tool.slnx": ["Cli"]}, ["src", "tools"]),
    ({"All.slnx": ["a/Api", "b/Web"], "a/A.slnx": ["Api"], "b/B.slnx": ["Web"]}, ["a", "b"]),
    ({"App.slnx": ["src/Api", "a/Lib"], "a/A.slnx": ["Lib"]}, [".", "a"]),
])
def test_root_solution_of_other_solutions_is_not_an_app(dotnet, solutions, apps):
    for path, projects in solutions.items():
        solution(dotnet, path, *projects)
    assert dotnet.found() == apps


def test_solution_of_a_template_is_not_an_app(dotnet):
    solution(dotnet, "src/App.slnx", "Api")
    solution(dotnet, "templates/starter/Starter.slnx", "Api")
    dotnet.write("templates/starter/.template.config/template.json", "{}")
    assert dotnet.found() == ["src"]


def test_init_writes_the_app_and_names_what_a_person_adds(dotnet):
    solution(dotnet, "a/A.slnx", "Api")
    solution(dotnet, "b/B.slnx", "Web")
    dotnet.write("a/.config/dotnet-tools.json", json.dumps({"tools": {"csharpier": {"version": "1.0.0"}}}))
    dotnet.write("a/Tests/SlowTests.cs", '[Trait("Category", "Integration")]\npublic class SlowTests;\n')
    section, output = dotnet.init()
    assert section == [{"use": "dotnet", "dir": "a", "format": "dotnet csharpier check ."}]
    assert '"dir": "b"' in output and "dotnet test --filter Category=Integration" in output


# dotnet build в каталоге с двумя решениями отказывает.
def test_init_names_the_solution_when_the_directory_has_two(dotnet):
    solution(dotnet, "My App.slnx", "Api")
    dotnet.write("My App.sln", "")
    section, _ = dotnet.init()
    for name in ("build", "test", "format"):   # одинарных кавычек cmd.exe не знает
        assert section[0][name].startswith(f'dotnet {name} "My App.slnx"')


# dotnet format не видит того, что пишет генератор, и ломает код, который от него зависит.
@pytest.mark.parametrize("source, whitespace", [("[Generator]\npublic class Maker;", True), ("public class Plain;", False)])
def test_init_checks_only_whitespace_next_to_a_generator(dotnet, source, whitespace):
    solution(dotnet, "src/App.slnx", "Api")
    dotnet.write("src/Api/Maker.cs", source)
    section, _ = dotnet.init()
    assert ("whitespace" in section[0].get("format", "")) == whitespace


def test_prepare_with_a_fitting_sdk_restores_tools_and_packages(dotnet):
    solution(dotnet, "src/App.slnx", "Api")
    dotnet.write(".config/dotnet-tools.json", "{}")
    dotnet.program("dotnet", SDK)
    dotnet.apps("src")
    assert dotnet.prepare("src")["steps"]
    assert [call for call in dotnet.calls("dotnet") if "restore" in call] == [["src", "tool", "restore"], ["src", "restore"]]


def test_prepare_names_the_command_that_failed(dotnet):
    solution(dotnet, "src/App.slnx", "Api")
    dotnet.program("dotnet", SDK + "if args == ['restore']:\n    sys.exit('NU1101: no package')\n")
    dotnet.apps("src")
    assert "NU1101" in dotnet.prepare("src")


def releases(machine, monkeypatch, spoiled=False):
    """Serves the SDK 9.0.100 and runtimes of the channels, returns the addresses asked for."""
    from core.api import http

    runtimes = '\nif args == ["--list-runtimes"]:\n' \
               '    for path in Path(__file__).parent.glob("shared/Microsoft.AspNetCore.App/*"):\n' \
               '        print("Microsoft.AspNetCore.App", path.name, "[/x]")\n'
    packed = {
        "sdk": archive(machine, ("./dotnet", 'if args == ["--version"]:\n    print("9.0.100")\n' + runtimes),
                       ("./sdk/9.0.100/dotnet.dll", ""), ("./shared/Microsoft.AspNetCore.App/9.0.0/a.dll", "")),
        **{f"runtime-{channel}": archive(machine, ("./dotnet", ""), (f"./shared/Microsoft.AspNetCore.App/{channel}.1/a.dll", ""))
           for channel in ("7.0", "8.0", "9.0")},
    }
    asked = []

    def record(kind, version):
        sum_ = hashlib.sha512(packed[kind] + (b"x" if spoiled else b"")).hexdigest()
        name = "dotnet-sdk" if kind == "sdk" else "aspnetcore-runtime"
        return {"version": version, "files": [
            {"name": f"{name}-{rid}.tar.gz", "rid": rid, "url": f"https://dotnet.test/{kind}", "hash": sum_} for rid in PLATFORMS]}

    def request(method, url, **_):
        asked.append(url)
        kind, channel = url.rpartition("/")[2], url.split("/")[-2]
        body = packed.get(kind) or json.dumps({"releases": [{
            "sdk": record("sdk", "9.0.100"), "sdks": [record("sdk", "9.0.100")],
            "aspnetcore-runtime": record(f"runtime-{channel}", f"{channel}.1")}]}).encode()
        return {"status": 200, "headers": {}, "body": body}

    monkeypatch.setattr(http, "request", request)
    return asked


def prepared(directory):
    config = current.valid()
    return invoke(config, config.of("stack")[0], "prepare", {"app": {"dir": directory, "use": "dotnet"}, "ci": True})


@pytest.fixture
def pinned(dotnet, in_project, monkeypatch):
    """App with global.json of an SDK that the machine does not have and a target framework of another runtime."""
    solution(dotnet, "src/App.slnx", "Api")
    dotnet.write("global.json", json.dumps({"sdk": {"version": "9.0.100"}}))
    dotnet.write("src/Api/Api.csproj", "<Project><PropertyGroup><TargetFrameworks>net8.0;net9.0</TargetFrameworks></PropertyGroup></Project>")
    dotnet.apps("src")
    monkeypatch.setenv("DOTNET_ROOT", "")
    return dotnet


def test_prepare_installs_the_sdk_of_global_json_and_missing_runtimes(pinned, monkeypatch):
    asked = releases(pinned.machine, monkeypatch)
    result = prepared("src")
    assert result["status"] == "success", result
    home = pinned.machine.home / ".dotnet"
    assert (home / "sdk/9.0.100").is_dir() and (home / "shared/Microsoft.AspNetCore.App/8.0.1").is_dir()
    assert ["src", "restore"] in pinned.calls("dotnet")
    asked.clear()
    assert prepared("src")["status"] == "success" and not asked


# SDK системы принадлежит root, а среду исполнения для net8.0 она не дала.
def test_prepare_leaves_an_sdk_it_cannot_write_to(pinned, monkeypatch):
    from core.api import process

    system = pinned.machine.home / "system"
    put(pinned.machine, system / "dotnet", 'if args == ["--version"]:\n    print("9.0.100")\n')
    monkeypatch.setenv("DOTNET_ROOT", str(system))
    access = os.access
    monkeypatch.setattr(os, "access", lambda path, mode: str(path) != str(system) and access(path, mode))
    asked = releases(pinned.machine, monkeypatch)
    path = os.environ["PATH"]
    assert prepared("src")["status"] == "success"
    assert [path.name for path in system.iterdir()] == ["dotnet"]
    assert "8.0.1" in process.run(["dotnet", "--list-runtimes"])["output"]
    asked.clear()
    monkeypatch.setenv("PATH", path)
    monkeypatch.setenv("DOTNET_ROOT", str(system))
    assert prepared("src")["status"] == "success" and not asked


# SDK 8 от другого проекта цель net9.0 не соберет.
def test_prepare_does_not_take_an_older_sdk_of_the_user(pinned, monkeypatch):
    from core.api import process

    (pinned.root / "global.json").unlink()
    system, own = pinned.machine.home / "system", pinned.machine.home / ".dotnet"
    put(pinned.machine, system / "dotnet", 'if args == ["--version"]:\n    print("9.0.100")\n')
    put(pinned.machine, own / "dotnet", 'new = Path(__file__).with_name("sdk") / "9.0.100"\n'
                                        'if args == ["--version"]:\n    print("9.0.100" if new.exists() else "8.0.100")\n')
    monkeypatch.setenv("DOTNET_ROOT", str(system))
    monkeypatch.setattr(os, "access", lambda path, mode: str(path) != str(system))
    releases(pinned.machine, monkeypatch)
    assert prepared("src")["status"] == "success"
    assert process.run(["dotnet", "--version"])["output"].strip() == "9.0.100"


# dotnet ищет среды исполнения только рядом с собой.
def test_prepare_counts_runtimes_where_the_chosen_sdk_is(pinned, monkeypatch):
    from core.api import process

    system = pinned.machine.home / "system"
    put(pinned.machine, system / "dotnet", 'if args == ["--version"]:\n    print("9.0.100")\n'
                                           'if args == ["--list-runtimes"]:\n    print("Microsoft.AspNetCore.App 8.0.1 [/x]")\n')
    pinned.write("src/Old/Old.csproj", "<Project><PropertyGroup><TargetFramework>net7.0</TargetFramework></PropertyGroup></Project>")
    monkeypatch.setenv("DOTNET_ROOT", str(system))
    monkeypatch.setattr(os, "access", lambda path, mode: str(path) != str(system))
    releases(pinned.machine, monkeypatch)
    assert prepared("src")["status"] == "success"
    assert "8.0.1" in process.run(["dotnet", "--list-runtimes"])["output"]


def test_sdk_with_a_wrong_sum_is_not_installed(pinned, monkeypatch):
    releases(pinned.machine, monkeypatch, spoiled=True)
    assert prepared("src")["status"] == "error"
    assert not (pinned.machine.home / ".dotnet" / "dotnet").exists()


@pytest.mark.parametrize("fact, line, other", [
    ("comment", "  // why", "int count = 1;"),
    ("suppression", "#pragma warning disable CA1000", "#pragma warning restore CA1000"),
    ("suppression", '[assembly: SuppressMessage("Usage", "CA1801")]', "[Fact]"),
])
def test_facts_recognize_lines(dotnet, fact, line, other):
    dotnet.apps("src")
    patterns = dotnet.call("facts", app={"dir": "src", "use": "dotnet"})[fact]
    assert any(re.search(pattern, line) for pattern in patterns)
    assert not any(re.search(pattern, other) for pattern in patterns)


def test_facts_recognize_files(dotnet):
    from core.context.masks import matching

    dotnet.apps("src")
    facts = dotnet.call("facts", app={"dir": "src", "use": "dotnet"})
    files = ["src/Api/Quote.cs", "tests/Api.Tests/QuoteTests.cs", "src/Api/Quote.g.cs", "src/Api/Migrations/1_Init.cs"]
    assert matching(files, facts["testFile"]) == files[1:2]
    assert matching(files, facts["generated"]) == files[2:]
