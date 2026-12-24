from __future__ import annotations

import functools
import os
import re
import subprocess
from pathlib import Path

from installer.catalog import owner
from installer.resources import CATALOG
from installer.verify import QUIET

from .catalog_checks import catalog_paths
from .context import KIT, REFERENCE, TREES, catalog, msg


def git(*args: str, cwd: Path = KIT) -> str:
    """Git по умолчанию от каталога комплекта: пути состава не зависят от того, где лежит checkout."""
    done = subprocess.run(["git", *args], cwd=cwd, env={**os.environ, **QUIET}, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if done.returncode:
        raise SystemExit(msg("kit_git_failed", " ".join(args), done.stderr.strip()))
    return done.stdout


def source_files(*patterns: str) -> tuple[str, ...]:
    """Файлы репозитория по правилам .gitignore: кеш интерпретатора и выход сборки в состав не входят."""
    listed = git("ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *patterns).split("\0")
    return tuple(sorted(path for path in listed if path and (KIT / path).is_file()))


@functools.cache
def tree_files() -> tuple[str, ...]:
    return source_files(*TREES)


def syntax_problems() -> list[str]:
    """Идет до остальных проверок: они разбирают и импортируют эти же файлы и на битом падают с трассировкой."""
    problems = []
    for path in source_files("*.py"):
        try:
            compile((KIT / path).read_bytes(), path, "exec", dont_inherit=True)
        except SyntaxError as error:
            problems.append(msg("kit_syntax", path, error.lineno or 1, error.msg))
    return problems


def leak_rules(kit: dict) -> list[tuple[re.Pattern[str], tuple[str, ...]]]:
    """Путь каталога комплекта на машине сборки - след везде. Имя технологии законно в каталоге и в файлах
    расширения, которое ее несет (modules правила)."""
    rules = [(re.compile(re.escape(str(KIT))), ())]
    for rule in kit["leaks"]:
        allow = list(rule.get("allow", []))
        if rule.get("modules"):
            # Справочник параметров - человеческая копия каталога: имена расширений законны и в нем.
            allow += [CATALOG, REFERENCE, "payload/.harness/reference/" + REFERENCE.rsplit("/", 1)[1]]
            allow += ["payload/" + path for path, meta in kit["files"].items() if owner(meta) in rule["modules"]]
        try:
            pattern = re.compile(rule["pattern"])
        except (re.error, OverflowError) as error:
            raise SystemExit(msg("kit_leak_pattern", rule["pattern"], error)) from None
        rules.append((pattern, tuple(allow)))
    return rules


def module_mask(modules: dict) -> re.Pattern[str]:
    """Пути модулей каталога: путь называет модуль, а не технологию или каталог проекта, и правилу следа не виден."""
    paths = sorted((path for path in catalog_paths(modules) if "/" in path), key=len, reverse=True)
    return re.compile(r"(?<![\w/-])(?:" + "|".join(map(re.escape, paths)) + r")(?![\w-])")


def leaks(rules: list[tuple[re.Pattern[str], tuple[str, ...]]], tree: Path, paths: list[str]) -> list[str]:
    mask = module_mask(catalog())
    problems = []
    for relative in paths:
        try:
            text = mask.sub("", (tree / relative).read_text(encoding="utf-8"))
        except (UnicodeDecodeError, OSError):
            continue
        for pattern, allow in rules:
            if relative.startswith(allow) or not pattern.search(text):
                continue
            problems += [f"{relative}:{number}: {pattern.pattern}: {line.strip()[:100]}"
                         for number, line in enumerate(text.splitlines(), 1) if pattern.search(line)]
    return problems
