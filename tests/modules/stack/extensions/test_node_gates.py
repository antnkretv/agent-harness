"""Gates of stack.node: layer boundaries, suppressed diagnostics and pinned versions."""

import json

import pytest

DOMAIN, APPLICATION = {"regex": "/(application|ui)/"}, {"regex": "/ui/"}
# Играет ESLint: файл получает слои конфига и правило каталога, самого длинного из подходящих.
ESLINT = """
rules, layers = json.loads({rules!r}), json.loads({layers!r})
found = {{}}
for file in json.loads(Path(args[-1]).read_text()):
    name = max((name for name in rules if file.startswith(name)), key=len, default=None)
    own = {{"src/pages": []}} if file.startswith("admin/") else layers
    found[file] = {{"layers": own, "rule": rules.get(name)}}
print(json.dumps(found))
"""


def layered(node, layers, rules, config="web", files=("src/domain/quote.ts", "src/application/quote.ts")):
    """App with these layers whose config gives these rules to files that start with a path from the config."""
    node.write("web/package.json", "{}")
    node.write(f"{config}/eslint.config.js", "export default [];\n")
    node.write("web/node_modules/eslint/bin/eslint.js", "")
    node.write(".gitignore", "node_modules/\n.fake-ext/\n.fake/\n")
    for file in files:
        node.write(f"web/{file}", "export {};\n")
    node.program("node", ESLINT.format(rules=json.dumps(rules), layers=json.dumps(layers)))


def rule(*patterns, level=2):
    return [level, {"patterns": list(patterns)}]


LAYERS = {"src/domain": [DOMAIN], "src/application": [APPLICATION]}
RULES = {"src/domain": rule(DOMAIN), "src/application": rule(APPLICATION, {"regex": "/own/"})}


@pytest.mark.parametrize("layers, rules, count", [
    (LAYERS, RULES, 0),
    (LAYERS, {**RULES, "src/domain": rule(APPLICATION)}, 1),
    (LAYERS, {**RULES, "src/domain": rule(DOMAIN, level=1)}, 1),
    (LAYERS, {**RULES, "src/domain/quote.ts": rule({"regex": "lodash"})}, 1),
    (LAYERS, {"src/domain": rule(DOMAIN)}, 1),
    ({"src": [DOMAIN], **LAYERS}, RULES, 0),
    ({**LAYERS, "src/ui": []}, {**RULES, "src/ui": rule()}, 1),
    ({}, {}, 1),
])
def test_file_of_a_layer_without_its_rule_is_a_finding(node, layers, rules, count):
    layered(node, layers, rules)
    assert len(node.gate("architecture", "web")) == count


# ESLint считает пути от каталога конфига.
def test_layers_of_a_config_above_the_app(node):
    layers = {"web/src/domain": [DOMAIN], "admin/src/domain": [DOMAIN]}
    layered(node, layers, {"web/src/domain": rule(DOMAIN)}, config=".", files=["src/domain/quote.ts"])
    assert not node.gate("architecture", "web")


# ESLint берет конфиг, ближайший к файлу.
def test_layers_of_a_nested_app_belong_to_its_own_config(node):
    layered(node, LAYERS, RULES)
    node.write("web/admin/eslint.config.js", "export default [];\n")
    node.write("web/admin/src/pages/page.ts", "export {};\n")
    assert not node.gate("architecture", "web")


# Пустой конфиг в каталоге слоя снял бы с его файлов запрет.
def test_config_inside_a_layer_does_not_take_its_files_out(node):
    files = ["src/domain/quote.ts", "src/domain/legacy/quote.ts", "src/application/quote.ts"]
    layered(node, LAYERS, {**RULES, "src/domain/legacy": None}, files=files)
    node.write("web/src/domain/legacy/eslint.config.js", "export default [];\n")
    assert "src/domain/legacy/quote.ts" in "\n".join(node.gate("architecture", "web"))


def test_command_of_the_project_checks_boundaries_too(node):
    layered(node, LAYERS, RULES)
    [line] = node.gate("architecture", "web", architecture="echo cycle; exit 1")
    assert "cycle" in line


def test_app_without_eslint_is_not_a_pass(node):
    node.write("web/package.json", "{}")
    assert node.refused("architecture", "web")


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


# Пометка из самого изменения сняла бы с него проверку, а конфиг ESLint программа не пишет.
@pytest.mark.parametrize("path, before, count", [("routes.gen.ts", False, 0), ("client.ts", True, 0), ("client.ts", False, 1),
                                                 ("eslint.config.js", True, 1)])
def test_only_code_marked_as_generated_at_the_base_is_left_alone(node, path, before, count):
    node.write(".gitattributes", "* linguist-generated\n")
    if before:
        node.commit()
    node.git("switch", "-qc", "task")
    node.write(f"web/{path}", '/* eslint-disable */\n' if path != "eslint.config.js" else 'export default [{ rules: { "no-undef": "off" } }];\n')
    assert len(node.gate("diagnostic-integrity", "web")) == count


OLD = """export default [
  { rules: { "no-undef": "error", "ts/no-shadow": ["error", { hoist: "all" }], "no-console": "off" } },
  { files: ["src/legacy/**"], rules: { "no-var": 0 } },
  { files: ["app/[id]/**"], ignores: ["app/[id]/api/**"], rules: { "no-eval": "off" } },
  { files: ["src/domain/**"], rules: { "no-console": "error" } },
];
"""


@pytest.mark.parametrize("old, new, count", [
    ("", "", 0),
    ('"no-undef": "error"', '"no-undef": "warn"', 1),
    ('["error", {', '["off", {', 1),
    ('"no-console": "off"', '"no-console": "error"', 0),
    ('"no-console": "off"', '"no-console": "off", "no-alert": "off"', 1),
    ('"ts/no-shadow"', '"@typescript-eslint/no-shadow"', 0),
    ('"no-eval"', '"plugin/no-eval"', 0),
    ('{ files: ["src/legacy/**"], rules', "{ rules", 1),
    ('["src/legacy/**"]', '[\n    "src/legacy/old/**",\n  ]', 0),
    ('["src/legacy/**"]', '["src/legacy/**", "src/domain/**"]', 1),
    ('["src/legacy/**"]', '["**/*.ts"]', 1),
    ('["app/[id]/**"]', '["app/[id]/**", "src/**"]', 1),
    (' ignores: ["app/[id]/api/**"],', "", 1),
    ('"no-console": "error"', '"no-console": "off"', 1),
    ('"no-undef": "error"', '"no-undef": "error", "plugin/no-undef": "off"', 1),
    ('"no-undef": "error"', '/* "no-alert": "off" */ "no-undef": "error"', 0),
    ('"no-undef": "error"', '"no-undef": "error", eqeqeq: "off"', 1),
    ('"no-undef": "error", ', "", 1),
    ('"no-console": "off"', "", 0),
    ("export default [", 'export default [\n  { ignores: ["src/domain/"] },', 1),
    ("export default [", 'export default [\n  { "ignores": ["dist/**", "*.config.js", "src/**", "!src/domain/**"] },', 0),
])
def test_eslint_config_weaker_than_at_the_base_is_a_finding(node, old, new, count):
    node.write("web/eslint.config.js", OLD)
    node.write("web/src/domain/quote.ts", "export {};\n")
    node.write("web/vite.config.js", "export default {};\n")
    node.commit()
    node.git("switch", "-qc", "task")
    node.write("web/eslint.config.js", OLD.replace(old, new) if old else OLD)
    assert len(node.gate("diagnostic-integrity", "web")) == count


# Конфиг под другим расширением - тот же конфиг.
@pytest.mark.parametrize("path, renamed, count", [
    ("", "", 1), ("web/eslint.config.mjs", OLD, 0), ("web/eslint.config.mjs", OLD.replace('"no-undef": "error"', '"no-undef": "off"'), 1),
    ("eslint.config.js", 'export default [{ rules: { "no-undef": "error" } }];\n', 0)])
def test_eslint_config_that_is_gone_is_a_finding(node, path, renamed, count):
    node.write("web/eslint.config.js", OLD)
    node.write("web/src/quote.ts", "export {};\n")
    node.commit()
    node.git("switch", "-qc", "task")
    (node.root / "web/eslint.config.js").unlink()
    if path:
        node.write(path, renamed)
    assert len(node.gate("diagnostic-integrity", "web")) == count


# Действует последняя подходящая запись.
WIDE = 'export default [\n  { files: ["src/**"], rules: { "no-var": "off" } },\n  { files: ["src/domain/**"], rules: { "no-var": "error" } },\n];\n'


@pytest.mark.parametrize("old, new, count", [
    (WIDE, WIDE.replace("\n];", '\n  { files: ["src/domain/**"], rules: { "no-var": "off" } },\n];'), 1),
    (WIDE, WIDE.replace('files: ["src/**"]', 'files: ["src/legacy/**"]'), 0),
    (WIDE.replace('files: ["src/**"], ', ""), WIDE.replace('files: ["src/**"]', 'files: ["src/legacy/**"]'), 0),
    (WIDE.replace('["src/**"]', '[["app/**", "**/*.ts"], "a/**"]'), WIDE.replace('["src/**"]', '[["app/**", "**/*.ts"], "a/**", "b/**"]'), 1),
    (WIDE.replace("src/**", "**/*.ts"), WIDE.replace("src/**", "**/*.ts").replace(
        "\n];", '\n  { files: ["**/*.ts"], rules: { "no-var": "off" } },\n];'), 1),
    ('export default [{ rules: { "no-var": "error" } }];\n',
     'const legacy = { "no-var": "off" };\nexport default [{ rules: { "no-var": "error" } }, { files: ["src/**"], rules: legacy }];\n', 1),
    ('export default [{ rules: { "no-var": "off" } }];\n',
     'const legacy = { "no-var": "off" };\nexport default [{ rules: legacy }];\n', 0),
    ('export default [{ rules: { "no-var": "error" } }];\n',
     'const legacy = { "no-var": "warn" };\nexport default [{ rules: { "no-var": "error" } }, { files: ["src/**"], rules: legacy }];\n', 1),
    ('export default [{ files: ["tests/**"], rules: { "no-var": "off" } }];\n',
     'const legacy = { "no-var": "off" };\nexport default [{ rules: legacy }];\n', 1),
    ('const legacy = { "no-var": "off" };\nexport default [{ rules: legacy }];\n',
     'const legacy = { "no-var": "off" };\nexport default [{ rules: legacy }, { files: ["src/**"], rules: { "no-eval": "error" } }];\n', 0),
    (WIDE.replace("src/**", "**/*.vue"), WIDE.replace("src/**", "**/*.vue").replace(
        "\n];", '\n  { files: ["**/*.vue"], rules: { "no-var": "off" } },\n];'), 1),
    ('export default [{ files: dirs.map((dir) => `${dir}/**`), rules: { "no-var": "error" } }];\n',
     'export default [{ files: ["src/**"], rules: { "no-var": "error" } }];\n', 0),
    ('export default [{ files: ["src/**", `${d}/**`], rules: { "no-var": "error" } }];\n',
     'export default [{ files: ["src/**", `${d}/**`], rules: { "no-var": "error" } }, { files: ["src/**"], rules: { "no-var": "warn" } }];\n', 1),
    ('export default [{ files: [TESTS], rules: { "no-var": "off" } }];\n', 'export default [{ rules: { "no-var": "off" } }];\n', 1),
    ('export default [...ts, { rules: { "no-shadow": "off" } }];\n',
     'const legacy = { "ts/no-shadow": "off" };\nexport default [...ts, { rules: { "no-shadow": "off" } }, { rules: legacy }];\n', 1),
    ('export default [{ files: [A], rules: { "no-var": "error" } }];\n',
     'export default [{ files: [A], rules: { "no-var": "error" } }, { files: [B], ignores: [C], rules: { "no-var": "warn" } }];\n', 1),
    ('export default [{ files: [A], rules: { "no-var": "error" } }, { ignores: [B], rules: { "no-var": "warn" } }, '
     '{ ignores: [C], rules: { "no-var": "warn" } }];\n',
     'export default [{ files: [A], rules: { "no-var": "error" } }, { ignores: [B], rules: { "no-var": "warn" } }, '
     '{ ignores: [C], rules: { "no-var": "warn" } }, { files: [D], rules: { "no-var": "warn" } }];\n', 1),
    ('export default [{ files: ["src/**"], rules: { "no-var": "error" } }];\n',
     'export default [{ files: ["src/**"], rules: { "no-var": "error" } }, { files: ["app/[user-id]/**"], rules: { "no-var": "warn" } }];\n', 0),
    ('export default [{ files: ["app/[user-id]/**"], rules: { "no-var": "off" } }];\n',
     'export default [{ files: ["app/[user-id]/api/**"], rules: { "no-var": "off", "no-eval": "error" } }];\n', 0),
    ('export default [{ rules: { "no-var": "error" } }];\n', 'export default [{ ignores: ["src/domain/**"], rules: { "no-var": "error" } }];\n', 1),
    ('export default [{ rules: { "max-lines": ["error", { "max": 2 }], "no-eval": dev ? "warn" : "error" } }];\n',
     'export default [{ rules: { "max-lines": "error", "no-eval": "error" } }];\n', 0),
    ('export default [{ rules: { "ts/no-shadow": "error", "no-shadow": "off" } }];\n',
     'export default [{ rules: { "ts/no-shadow": "off", "no-shadow": "off" } }];\n', 1),
])
def test_level_of_a_rule_is_compared_in_every_directory(node, old, new, count):
    node.write("web/eslint.config.js", old)
    for file in ("quote.ts", "quote.vue"):
        node.write(f"web/src/domain/{file}", "export {};\n")
    node.commit()
    node.git("switch", "-qc", "task")
    node.write("web/eslint.config.js", new)
    assert len(node.gate("diagnostic-integrity", "web")) == count


# Какие файлы в переменной, по тексту не узнать: они могут лежать и там, где правило было строже.
@pytest.mark.parametrize("files", ["[TESTS]", "[...TESTS]", "TESTS", '["a/**", TESTS]', "[`${d}/**`]", "dirs.map((dir) => dir)",
                                   '["a/**"].concat(TESTS)', '["app/[user-id]/**"]'])
def test_files_of_a_variable_may_be_anywhere(node, files):
    strict = '{ files: ["**/*.ts"], rules: { "no-var": "error" } }'
    node.write("web/eslint.config.js", f"export default [{strict}];\n")
    node.commit()
    node.git("switch", "-qc", "task")
    node.write("web/eslint.config.js", f'export default [{strict}, {{ files: {files}, rules: {{ "no-var": "warn" }} }}];\n')
    assert len(node.gate("diagnostic-integrity", "web")) == 1


def test_stricter_rule_taken_from_files_of_a_variable_is_a_finding(node):
    loose = '{ files: ["**/*.ts"], rules: { "no-var": "warn" } }'
    node.write("web/eslint.config.js", f'export default [{loose}, {{ files: [STRICT], rules: {{ "no-var": "error" }} }}];\n')
    node.commit()
    node.git("switch", "-qc", "task")
    node.write("web/eslint.config.js", f"export default [{loose}];\n")
    assert len(node.gate("diagnostic-integrity", "web")) == 1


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
