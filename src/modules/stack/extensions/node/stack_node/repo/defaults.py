"""Commands of an app by the scripts of its package.json."""

import re

from .packages import scripts

# Умолчание настройки зовет скрипт с именем роли.
_SCRIPTS = {"build": r"build|build:.+", "test": r"test|test:unit", "lint": r"lint", "format": r"format:check",
            "architecture": r"lint:architecture"}
_LONG = re.compile(r"(?:^|:)(?:e2e|integration|acceptance|smoke)(?::|$)")


def own(path: str) -> dict[str, str]:
    """Returns settings with commands that differ from the defaults."""
    return {role: f"npm run {script}" for role, script in _chosen(path).items() if script != role}


def absent(path: str) -> list[str]:
    """Returns roles of the presets without a script."""
    return [role for role in ("build", "test") if role not in _chosen(path)]


def long_tests(path: str) -> list[str]:
    """Returns commands of long tests."""
    return [f"npm run {name}" for name in scripts(path) if _LONG.search(name)]


def _chosen(path: str) -> dict[str, str]:
    """Returns the script of each role that has one."""
    names = sorted(scripts(path), key=lambda name: name not in _SCRIPTS)
    found = {role: next((name for name in names if re.fullmatch(pattern, name)), None) for role, pattern in _SCRIPTS.items()}
    return {role: name for role, name in found.items() if name}
