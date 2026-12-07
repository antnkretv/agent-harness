from __future__ import annotations

import ast
import functools
import runpy

from .context import KIT, SHIPPED, msg
from .source import git, tree_files


@functools.cache
def comment_parser():
    """Разбор комментариев - гейта комментариев из payload: проверка не держит второй разбор языков."""
    scripts = KIT / "payload" / ".harness" / "scripts"
    runpy.run_path(str(scripts / "script_paths.py"))
    import comment_scan

    return comment_scan


@functools.cache
def help_gate():
    """Запрет литерала справки CLI - правило гейта текстов кода из payload: охват - и код комплекта вне payload."""
    comment_parser()
    import code_text

    return code_text


def comment_problems(kit: dict) -> list[str]:
    """Комментарий файла комплекта мерит тот же гейт, что код проекта: в проекте слой комплекта гейт пропускает."""
    parser = comment_parser()
    problems = [msg("kit_comment", path, number, rule, message)
                for path in [*SHIPPED, *tree_files()] if not path.startswith("payload/.specify/")
                for number, rule, message in parser.inspect(path)]
    for path in git("ls-files", "-z", "--", "*.py", ":!payload").split("\0")[:-1]:
        text = (KIT / path).read_text(encoding="utf-8")
        problems += [msg("kit_help_literal", v.path, v.line, v.rule, v.snippet)
                     for v in help_gate().help_literals(path, text, ast.parse(text))]
    return problems
