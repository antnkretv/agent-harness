"""docs.vale: gate prose and its program."""

import json
import sys
import textwrap

import pytest

# Играет Vale: понимает правила замены из стилей конфига и слово <уровень>! как находку этого уровня, в годной шапке YAML
# пропускает имена полей, а на негодной падает.
VALE = r'''
import configparser, json, re, sys
from pathlib import Path
import yaml
args = sys.argv[1:]
file = Path(next(arg for arg in args if arg.startswith("--config=")).partition("=")[2])
config = configparser.ConfigParser()
config.read_string("[top]\n" + file.read_text(encoding="utf-8"))
styles = file.parent / config["top"]["StylesPath"]
rules = []
for section in config.sections()[1:]:
    for style in filter(None, map(str.strip, config[section]["BasedOnStyles"].split(","))):
        rules += [yaml.safe_load(path.read_text(encoding="utf-8")) for path in sorted((styles / style).glob("*.yml"))]
paths = [path for arg in args if not arg.startswith("-") for path in [Path(arg), *sorted(Path(arg).rglob("*"))]]
found = {}
for path in (path for path in paths if path.is_file()):
    text = path.read_text(encoding="utf-8")
    if head := re.match(r"\s*---\n(.*?)\n---\n", text, re.DOTALL):
        try:
            yaml.safe_load(head[1])
        except yaml.YAMLError as error:
            print(json.dumps({"Line": 1, "Path": str(path), "Text": str(error), "Code": "E201", "Span": 1}))
            sys.exit(2)
        text = re.sub(r"^[^\s:]+:", "", head[0], flags=re.MULTILINE) + text[head.end():]
    for number, line in enumerate(text.splitlines(), 1):
        alerts = [(level, f"<{line}>") for level in re.findall(r"(\w+)!", line)]
        alerts += [(rule["level"], rule["message"] % (term, match[0])) for rule in rules
                   for pattern, term in rule.get("swap", {}).items() for match in re.finditer(pattern, line, re.IGNORECASE)]
        for level, text in alerts:
            found.setdefault(str(path), []).append({"Line": number, "Span": [1, 2], "Severity": level, "Message": text})
print(json.dumps(found))
sys.exit(any(alert["Severity"] == "error" for alerts in found.values() for alert in alerts))
'''


@pytest.fixture
def docs(project):
    """Project with docs.vale and Vale in PATH."""
    program(project, VALE)
    configure(project)
    return project


def configure(project, **settings):
    project.config({"docs": [{"use": "vale", **settings}],
                    "checks": {"docs.vale/prose": {"paths": ["**/*.md", "**/messages.env", "**/locales/*.json"]}}})
    project.commit("config")


def program(project, code):
    project.machine.env()
    path = project.machine.home / "bin" / "vale"
    path.write_text(f"#!{sys.executable}\n{textwrap.dedent(code)}", encoding="utf-8")
    path.chmod(0o755)


def prose(project):
    """Findings of the gate."""
    result = project.ah("gate", "docs.vale/prose")
    assert result.code == (1 if result.lines() else 0), result.err
    return result.lines()


def test_finding_names_the_document_and_its_line(docs):
    docs.write("docs/bad.md", "# Title\n\nerror! here\n")
    docs.write("docs/good.md", "# Title\n")
    [line] = prose(docs)
    assert "docs/bad.md:3:" in line


def test_values_of_a_registry_are_checked_at_their_lines(docs):
    docs.write("src/messages.env", "# error! in a comment\nMSG_error='fine'\nMSG_one='warning! one'\n"
                                   "MSG_two='error! two'  # machine\n")
    docs.write("src/locales/ru.json", '{\n  "error!": "fine",\n  "list": [\n    "error! \\u0442\\u0440\\u0438"\n  ]\n}\n')
    first, second = sorted(prose(docs))
    assert "src/locales/ru.json:4:" in first and "error! три" in first
    assert "src/messages.env:3:" in second and "warning! one" in second


def test_registry_that_is_not_json_is_a_finding(docs):
    docs.write("locales/ru.json", "{")
    [line] = prose(docs)
    assert "locales/ru.json" in line


def test_document_that_is_not_utf_8_is_a_finding(docs):
    (docs.root / "old.md").write_bytes("ошибка".encode("cp1251"))
    [line] = prose(docs)
    assert "old.md" in line


# Маска без кавычек в шапке правил агентов - не YAML, и Vale из-за нее не проверяет ни одного файла.
def test_document_with_a_header_that_is_not_yaml_is_checked(docs):
    docs.write("rules/code.md", "---\nglobs: **/*.cs\n---\n\nerror! here\n")
    docs.write("rules/text.md", "---\nglobs: **/*.md\n---\n\n\nerror! here\n")
    first, second = prose(docs)
    assert "rules/code.md:5:" in first and "rules/text.md:6:" in second


# Имена полей шапки читает программа, а значение в одну строку Vale проверяет.
def test_header_of_a_document_is_left_to_vale(docs):
    docs.write("rules/code.md", "---\nerror!: 1\ndescription: error! here\n---\n\ntext\n")
    [line] = prose(docs)
    assert "rules/code.md:3:" in line


def test_messages_of_git_do_not_hide_findings(docs):
    docs.write("docs/bad.md", "error! here\n")
    result = docs.ah("gate", "docs.vale/prose", env={"GIT_TRACE": "1"})
    assert result.code == 1 and "docs/bad.md:1:" in result.out


# В GateResult места для советов без отказа нет.
def test_suggestion_does_not_fail_the_gate(docs):
    docs.write("docs/page.md", "suggestion! here\n")
    assert not prose(docs)


def test_deleted_document_is_not_checked(docs):
    (docs.root / "README.md").unlink()
    docs.write("docs/bad.md", "error! here\n")
    assert len(prose(docs)) == 1


@pytest.mark.parametrize("settings, count", [({}, 1), ({"packs": []}, 0)])
def test_packs_turn_on_the_style_of_a_language(docs, settings, count):
    configure(docs, **settings)
    docs.write("docs/page.md", "Нажать необходимо сразу\n")
    assert len(prose(docs)) == count


TERMS = """\
    # Термины

    | Термин | Значение | Проверка |
    | --- | --- | --- |
    | задача | Запись трекера | `тикет\\|таск`, `ишью` |
    | заказ | Покупка | |
    """


@pytest.mark.parametrize("settings, found", [({"glossary": "docs/terms.md"}, ["тикет", "ишью"]), ({}, [])])
def test_glossary_comes_from_the_term_table(docs, settings, found):
    configure(docs, packs=[], **settings)
    docs.write("docs/terms.md", TERMS)
    docs.commit("terms")
    docs.git("checkout", "-q", "-b", "task")
    docs.write("docs/page.md", "Открыть тикет\n\nЗакрыть ишью\n")
    lines = prose(docs)
    assert [word for word, line in zip(found, lines, strict=True) if word in line and "задача" in line] == found


@pytest.mark.parametrize("settings, name", [
    ({"packs": ["elvish"]}, "elvish"),
    ({"glossary": "docs/none.md"}, "docs/none.md"),
    ({"glossary": "README.md"}, "README.md"),
], ids=["unknown pack", "no glossary file", "no term table"])
def test_setting_that_checks_nothing_is_an_error(docs, settings, name):
    configure(docs, **settings)
    docs.write("docs/page.md", "text\n")
    result = docs.ah("gate", "docs.vale/prose")
    assert result.code == 3 and name in result.out


@pytest.mark.parametrize("code, reason", [
    (None, "ah install"),
    ("import sys; print('E100 broken style', file=sys.stderr); sys.exit(2)", "E100 broken style"),
    ("print('no report')", "no report"),
], ids=["absent", "crashed", "no report"])
def test_vale_that_did_not_check_is_an_error(docs, code, reason):
    if code:
        program(docs, code)
    else:
        (docs.machine.home / "bin" / "vale").unlink()
    docs.write("docs/page.md", "text\n")
    result = docs.ah("gate", "docs.vale/prose")
    assert result.code == 3 and reason in result.out


def test_doctor_names_vale_that_is_not_installed(docs):
    [line] = [line for line in docs.ah("doctor").lines() if "docs.vale/" in line]
    assert "ah install" in line
    # Готовую программу ядро ищет в каталоге ее источника, поэтому без закрепления хватает PATH.
    manifest = next(docs.machine.cache.glob("kit/*/modules/docs/extensions/vale/extension.json"))
    data = json.loads(manifest.read_text(encoding="utf-8"))
    del data["tools"]
    manifest.write_text(json.dumps(data), encoding="utf-8")
    assert "docs.vale/" not in docs.ah("doctor").out
