"""Boundaries of the kit: a lower layer neither imports nor names an upper one."""

# Имена берутся из самого выпуска.

import ast
import json
import re
from collections.abc import Iterator
from functools import cache
from pathlib import Path

import pytest

from core.lib import yaml

SRC = Path(__file__).resolve().parents[2] / "src"
PARTS = json.loads((SRC / "kit.json").read_text(encoding="utf-8"))["parts"]
TEXTS = {".py", ".json", ".env", ".md", ".yaml"}

# Names that are also ordinary words in a layer, and what they mean there.
CORE_WORDS = {
    "git": "the program and the repository it keeps",
    "release": "a release of the kit",
    "tools": "programs in the machine cache and their section in an extension",
    "linux": "the platform in kit.json",
    "node": "a node of a config or YAML tree",
}
ENGINE_WORDS = {
    "git": "the module core.context.git and the .gitignore file",
    "release": "a release of the kit",
    "docs": "documents of the project in the registry",
    "reply": "the event human.reply",
}
# Names that a workflow, a stage or a module gives inside itself and the engine also uses, with what they mean there.
ENGINE_NAMES = {
    **dict.fromkeys(("role-servers", "parse-hook", "render-hook", "run", "transcript", "detect", "event", "logs"),
                    "an action the engine calls by the types of its API"),
    **dict.fromkeys(("task", "change", "commit", "merge", "review"), "a kind of an artifact"),
    **dict.fromkeys(("base", "branch"), "a kind of data"),
    **dict.fromkeys(("requirements", "evidence"), "a common field of a report"),
    **dict.fromkeys(("mode", "skill", "servers"), "a parameter of an agent step or of a run of an agent"),
    **dict.fromkeys(("findings", "message", "format", "context", "accepted", "text", "kind", "version", "title", "checks", "commands"),
                    "a key of a declaration, of an event or of a result"),
    **dict.fromkeys(("agent", "model", "config", "head", "project"), "a field of the journal or of its archive"),
    "accept": "a command of a human and the choice of a step that waits for one",
    "*": "a mask of paths",
}
# Names the engine needs only in one place, with their files.
ENGINE_STRINGS = {
    ("engine/commands/log/export.py", "take"),   # option
    ("engine/commands/log/show.py", "take"),     # option
    ("engine/journal/export.py", "replies"),     # field of run.json
    ("engine/run/copy.py", "worktree"),          # command of git
    ("engine/run/gates.py", "worktree"),         # command of git
}
# A string that is exactly a name would look up a module, so each one is listed with its file.
CORE_STRINGS = {
    ("core/context/git.py", "git"),              # program
    ("core/config/machine.py", "tools"),         # cache directory
    ("core/install/release.py", "linux"),        # platform
    ("core/schemas/kit.schema.json", "linux"),   # platform
    ("core/schemas/extension.schema.json", "tools"),  # section of an extension
}


def read(path: Path) -> dict:
    return yaml.load(path.read_text(encoding="utf-8"))


MODULES = {path.parent.name: read(path) for path in SRC.glob("modules/*/module.json")}
EXTENSIONS = {path.parent.name: read(path) for path in SRC.glob("modules/*/extensions/*/extension.json")}
WORKFLOWS = {read(path)["name"]: read(path) for path in SRC.glob("workflows/*/workflow.yaml")}
# Directories with code are packages, so a hyphen of a name is an underscore there.
STAGES = {f"{path.parents[2].name}.{path.parent.name}".replace("_", "-"): read(path)
          for path in SRC.glob("workflows/*/stages/*/stage.yaml")}


# Это модули, расширения, workflow и <workflow>.<этап>, программы агентов, метки, гейты и имена мест, этапов, шагов и
# данных с дефисом.
def upper_names() -> set[str]:
    """Names that only an upper layer may know."""
    owners = [*MODULES.values(), *EXTENSIONS.values(), *WORKFLOWS.values(), *STAGES.values()]
    inner = {name for owner in owners for name in owner.get("gates", {})} | {name.partition(".")[2] for name in STAGES}
    inner |= {place["id"] for workflow in WORKFLOWS.values() for place in workflow["stages"]}
    inner |= {step["id"] for stage in STAGES.values() for step in stage["steps"]} | data_names()
    return {*MODULES, *EXTENSIONS, *WORKFLOWS, *STAGES, *(name for name in inner if "-" in name),
            *(label for owner in owners for label in owner.get("labels", [])),
            *filter(None, (owner.get("capabilities", {}).get("cli") for owner in EXTENSIONS.values()))}


# Поля отчета объявляет заголовок контракта; в common - поля самого движка.
@cache
def inner_names() -> set[str]:
    """Names of inputs, settings, actions and own report fields of the upper layers."""
    heads = [path.read_text(encoding="utf-8").removeprefix("---\n").partition("\n---\n")[0]
             for path in SRC.glob("workflows/*/stages/*/contracts/*.md")]
    owners = [*MODULES.values(), *EXTENSIONS.values(), *WORKFLOWS.values()]
    return {*(name for owner in (*WORKFLOWS.values(), *STAGES.values()) for name in owner.get("inputs", {})),
            *(name for owner in owners for name in owner.get("settings", {})),
            *(name for module in MODULES.values() for name in module.get("actions", {})),
            *(name for head in heads for name in yaml.load(head)["report"] if name != "common")}


def data_names() -> set[str]:
    """Names of the data the stages of the built-in workflows share."""
    return {name for workflow in WORKFLOWS.values() for name in workflow.get("data", {})}


def taken(text: str) -> set[str]:
    """Finds data taken by name: many of the names are ordinary words, so a path or a call tells them."""
    found = re.findall(r"""(?<![\w])\.data\.([a-z][a-z0-9-]*)|\bdata\.(?:read|write)\(["']([^"']+)""", text)
    return {name for names in found for name in names if name in data_names()}


def part_names() -> set[str]:
    """Names of parts, first words of their commands and their config sections."""
    names = set(PARTS)
    for part in PARTS:
        names |= {command.partition(" ")[0] for command in read(SRC / part / "commands.json")["commands"]}
        names |= set(read(SRC / part / "schemas" / "config.schema.json")["properties"])
    return names


def qualified() -> re.Pattern[str]:
    """Names like <module>.<action>, which an ordinary word does not have."""
    names = {f"{module}.{name}" for module, data in MODULES.items() for key in ("actions", "settings")
             for name in data.get(key, {})} | {data["id"] for data in EXTENSIONS.values()}
    return re.compile(rf"(?<![\w.-])(?:{'|'.join(map(re.escape, names))})(?![\w-])")


# У продукта регистр и разделитель не важны.
def named(text: str, names: set[str]) -> set[str]:
    """Finds names in a text as whole words."""
    return {name for name in names if pattern(name).search(text)}


@cache
def pattern(name: str) -> re.Pattern[str]:
    form = re.escape(name).replace(r"\-", "[-_ ]?") if name in EXTENSIONS else re.escape(name)
    return re.compile(rf"(?<![a-z0-9]){form}(?![a-z0-9])", re.IGNORECASE)


def strings(path: Path) -> Iterator[str]:
    """Returns string constants of Python code and strings and keys of JSON."""
    if path.suffix == ".py":
        yield from (node.value for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                    if isinstance(node, ast.Constant) and isinstance(node.value, str))
    elif path.suffix == ".json":
        found = [read(path)]
        while found:
            item = found.pop()
            if isinstance(item, str):
                yield item
            elif isinstance(item, dict):
                found += [*item, *item.values()]
            elif isinstance(item, list):
                found += item


def files(directory: str) -> list[Path]:
    return sorted(path for path in (SRC / directory).rglob("*") if path.suffix in TEXTS)


def leaks(directory: str, names: set[str], words: dict[str, str], allowed: set[tuple[str, str]]) -> list[str]:
    """Returns foreign names in the files of a layer."""
    found = []
    full = qualified()
    for path in files(directory):
        name = path.relative_to(SRC).as_posix()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            found += [f"{name}:{number}: {word}" for word in (*sorted(named(line, names - words.keys())), *full.findall(line))]
        found += [f"{name}: string {text!r}" for text in sorted(set(strings(path)) & words.keys())
                  if (name, text) not in allowed]
    return found


def test_core_names_no_part_module_extension_or_workflow():
    assert not leaks("core", upper_names() | part_names(), CORE_WORDS, CORE_STRINGS)


@pytest.mark.parametrize("part", PARTS)
def test_part_names_no_module_extension_or_workflow(part):
    assert not leaks(part, upper_names(), ENGINE_WORDS, set())


@pytest.mark.parametrize("part", PARTS)
def test_part_uses_no_name_an_upper_layer_gives_inside_itself(part):
    found = {(path.relative_to(SRC).as_posix(), text) for path in files(part) for text in strings(path) if text in inner_names()}
    assert not sorted((name, text) for name, text in found if text not in ENGINE_NAMES and (name, text) not in ENGINE_STRINGS)
    assert not {name: names for path in files(part) if path.suffix == ".py" and (name := path.relative_to(SRC).as_posix())
                and (names := inputs_by_name(path.read_text(encoding="utf-8")) & inner_names())}


# Общее слово имя входа не выдает, а обращение к входам по нему - выдает.
def inputs_by_name(text: str) -> set[str]:
    """Returns the inputs of a workflow that code takes by name."""
    found = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Subscript):
            owner, key = node.value, node.slice
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args:
            owner, key = node.func.value, node.args[0]
        elif isinstance(node, ast.Compare) and isinstance(node.ops[0], (ast.In, ast.NotIn)):
            owner, key = node.comparators[0], node.left
        else:
            continue
        if ast.unparse(owner).rpartition(".")[2] in ("inputs", "declared") and isinstance(key, ast.Constant):
            found.add(key.value)
    return found


@pytest.mark.parametrize("text, found", [
    ('run.inputs["base"]', {"base"}), ('inputs.get("text")', {"text"}), ('"worktree" in declared', {"worktree"}), ("run.inputs[name]", set()),
])
def test_an_input_taken_by_name_is_found(text, found):
    assert inputs_by_name(text) == found


def test_names_of_the_agent_contract_and_of_task_inputs_belong_to_upper_layers():
    assert {"issue", "alert", "permissions", "apiKey", "parse-hook", "plan"} <= inner_names()


@pytest.mark.parametrize("directory", ["core", *PARTS])
def test_lower_layers_take_no_data_of_a_workflow_by_name(directory):
    found = {path.relative_to(SRC).as_posix(): names for path in files(directory) if (names := taken(path.read_text(encoding="utf-8")))}
    assert not found


@pytest.mark.parametrize("text, found", [
    ("${{ .data.plan }}", {"plan"}), ('data.read("task-edit")', {"task-edit"}), ('data.write("feedback", None)', {"feedback"}),
    ("${{ .data.<name> }} and .data.no-such", set()), ("the plan and the task of the run, section.data.get", set()),
])
def test_data_taken_by_name_are_told_from_words(text, found):
    assert taken(text) == found


def test_ordinary_words_are_still_used():
    for directory, words in (("core", CORE_WORDS), *((part, ENGINE_WORDS) for part in PARTS)):
        text = "\n".join(path.read_text(encoding="utf-8") for path in files(directory))
        assert named(text, set(words)) == set(words)
    assert {pair for pair in CORE_STRINGS if pair[1] in strings(SRC / pair[0])} == CORE_STRINGS


@pytest.mark.parametrize("text, found", [
    ('config.get("agents")', {"agents"}),
    ("# событие issue-dev.review/verdict", {"issue-dev", "issue-dev.review"}),
    ("develop, deploy and review are ordinary words, plan-accept is a place", {"plan-accept"}),
    ("Return the GitHub token", {"github"}),
    ("Claude Code or claude_code", {"claude", "claude-code"}),
    ("requirements-traced checks the quotes", {"requirements-traced"}),
    ("the agent replans and the reviewer developed a planned release", {"release"}),
])
def test_names_are_told_from_ordinary_words(text, found):
    assert named(text, upper_names()) == found


# Имя - это id до косой черты или значение workflow в with: сами id - обычные слова.
def foreign(text: str, own: str) -> set[str]:
    """Finds what a file of a workflow or of a stage may not name."""
    workflow, _, stage = own.partition(".")
    found = {name for name in re.findall(r"(?<![\w./-])([a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)?)/", text)
             if name.partition(".")[0] in WORKFLOWS}
    found |= {name for name in re.findall(r"\bworkflow: *\"?([a-z][a-z0-9-]*)", text) if name in WORKFLOWS}
    if stage:
        found |= {".stages"} if re.search(r"(?<![\w])\.stages\b", text) else set()
        found |= {name for name in re.findall(r"(?<![\w./-])([a-z][a-z0-9-]*)/", text) if f"{workflow}.{name}" in STAGES}
        # Этап и workflow бывают тезками, полное имя этапа при этом свое.
        return found - {workflow, own, stage}
    return {name for name in found if name.partition(".")[0] != workflow}


@pytest.mark.parametrize("owner", sorted([*WORKFLOWS, *STAGES]))
def test_workflow_names_no_other_workflow_and_stage_no_other_stage(owner):
    workflow, _, stage = owner.partition(".")
    directory = (f"workflows/{workflow}/stages/{stage}" if stage else f"workflows/{workflow}").replace("-", "_")
    found = {path.relative_to(SRC).as_posix(): names for path in files(directory)
             if (names := foreign(path.read_text(encoding="utf-8"), owner))}
    assert not found


# Продукт знает только его расширение.
def test_workflows_name_no_product():
    products = {name for name in EXTENSIONS if name not in MODULES}
    found = {path.relative_to(SRC).as_posix(): names for path in files("workflows")
             if (names := named(path.read_text(encoding="utf-8"), products))}
    assert not found


@pytest.mark.parametrize("own, text, found", [
    ("issue-dev", "gate issue-dev/a and prompt issue-dev.fix/fix", set()),
    ("issue-dev", "prompt: reply.answer/answer", {"reply.answer"}),
    ("issue-dev", "with: {workflow: diagnose}", {"diagnose"}),
    ("issue-dev", "the release branch and a reply of a human, docs/release/notes.md", set()),
    ("issue-dev.fix", "gate issue-dev/a, prompt issue-dev.fix/fix", set()),
    ("issue-dev.fix", "prompt: issue-dev.review/round", {"issue-dev.review"}),
    ("issue-dev.fix", "report: plan/plan", {"plan"}),
    ("issue-dev.fix", 'text: "${{ .stages.review.output.findings }}"', {".stages"}),
    ("issue-dev.fix", "event release.checks/fix.requested", {"release.checks"}),
    ("issue-dev.fix", "a review of the plan", set()),
])
def test_names_of_a_workflow_and_a_stage_are_told_from_words(own, text, found):
    assert foreign(text, own) == found


# Относительный импорт становится абсолютным. Workflow переезжает в проект вместе с пакетом, поэтому свои файлы он
# берет только относительно: каталог - <own> у относительного импорта и свой путь у абсолютного.
def imports(path: Path) -> Iterator[str]:
    """Returns modules a file imports by absolute names."""
    package = path.relative_to(SRC).parent.parts
    package = ("<own>", *package[2:]) if package[:1] == ("workflows",) else package
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package[:len(package) + 1 - node.level] if node.level else ()
            root = ".".join((*base, *filter(None, [node.module])))
            yield from (f"{root}.{alias.name}" for alias in node.names)


def allowed_imports(path: Path) -> tuple[str, ...]:
    layer, owner = path.relative_to(SRC).parts[:2]
    if layer == "core":
        return ("core.",)
    if layer in PARTS:
        return ("core.", f"{layer}.")
    own = "<own>." if layer == "workflows" else f"{layer}.{owner}."
    return ("core.api.", *(f"{part}.api." for part in PARTS), own)


def test_imports_go_down():
    layers = ("core", *PARTS, "modules", "workflows")
    wrong = [f"{path.relative_to(SRC).as_posix()}: {name}" for layer in layers for path in files(layer)
             if path.suffix == ".py" for name in imports(path)
             if name.partition(".")[0] in layers and not name.startswith(allowed_imports(path))]
    assert not wrong


def test_basic_tools_import_only_each_other_and_the_reader_of_texts():
    wrong = [f"{path.name}: {name}" for path in files("core/lib") for name in imports(path)
             if name.partition(".")[0] in ("core", *PARTS) and not f"{name}.".startswith(("core.lib.", "core.messages."))]
    assert not wrong


# The CLI of the core opens to modules through core.api.cli, which is a part of the CLI itself.
CLI_DOOR = {"core/api/__init__.py", "core/api/cli.py"}
# A message with a command is a command line, so its rule parses it through the same door.
COMMAND_IN_A_MESSAGE = "engine/hooks/human_command.py"
COMMAND_LINE = {"cli", "commands"}


def test_services_do_not_import_the_command_line():
    wrong = [f"{name}: {imported}" for path in SRC.glob("*/**/*.py") if (name := path.relative_to(SRC).as_posix()) not in CLI_DOOR
             and not COMMAND_LINE & set(path.relative_to(SRC).parts[:-1])
             for imported in imports(path) if COMMAND_LINE & set(imported.split("."))
             and not (name == COMMAND_IN_A_MESSAGE and imported in ("core.api.cli.Command", "core.api.cli.parse"))]
    assert not wrong


# Предупреждение в stderr - не ответ команды.
def printed(text: str) -> list[int]:
    """Returns the lines that print to stdout."""
    tree = ast.parse(text)
    calls = [node.func for node in ast.walk(tree) if isinstance(node, ast.Call)
             and any(ast.unparse(word) == "file=sys.stderr" for word in node.keywords)]
    return sorted(node.lineno for node in ast.walk(tree) if isinstance(node, (ast.Name, ast.Attribute))
            and ast.unparse(node) in ("print", "sys.stdout") and node not in calls)


def test_services_print_no_answers():
    wrong = [f"{name}:{line}" for path in SRC.glob("*/**/*.py") if (name := path.relative_to(SRC).as_posix()) not in CLI_DOOR
             and not COMMAND_LINE & set(path.relative_to(SRC).parts[:-1]) for line in printed(path.read_text(encoding="utf-8"))]
    assert not wrong
    assert printed("print(1)\nprint(2, file=sys.stderr)\nsys.stdout.write('3')\nsay = print\n") == [1, 3, 4]


def test_nothing_imports_a_file_of_a_command():
    commands = {".".join(path.relative_to(SRC).with_suffix("").parts) for path in SRC.rglob("commands/**/[!_]*.py")}
    wrong = [f"{path.relative_to(SRC).as_posix()}: {name}" for path in SRC.rglob("*.py") for name in imports(path)
             if any(f"{name}.".startswith(f"{command}.") for command in commands)]
    assert commands and not wrong


# What an owner keeps beside its directories: declarations, texts and types.
OF_THE_OWNER = re.compile(r".+\.json|(workflow|stage)\.yaml|messages\.(env|py)|(__init__|types)\.py")


def test_directory_holds_either_files_or_directories():
    # A directory in commands/ is a word of a command, so it stands beside commands; the loader checks their names.
    wrong = [path.relative_to(SRC).as_posix() for layer in ("core", *PARTS, "modules", "workflows")
             for path in sorted((SRC / layer).rglob("*")) if path.is_file() and beside_directories(path)
             and "commands" not in path.relative_to(SRC).parts[:-1] and not OF_THE_OWNER.fullmatch(path.name)]
    assert not wrong


def beside_directories(path: Path) -> bool:
    return any(item.is_dir() and item.name != "__pycache__" for item in path.parent.iterdir())


ADAPTER = "core/storage/database.py"
SQL = re.compile(r"\b(SELECT\s.+\sFROM|INSERT\s(OR\s\w+\s)?INTO|UPDATE\s\w+\sSET|DELETE\sFROM|(CREATE|DROP|ALTER)\s(TABLE|INDEX|VIEW)|"
                 r"PRAGMA|BEGIN\sIMMEDIATE|VACUUM)\b", re.DOTALL)


def outside_the_adapter() -> Iterator[tuple[str, Path]]:
    for path in sorted(SRC.rglob("*")):
        name = path.relative_to(SRC).as_posix()
        if path.is_file() and "__pycache__" not in path.parts and not name.startswith(ADAPTER):
            yield name, path


def test_only_the_adapter_knows_the_database():
    names = re.compile(r"sqlite|\b(run|state)\.db\b", re.IGNORECASE)
    wrong = [name for name, path in outside_the_adapter() for text in [path.read_text(encoding="utf-8")]
             if SQL.search(text) or names.search(text)]
    wrong += [name for name, path in outside_the_adapter() if path.suffix == ".py"
              and any(imported.partition(".")[0] == "sqlite3" for imported in imports(path))]
    assert not wrong
    assert SQL.search((SRC / ADAPTER).read_text(encoding="utf-8"))


def test_storage_is_opened_by_services_only_and_its_adapter_is_chosen_once():
    found = {name: imported for name, path in outside_the_adapter() if path.suffix == ".py" for imported in imports(path)
             if imported.startswith("core.storage.") and not name.startswith("core/storage/")}
    services = ("core/install/sync_records.py", *(f"{part}/journal/" for part in PARTS))
    assert found and not {name for name in found if not name.startswith(services)}
    chosen = [name for name, path in outside_the_adapter() if path.suffix == ".py"
              and any(imported.startswith("core.storage.database.") for imported in imports(path))]
    assert chosen == ["core/storage/__init__.py"]
