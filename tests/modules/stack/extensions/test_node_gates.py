"""Gates of stack.node: layer boundaries, suppressed diagnostics and pinned versions."""

import json

import pytest

DOMAIN, APPLICATION = {"regex": "/(application|ui)/"}, {"regex": "/ui/"}
# Собранный конфиг ESLint: слои видны у любого файла, правило - у файлов слоя.
ESLINT = """
rules, layers = json.loads({rules!r}), json.loads({layers!r})
file = args[-1]
found = next((rule for name, rule in rules.items() if file.startswith(name + "/")), None)
print(json.dumps({{"settings": {{"ah/layer-boundaries": layers}} if layers else {{}},
                  "rules": {{"no-restricted-imports": found}} if found else {{}}}}))
"""


def layered(node, layers, rules):
    """App with these layers whose config gives these rules to files of a directory."""
    node.write("web/package.json", "{}")
    node.write("web/eslint.config.js", "export default [];\n")
    node.write("web/node_modules/eslint/bin/eslint.js", "")
    node.write(".gitignore", "node_modules/\n.fake-ext/\n.fake/\n")
    for name in ("domain", "application"):
        node.write(f"web/src/{name}/quote.ts", "export {};\n")
    node.program("node", ESLINT.format(rules=json.dumps(rules), layers=json.dumps(layers)))


def rule(*patterns, level=2):
    return [level, {"patterns": list(patterns)}]


LAYERS = {"src/domain": [DOMAIN], "src/application": [APPLICATION]}
RULES = {"src/domain": rule(DOMAIN), "src/application": rule(APPLICATION, {"regex": "/own/"})}


@pytest.mark.parametrize("layers, rules, count", [
    (LAYERS, RULES, 0),
    (LAYERS, {**RULES, "src/domain": rule(APPLICATION)}, 1),
    (LAYERS, {**RULES, "src/domain": rule(DOMAIN, level=1)}, 1),
    (LAYERS, {"src/domain": rule(DOMAIN)}, 1),
    ({**LAYERS, "src/ui": []}, {**RULES, "src/ui": rule()}, 1),
    ({}, {}, 1),
])
def test_layer_without_its_rule_is_a_finding(node, layers, rules, count):
    layered(node, layers, rules)
    assert len(node.gate("architecture", "web")) == count


def test_command_of_the_project_checks_boundaries_too(node):
    layered(node, LAYERS, RULES)
    [line] = node.gate("architecture", "web", architecture="echo cycle; exit 1")
    assert "cycle" in line


def test_app_without_eslint_is_not_a_pass(node):
    node.write("web/package.json", "{}")
    node.apps("web", checks={"stack.node/architecture": {}})
    assert node.ah("gate", "stack.node/architecture").code == 3


@pytest.mark.parametrize("line, found", [
    ("foo(); // eslint-disable-line no-undef", True),
    ("/* eslint-disable */", True),
    ("/* eslint no-undef: off */", True),
    ("  // @ts-expect-error wrong types", True),
    ("<!-- eslint-disable-next-line -->", True),
    ("// eslint checks this file", False),
    ("const text = '// eslint-disable-line';", False),
])
def test_directive_that_suppresses_a_diagnostic_is_a_finding(node, line, found):
    node.write("web/src/quote.vue" if line.startswith("<") else "web/src/quote.ts", f"export {{}};\n{line}\n")
    lines = node.gate("diagnostic-integrity", "web")
    assert [":2" in item for item in lines] == [True] * found


OLD = """export default [
  { rules: { "no-undef": "error", "ts/no-shadow": ["error", { hoist: "all" }], "no-console": "off" } },
  { files: ["src/legacy/**"], rules: { "no-var": 0 } },
];
"""


@pytest.mark.parametrize("old, new, count", [
    ("", "", 0),
    ('"no-undef": "error"', '"no-undef": "warn"', 1),
    ('["error", {', '["off", {', 1),
    ('"no-console": "off"', '"no-console": "error"', 0),
    ('"no-console": "off"', '"no-console": "off", "no-alert": "off"', 1),
    ('"ts/no-shadow"', '"@typescript-eslint/no-shadow"', 0),
    ('"no-console": "off"', '"plugin/no-console": "off"', 0),
    ('{ files: ["src/legacy/**"], rules', "{ rules", 1),
    ('"no-undef": "error"', '/* "no-alert": "off" */ "no-undef": "error"', 0),
])
def test_eslint_config_weaker_than_at_the_base_is_a_finding(node, old, new, count):
    node.write("web/eslint.config.js", OLD)
    node.commit()
    node.git("switch", "-qc", "task")
    node.write("web/eslint.config.js", OLD.replace(old, new) if old else OLD)
    assert len(node.gate("diagnostic-integrity", "web")) == count


PACKAGE = {"engines": {"node": ">=24.0.0 <25"}, "packageManager": "npm@12.0.0"}


@pytest.mark.parametrize("files, count", [
    ({}, 0),
    ({".node-version": None}, 2),
    ({".node-version": "v24.1.0"}, 1),
    ({"web/package.json": {**PACKAGE, "engines": {"node": ">=22"}}}, 1),
    ({"admin/.node-version": "24.2.0"}, 1),
    ({"admin/package.json": {**PACKAGE, "packageManager": "npm@11.0.0"}}, 1),
])
def test_apps_pin_one_node_and_one_npm(node, files, count):
    given = {".node-version": "24.1.0", "web/package.json": PACKAGE, "admin/package.json": PACKAGE}
    for path, content in {**given, **files}.items():
        if content is not None:
            node.write(path, content if isinstance(content, str) else json.dumps(content))
    assert len(node.gate("tool-pins", "web", "admin")) == count
