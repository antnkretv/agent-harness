from __future__ import annotations

import ast
import functools
import io
import re
import runpy
import tokenize

from installer.render import payload_scripts

from .context import KIT, SHIPPED, msg
from .source import git, tree_files

TOOL_COMMENT = re.compile(r"(?:harness|project):(?:begin|end)\b|^(?:-\*-|pragma|ruff:|fmt:|isort:|mypy:|pyright:|requires\s|"
                          r"yaml-language-server:)", re.IGNORECASE)
LINE_COMMENT = {("#", ";"): (".ini", ".editorconfig"),
                ("#",): (".env", ".gitattributes", ".gitignore", ".dockerignore"),
                ("<!--",): (".props", ".targets", ".csproj")}


@functools.cache
def comment_parser():
    """Разбор комментариев - гейта комментариев из payload: проверка не держит второй разбор языков."""
    scripts = KIT / "payload" / ".harness" / "scripts"
    runpy.run_path(str(scripts / "script_paths.py"))
    import comment_scan

    return comment_scan


def tool_comment(body: str) -> bool:
    return bool(comment_parser().DIRECTIVE.match(body) or TOOL_COMMENT.search(body))


def python_comments(text: str) -> list[int]:
    found = [token.start[0] for token in tokenize.generate_tokens(io.StringIO(text).readline)
             if token.type == tokenize.COMMENT and not token.string.startswith("#!")
             and not tool_comment(token.string.lstrip("#").strip())]
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body \
                and ast.get_docstring(node, clean=False) is not None:
            found.append(node.body[0].lineno)
    return found


def comments(path: str, text: str) -> list[int]:
    if path.endswith(".py"):
        return python_comments(text)
    for markers, suffixes in LINE_COMMENT.items():
        if path.endswith(suffixes):
            return [number for number, line in enumerate(text.splitlines(), start=1) if line.lstrip().startswith(markers)
                    and not tool_comment(line.strip().lstrip("#;").removeprefix("<!--").strip())]
    parser = comment_parser()
    if not parser.family(path, text):
        return []
    printed = parser.help_lines(text)
    return sorted(parser.pragma_lines(text)) + [number for number, body, _kind in parser.comment_lines(path, text)
                                                if number not in printed and not tool_comment(body)]


def comment_problems(kit: dict) -> list[str]:
    problems = []
    for path in [*SHIPPED, *tree_files()]:
        if path.startswith("payload/.specify/"):
            continue
        try:
            text = (KIT / path).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        found = comments(path, text)
        if found:
            problems.append(msg("kit_commented", path, min(found)))
    return problems


def help_problems() -> list[str]:
    """Справка CLI кода комплекта вне payload - из реестра: установленный проект этот код не проверяет."""
    payload_scripts(KIT)
    import code_text

    listed = git("ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.py").decode("utf-8").split("\0")
    found = []
    for path in sorted({path for path in listed if path and not path.startswith("payload/") and (KIT / path).is_file()}):
        text = (KIT / path).read_text(encoding="utf-8")
        found += [msg("kit_help_literal", v.path, v.line, v.rule, v.snippet) for v in code_text.help_literals(path, text, ast.parse(text))]
    return found
