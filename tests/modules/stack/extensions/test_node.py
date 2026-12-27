"""Extension stack.node: apps, init, preparation, facts and the rule after an edit."""

import hashlib
import json
import re

import pytest

from core.config import current
from core.registry.calls import invoke
from tests.engine.conftest import FLOW, EngineProject
from tests.engine.test_hooks import bound, hook
from tests.modules.stack.extensions.conftest import PLATFORMS, archive, put

SCRIPTS = {"build": "vite build", "test": "vitest run", "lint": "eslint ."}


def package(project, directory, scripts=SCRIPTS, **fields):
    project.write(f"{directory}/package.json", json.dumps({"name": "app", "scripts": scripts, **fields}))


@pytest.mark.parametrize("packages, apps", [
    ({".": {}}, ["."]),
    ({".": {"workspaces": ["apps/*"]}}, ["."]),
    ({".": {"workspaces": ["apps/*"]}, "apps/web": {}, "apps/admin": {}}, ["apps/admin", "apps/web"]),
    ({".": {"workspaces": {"packages": ["./apps/*"]}}, "apps/web": {}}, ["apps/web"]),
    ({".": {}, "tools/cli": {}}, [".", "tools/cli"]),
    ({"apps/web": {}, "libs/ui": {"scripts": {}}}, ["apps/web"]),
])
def test_root_of_a_workspace_with_packages_is_not_an_app(node, packages, apps):
    for directory, fields in packages.items():
        package(node, directory, **fields)
    assert node.found() == apps


def test_package_of_a_template_or_a_dependency_is_not_an_app(node):
    package(node, "web")
    package(node, "web/node_modules/lib")
    package(node, "templates/starter")
    node.write("templates/starter/.template.config/template.json", "{}")
    assert node.found() == ["web"]


def test_init_writes_the_app_and_names_what_a_person_adds(node):
    package(node, "apps/admin", {"build:prod": "vite build", "test:unit": "vitest", "test:e2e": "playwright test",
                                 "format:check": "prettier --check ."})
    package(node, "apps/web")
    section, output = node.init()
    assert section == [{"use": "node", "dir": "apps/admin", "build": "npm run build:prod", "test": "npm run test:unit",
                        "format": "npm run format:check"}]
    assert '"dir": "apps/web"' in output and "npm run test:e2e" in output


def test_init_names_a_command_without_a_script(node):
    package(node, ".", {"test": "vitest run"})
    section, output = node.init()
    assert section == [{"use": "node", "dir": "."}]
    assert "stack.node/build" in output and "stack.node/test" not in output


NODE = 'print("v24.1.0")\n'
NPM = 'if args == ["--version"]:\n    print("11.0.0")\n'


@pytest.mark.parametrize("ci, lock, command", [(True, "web", "ci"), (False, "web", "install"), (True, None, "install"),
                                               (True, ".", "ci")])
def test_prepare_installs_dependencies_where_the_lock_is(node, ci, lock, command):
    package(node, "web")
    node.write(".node-version", "24.1.0\n")
    if lock:
        node.write(f"{lock}/package-lock.json", "{}")
    node.program("node", NODE)
    node.program("npm", NPM)
    node.apps("web")
    assert node.prepare("web", ci)["steps"]
    [[directory, *args]] = [call for call in node.calls("npm") if call[1] in ("ci", "install")]
    assert (directory, args[0]) == (lock or "web", command)


# Соседний major npm переписывает lock-файл по-своему.
def test_prepare_replaces_npm_of_another_major(node):
    package(node, "web", devEngines={"packageManager": {"name": "npm", "version": "^12.0.0"}})
    node.program("node", NODE)
    node.program("npm", 'state = Path(__file__).with_name("npm.version")\n'
                        'if args[:2] == ["install", "-g"]:\n    state.write_text("12.1.0")\n'
                        'if args == ["--version"]:\n    print(state.read_text() if state.exists() else "11.0.0")\n')
    node.apps("web")
    assert node.prepare("web")["steps"]
    installs = [call for call in node.calls("npm") if call[1] == "install"]
    assert installs[0][-1] == "npm@^12.0.0" and installs[1][0] == "web" and len(installs) == 2


def test_prepare_names_the_command_that_failed(node):
    package(node, "web")
    node.program("node", NODE)
    node.program("npm", NPM + 'if args[0] == "install":\n    sys.exit("ERESOLVE")\n')
    node.apps("web")
    assert "ERESOLVE" in node.prepare("web")


@pytest.fixture
def pinned(node, in_project):
    """App with .node-version of a release that the machine does not have."""
    package(node, "web")
    node.write("web/.node-version", "24.2.0\n")
    node.program("node", NODE)
    node.program("npm", NPM)
    node.apps("web")
    return node


def releases(machine, monkeypatch, spoiled=False):
    """Serves Node 24.2.0, returns the addresses asked for."""
    from core.api import http

    names = [f"node-v24.2.0-{platform}" for platform in PLATFORMS]
    packed = {f"{name}.tar.gz": archive(machine, (f"{name}/bin/node", 'print("v24.2.0")\n'), (f"{name}/bin/npm", NPM))
              for name in names}
    sums = [f"{hashlib.sha256(body + (b'x' if spoiled else b'')).hexdigest()}  {name}" for name, body in packed.items()]
    asked = []

    def request(method, url, **_):
        asked.append(url)
        return {"status": 200, "headers": {}, "body": packed.get(url.rpartition("/")[2]) or "\n".join(sums).encode()}

    monkeypatch.setattr(http, "request", request)
    return asked


def prepared(directory):
    config = current.valid()
    return invoke(config, config.of("stack")[0], "prepare", {"app": {"dir": directory, "use": "node"}, "ci": True})


def test_prepare_installs_the_pinned_node_once(pinned, monkeypatch):
    asked = releases(pinned.machine, monkeypatch)
    result = prepared("web")
    assert result["status"] == "success", result
    assert asked
    asked.clear()
    assert prepared("web")["status"] == "success" and not asked


def test_prepare_takes_node_that_another_process_installed_meanwhile(pinned, monkeypatch):
    from core.api import http

    releases(pinned.machine, monkeypatch)
    served = http.request
    home = pinned.machine.home / ".local" / "node" / "v24.2.0"

    def request(method, url, **given):
        put(pinned.machine, home / "bin" / "node", 'print("v24.2.0")\n')
        return served(method, url, **given)

    monkeypatch.setattr(http, "request", request)
    result = prepared("web")
    assert result["status"] == "success", result


# Облачный образ дает оболочке агента Node из алиаса NVM.
def test_prepare_makes_the_pinned_node_the_default_of_nvm(pinned, monkeypatch):
    nvm = pinned.machine.home / ".nvm"
    (nvm / "alias").mkdir(parents=True)
    (nvm / "alias" / "default").write_text("22\n")
    monkeypatch.setenv("NVM_DIR", str(nvm))
    put(pinned.machine, nvm / "versions" / "node" / "v24.2.0" / "bin" / "node", 'print("v24.2.0")\n')
    assert prepared("web")["status"] == "success"
    assert (nvm / "alias" / "default").read_text().strip() == "24.2.0"


def test_node_with_a_wrong_sum_is_not_installed(pinned, monkeypatch):
    releases(pinned.machine, monkeypatch, spoiled=True)
    assert prepared("web")["status"] == "error"
    assert not list((pinned.machine.home / ".local").rglob("bin/node"))


@pytest.mark.parametrize("fact, line, other", [
    ("comment", "  // why", "const count = 1;"),
    ("suppression", "// eslint-disable-next-line no-console", "// eslint reads this file"),
    ("suppression", "  // @ts-expect-error", "const ts = 1;"),
])
def test_facts_recognize_lines(node, fact, line, other):
    node.apps("web")
    patterns = node.call("facts", app={"dir": "web", "use": "node"})[fact]
    assert any(re.search(pattern, line) for pattern in patterns)
    assert not any(re.search(pattern, other) for pattern in patterns)


def test_facts_recognize_files(node):
    from core.context.masks import matching

    node.apps("web")
    facts = node.call("facts", app={"dir": "web", "use": "node"})
    files = ["web/src/quote.ts", "web/src/quote.test.ts", "web/src/__tests__/quote.ts", "web/src/api.gen.ts", "package-lock.json"]
    assert matching(files, facts["testFile"]) == files[1:3]
    assert matching(files, facts["generated"]) == files[3:]


@pytest.fixture
def edited(node):
    """Tells a run about an edit of a file, returns what the agent gets. ESLint complains about bad.ts."""
    package(node, "web")
    node.write("web/eslint.config.js", "export default [];\n")
    node.write("node_modules/eslint/bin/eslint.js", "")
    node.program("node", 'if args[-1].endswith("bad.ts"):\n    print("no-unused-vars")\n    sys.exit(1)\n')
    node.apps("web")
    flow = EngineProject(node.root, node.machine)
    flow.workflow("t-flow", **FLOW)
    bound(flow)

    def edit(path):
        flow.write(path, "export {};\n")
        return hook(flow, {"event": "tool.after", "tool": "edit", "input": {"path": str(flow.root / path)}})

    return edit


def test_edited_file_is_fixed_and_the_agent_gets_the_errors_left(node, edited):
    assert edited("web/src/good.ts") is None
    [[directory, *args]] = node.calls("node")
    assert directory == "web" and "--fix" in args and args[-1].endswith("web/src/good.ts")
    decision = edited("web/src/bad.ts")
    assert decision["decision"] == "context" and "no-unused-vars" in decision["context"]


@pytest.mark.parametrize("path", ["web/README.md", "notes/plan.ts"])
def test_file_that_eslint_does_not_check_is_left_alone(node, edited, path):
    assert edited(path) is None and not node.calls("node")
