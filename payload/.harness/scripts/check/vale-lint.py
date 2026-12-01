#!/usr/bin/env python3
"""Vale-линт реестров текста с общими исключениями и порогом.

    ./.harness/hooks/python.cmd .harness/scripts/check/vale-lint.py                 # изменения против базы
    ./.harness/hooks/python.cmd .harness/scripts/check/vale-lint.py --all           # все отслеживаемые реестры
    ./.harness/hooks/python.cmd .harness/scripts/check/vale-lint.py --docs          # координаты строк живых документов
    ./.harness/hooks/python.cmd .harness/scripts/check/vale-lint.py --files a/messages.env b/ru.json

Vale проверяет только реестры текста, который видит пользователь или оператор, по точным шаблонам
имен: значения `messages.env` и словарей интерфейса `prose/vale.localeDictionaries`, а также классы
сообщений C# `*LogMessages.cs`, `*ErrorMessages.cs`, `*UserMessages.cs` и `*MetricMessages.cs`, которым
секция `.vale.ini` проекта назначает представление `View`. Значения реестров гейт подает Vale на stdin
с расширением `.messages.txt`: это внутренний формат, файлов с таким именем в дереве нет. Раздел
`.vale.ini` шире этих шаблонов - отказ гейта. Документы Markdown, сообщения коммитов, тексты для
поставщика кода, комментарии кода и прочие файлы `.txt` и `.md` Vale не читает.
Координаты строк в живых документах проверяет скрипт без Vale.

По умолчанию проверяется дифф, а дифф, задевший вход гейта, проверяет все реестры: вход - сам
гейт, глоссарий и поле `inputs` записи `prose` реестра. `--scope` читает пути со stdin и
печатает `run`, если гейт нужен этим путям, иначе пусто.
"""

from __future__ import annotations
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401
import code_text  # noqa: E402

import argparse  # noqa: E402
import fnmatch  # noqa: E402
import functools  # noqa: E402
import json  # noqa: E402
import posixpath  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402

from ci_common import (  # noqa: E402
    GLOSSARY,
    LIVE_DOC_PREFIXES,
    ROOT,
    base_ref,
    changed_files,
    generated,
    git,
    listed,
    glossary_patterns,
    get_list,
    machine_text,
    modules,
    msg,
    payload,
    setting,
)

BLOCKING_LEVEL = "warning"

COORDINATE_SUFFIXES = (
    "cs|ts|tsx|js|jsx|mjs|cjs|vue|json|yml|yaml|sh|bash|ps1|psm1|py|toml|ini"
    "|csproj|sln|sql|razor|http|css|scss|md|html|txt"
)
LINE_NUMBERS = r":\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*"
COORDINATE = re.compile(
    "(?P<coord>"
    rf"[A-Za-z0-9_][A-Za-z0-9_./-]*\.(?:{COORDINATE_SUFFIXES}){LINE_NUMBERS}"
    rf"|[A-Za-z0-9_$/-]+\.[A-Z][A-Za-z0-9_]*{LINE_NUMBERS}"
    rf"|(?P<bare>`{LINE_NUMBERS}`)"
    r")(?![\d\w])"
)


GLOSSARY_RULES = {
    "Glossary": (True, setting("prose/vale", "glossaryLevel", "suggestion"), "~registry"),
    "RegistryGlossary": (True, "warning", "registry"),
    "UserGlossary": (False, "warning", "registry"),
}
REGISTRY_FILES = ("messages.env", *setting("prose/vale", "localeDictionaries", []))
REGISTRY_CLASSES = ("*LogMessages.cs", "*ErrorMessages.cs", "*UserMessages.cs", "*MetricMessages.cs")
VALUES_FORMAT = ".messages.txt"


def quoted(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def glossary_rule(swaps: dict[str, str], level: str, scope: str) -> str | None:
    if not swaps:
        return None
    lines = [
        "extends: substitution",
        "message: " + quoted(msg("vale_glossary_rule", "%s", "%s")),
        "level: " + level,
        "scope: " + scope,
        "ignorecase: true",
        "nonword: true",
        "swap:",
        *(f"  {quoted(pattern)}: {quoted(term)}" for pattern, term in swaps.items()),
    ]
    return "\n".join(lines) + "\n"


def glossary_rules() -> dict[str, str | None]:
    path = os.path.join(ROOT, GLOSSARY)
    text = ""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    swaps = {
        everywhere: {pattern: term for _, pattern, term in glossary_patterns(text, everywhere=everywhere)}
        for everywhere in (True, False)
    }
    return {
        ".vale/styles/HumanizedText/" + name + ".yml": glossary_rule(swaps[everywhere], level, scope)
        for name, (everywhere, level, scope) in GLOSSARY_RULES.items()
    }


def glossary_rule_current() -> bool:
    for relative, expected in glossary_rules().items():
        path = os.path.join(ROOT, relative)
        if not os.path.exists(path):
            if expected is not None:
                return False
        else:
            with open(path, encoding="utf-8") as handle:
                if handle.read() != expected:
                    return False
    return True


def write_glossary_rule() -> None:
    for relative, expected in glossary_rules().items():
        path = os.path.join(ROOT, relative)
        if expected is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(expected)
        say(msg("vale_glossary_written", relative, expected.count("\n  ") if expected else 0))


def say(message: str) -> None:
    print(f"vale-lint: {message}", file=sys.stderr)


def find_vale() -> str | None:
    explicit = os.environ.get("VALE_BIN")
    if explicit and os.path.isfile(explicit) and os.access(explicit, os.X_OK):
        return explicit
    found = shutil.which("vale")
    if found:
        return found
    fallback = os.path.expanduser("~/.local/bin/vale")
    if os.path.isfile(fallback) and os.access(fallback, os.X_OK):
        return fallback
    return None


def gate_inputs() -> tuple[str, ...]:
    record = modules().get("prose", {})
    return tuple(item for item in (record.get("gate"), GLOSSARY, *record.get("inputs", [])) if item)


def touches_inputs(paths: list[str]) -> bool:
    return any(path == item or item.endswith("/") and path.startswith(item) for path in paths for item in gate_inputs())


def live_doc(path: str) -> bool:
    return path.startswith(LIVE_DOC_PREFIXES) and path.endswith(".md")


def checked(path: str) -> bool:
    return registry_path(path) or view_path(path) or live_doc(path)


def gate_needed(paths: list[str]) -> bool:
    return touches_inputs(paths) or any(checked(path) for path in paths)


def tracked_files() -> list[str]:
    return [p for p in listed() if checked(p)]


def lint_coordinates(paths: list[str]) -> list[dict]:
    alerts: list[dict] = []
    for path in paths:
        if not live_doc(path):
            continue
        with open(os.path.join(ROOT, path), encoding="utf-8", errors="replace") as handle:
            text = handle.read()
        fenced = False
        for number, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("```"):
                fenced = not fenced
                continue
            if fenced:
                continue
            anchored = False
            for found in COORDINATE.finditer(line):
                if found.group("bare") and not anchored:
                    continue
                anchored = True
                alerts.append({
                    "File": path,
                    "Line": number,
                    "Span": [found.start("coord") + 1],
                    "Severity": "error",
                    "Message": (msg("vale_line_coordinate", found.group('coord'))),
                })
    return alerts


def registry_path(path: str) -> bool:
    return os.path.basename(path) in REGISTRY_FILES


def registry_class(path: str) -> bool:
    return any(fnmatch.fnmatchcase(posixpath.basename(path), pattern) for pattern in REGISTRY_CLASSES)


def view_path(path: str) -> bool:
    return registry_class(path) and any(viewed_by(path, glob) for glob in view_globs())


def selectable(paths: list[str]) -> list[str]:
    picked = []
    vendored = tuple(".agents/skills/" + name + "/" for name in get_list("docs.vendoredSkills", []))
    for path in paths:
        if not checked(path):
            continue
        if path.startswith(vendored) or (machine_text(path) and not registry_path(path)) or generated(path) or payload(path):
            continue
        if not os.path.isfile(os.path.join(ROOT, path)):
            continue
        picked.append(path)
    return picked


def run_vale(vale: str, args: list[str], stdin_text: str | None = None) -> str:
    result = subprocess.run(
        [vale, *args],
        cwd=ROOT,
        capture_output=True,
        input=None if stdin_text is None else stdin_text.encode("utf-8"),
        check=False,
    )
    stdout, stderr = result.stdout.decode("utf-8"), result.stderr.decode("utf-8", "replace")
    if result.returncode not in (0, 1):
        print(msg("vale_runtime_failed", stdout or stderr), file=sys.stderr)
        raise SystemExit(2)
    return stdout


def alerts_from(output: str) -> list[dict]:
    decoder = json.JSONDecoder()
    merged: dict[str, list] = {}
    index = 0
    while index < len(output):
        while index < len(output) and output[index].isspace():
            index += 1
        if index >= len(output):
            break
        obj, index = decoder.raw_decode(output, index)
        for name, items in obj.items():
            merged.setdefault(name, []).extend(items)
    flat = []
    for name, items in merged.items():
        for item in items:
            item["File"] = name.replace(os.sep, "/")
            flat.append(item)
    return flat


LEVEL_ORDER = {"suggestion": 0, "warning": 1, "error": 2}
SCAN_LEVEL = "--minAlertLevel=suggestion"
VALE_COMMAND_LIMIT = 24_000 if os.name == "nt" else 100_000


def blocking(alert: dict) -> bool:
    return LEVEL_ORDER.get(alert["Severity"], 2) >= LEVEL_ORDER[BLOCKING_LEVEL]


def vale_batches(vale: str, options: list[str], paths: list[str]) -> list[list[str]]:
    batches: list[list[str]] = []
    batch: list[str] = []
    for path in paths:
        candidate = [*batch, path]
        command = subprocess.list2cmdline([vale, *options, *candidate])
        if batch and len(command) > VALE_COMMAND_LIMIT:
            batches.append(batch)
            batch = [path]
        else:
            batch = candidate
    if batch:
        batches.append(batch)
    return batches


def lint_registries(vale: str, paths: list[str]) -> list[dict]:
    if not paths:
        return []
    lines, locations = [], {}
    machine = get_list("policies.text.machineMessages", [], file="methodology.json")
    glossary_exceptions = {
        (entry["path"], entry["key"], entry["value"])
        for entry in setting("prose/vale", "glossaryValueExceptions", [])
    }
    for path in paths:
        with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
            text = handle.read()
        line, previous = 1, 0
        try:
            for key, value, offset in code_text.registry_entries(path, text):
                line += text.count("\n", previous, offset)
                previous = offset
                if path.endswith(".env") and key in machine:
                    continue
                locations[len(lines) + 1] = (path, key, line, value)
                lines.extend((re.sub(r"\s+", " ", value), ""))
        except ValueError as error:
            return [{"File": path, "Line": 1, "Span": [1], "Severity": "error",
                     "Message": msg("vale_registry_unread", error)}]
    if not lines:
        return []
    output = run_vale(vale, ["--ext", VALUES_FORMAT, SCAN_LEVEL, "--output=JSON"],
                         stdin_text="\n".join(lines))
    alerts = []
    for alert in alerts_from(output):
        line = alert["Line"]
        path, key, source_line, value = locations.get(line, locations.get(line - 1, next(iter(locations.values()))))
        if alert.get("Check") == "HumanizedText.Glossary" and (path, key, value) in glossary_exceptions:
            continue
        alert.update(File=path, Line=source_line, Span=[1],
                     Message=msg("value_pair", key, alert["Message"]))
        alerts.append(alert)
    return alerts


def report(alerts: list[dict], files: list[str]) -> int:
    if not alerts:
        say(msg("gate_clean", len(files)))
        return 0

    alerts.sort(key=lambda a: (a["File"], a["Line"]))
    blocked = [a for a in alerts if blocking(a)]
    advised = [a for a in alerts if a not in blocked]

    def show(items: list[dict]) -> None:
        for alert in items:
            print(f"{alert['File']}:{alert['Line']}:{alert['Span'][0]}: {alert['Severity']}: {alert['Message']}")

    if advised:
        print(msg("vale_advice_title"))
        show(advised)
        if blocked:
            print()

    if not blocked:
        say(msg("vale_advice_only", len(advised)))
        return 0

    show(blocked)

    hint = msg("vale_hint")
    if any(live_doc(a["File"]) for a in blocked):
        hint += msg("vale_hint_live_doc")
    files_hit = len({a["File"] for a in blocked})
    print("\n" + msg("vale_failed", len(blocked), files_hit, hint), file=sys.stderr)
    return 1


@functools.cache
def config_sections() -> tuple[tuple[str, tuple[str, ...]], ...]:
    try:
        with open(os.path.join(ROOT, ".vale.ini"), encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return ()
    found: list[tuple[str, list[str]]] = []
    for line in text.splitlines():
        header = re.fullmatch(r"\[(.+)\]", line.strip())
        if header:
            found.append((header.group(1), []))
        elif found and line.strip() and not line.lstrip().startswith(("#", ";")):
            found[-1][1].append(line.strip())
    return tuple((section, tuple(lines)) for section, lines in found)


@functools.cache
def view_globs() -> tuple[str, ...]:
    return tuple(glob for section, lines in config_sections() if any(re.match(r"View\s*=", line) for line in lines)
                 for glob in expand(section))


def registry_glob(glob: str) -> bool:
    name = glob.rsplit("/", 1)[-1]
    if name == "*" + VALUES_FORMAT or name in REGISTRY_CLASSES:
        return True
    return not any(char in name for char in "*?[") and registry_class(name)


def broad_sections() -> list[str]:
    return [section for section, _ in config_sections()
            if section != "formats" and not all(registry_glob(glob) for glob in expand(section))]


def viewed_by(path: str, glob: str) -> bool:
    if glob.startswith("**/"):
        return fnmatch.fnmatch(path, glob[3:]) or fnmatch.fnmatch(path, "*/" + glob[3:])
    return fnmatch.fnmatch(path, glob)


def expand(glob: str) -> list[str]:
    match = re.search(r"\{([^{}]*)\}", glob)
    if not match:
        return [glob]
    return [item for part in match.group(1).split(",")
            for item in expand(glob[:match.start()] + part + glob[match.end():])]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--all", action="store_true", help="все отслеживаемые реестры текста и живые документы")
    scope.add_argument("--docs", action="store_true", help="координаты строк всех живых документов: перенос документации под включенный модуль")
    scope.add_argument("--files", nargs="+", metavar="PATH", help="явный список файлов")
    parser.add_argument("--base", help="база сравнения для режима изменений")
    parser.add_argument("--worktree", action="store_true", help="добавить незакоммиченные изменения")
    parser.add_argument("--glossary", action="store_true", help="собрать правило Vale из колонки проверки глоссария")
    parser.add_argument(
        "--scope",
        action="store_true",
        help="run, если гейт нужен путям из stdin, иначе пусто - для отбора гейта в хуках и конвейере",
    )
    args = parser.parse_args()

    if args.scope:
        print("run" if gate_needed([line.strip() for line in sys.stdin if line.strip()]) else "")
        return 0

    if args.glossary:
        write_glossary_rule()
        return 0

    if not glossary_rule_current():
        print(msg("vale_glossary_stale", ", ".join(GLOSSARY_RULES), GLOSSARY), file=sys.stderr)
        return 1

    broad = [] if args.docs else broad_sections()
    if broad:
        print(msg("vale_section_broad", ", ".join(f"[{section}]" for section in broad),
                  ", ".join(("**/*" + VALUES_FORMAT, *REGISTRY_CLASSES))), file=sys.stderr)
        return 1

    vale = find_vale()

    if args.all or args.docs:
        candidates = [path for path in tracked_files() if args.all or live_doc(path)]
    elif args.files:
        candidates = args.files
    else:
        base = base_ref(args.base)
        if not base:
            say(msg("gate_no_base"))
            return 0
        candidates = changed_files(base, args.worktree)
        if touches_inputs(candidates):
            say(msg("vale_inputs_changed"))
            candidates = tracked_files()

    files = selectable(candidates)
    if not files:
        return 0

    values = [p for p in files if registry_path(p)]
    viewed = [p for p in files if view_path(p)]

    alerts: list[dict] = lint_coordinates(files)
    if not vale:
        if values or viewed:
            say(msg("vale_no_binary"))
        return report(alerts, files)

    options = [SCAN_LEVEL, "--output=JSON"]
    for chunk in vale_batches(vale, options, viewed):
        alerts.extend(alerts_from(run_vale(vale, [*options, *chunk])))
    alerts.extend(lint_registries(vale, values))

    return report(alerts, files)


if __name__ == "__main__":
    sys.exit(main())
