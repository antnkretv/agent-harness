"""Boundaries of the kit: a lower layer neither imports nor names an upper one."""

# Имена берутся из самого выпуска.

import ast
import json
import re
import sys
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
# A string that is exactly a name would look up a module, so each one is listed with its file.
CORE_STRINGS = {
    ("core/context/git.py", "git"),              # program
    ("core/config/machine.py", "tools"),         # cache directory
    ("core/config/programs.py", "tools"),        # section of an extension
    ("core/config/machine.py", "linux"),         # platform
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


@pytest.mark.parametrize("directory", ["core", *PARTS])
def test_lower_layers_take_no_data_of_a_workflow_by_name(directory):
    found = {path.relative_to(SRC).as_posix(): names for path in files(directory) if (names := taken(path.read_text(encoding="utf-8")))}
    assert not found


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


def test_third_party_library_is_imported_only_by_its_wrapper():
    known = {"core", *PARTS, "modules", "<own>", *sys.stdlib_module_names}
    assert {path.relative_to(SRC).as_posix() for path in SRC.rglob("*.py") for name in imports(path)
            if name.partition(".")[0] not in known} == {"core/lib/yaml.py"}
