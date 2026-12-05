from __future__ import annotations

import ast

from .context import KIT, msg
from .source import tree_files

LIB = "payload/.harness/lib/"
COMMON = "payload/.harness/scripts/ci_common.py"
OWNERS = {"git": (LIB + "git_command.py",), "git_run": (LIB + "git_command.py",),
          "msg": (LIB + "platform_messages.py", COMMON), "say": (LIB + "platform_messages.py",),
          "warn": (COMMON,), "fail": (COMMON,), "file_hash": (COMMON,)}
LOADER = "payload/.harness/ah.py"
COPIES = {"payload/.harness/hooks/dispatch.py": LOADER}
APART = (LOADER, *COPIES, "payload/.harness/utils/mcp-stand/")
PROCESS = {"run", "Popen", "call", "check_call", "check_output"}


def shared(tree: ast.Module) -> dict[str, ast.stmt]:
    found = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found[node.name] = node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            found.update((target.id, node) for target in targets if isinstance(target, ast.Name))
    return {name: node for name, node in found.items() if name in OWNERS}


def git_calls(tree: ast.Module) -> list[int]:
    return [node.lineno for node in ast.walk(tree) if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute) and node.func.attr in PROCESS and node.args
            and isinstance(node.args[0], (ast.List, ast.Tuple)) and node.args[0].elts
            and isinstance(node.args[0].elts[0], ast.Constant) and node.args[0].elts[0].value == "git"]


def wrapper_problems() -> list[str]:
    """Общая обертка скриптов комплекта живет у одного владельца из OWNERS: копия расходится с ним молча.
    Git запускает только git_command. Загрузчик и стенд MCP работают без lib/; вход хуков отвечает и при
    сломанном загрузчике, поэтому держит копию, сверенную с загрузчиком."""
    sources = [path for path in tree_files() if path.startswith("payload/") and path.endswith(".py")]
    trees = {path: ast.parse((KIT / path).read_text(encoding="utf-8")) for path in sources}
    problems = []
    for path, tree in trees.items():
        if path.startswith(APART):
            for name, node in shared(tree).items():
                source = COPIES.get(path)
                kept = shared(trees[source]).get(name) if source else node
                if kept is None or ast.dump(kept) != ast.dump(node):
                    problems.append(msg("kit_wrapper_drift", path, node.lineno, name, source))
            continue
        problems += [msg("kit_wrapper_copy", path, node.lineno, name, ", ".join(OWNERS[name]))
                     for name, node in shared(tree).items() if path not in OWNERS[name]]
        if path != OWNERS["git"][0]:
            problems += [msg("kit_wrapper_git", path, line, OWNERS["git"][0]) for line in git_calls(tree)]
    return problems
