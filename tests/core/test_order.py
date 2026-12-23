"""One order in every file of the kit: public code stands above private code."""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
# Группы кода сверху вниз. В классе VALUE - поля, INIT - __init__, SPECIAL - другие методы с двойным подчеркиванием.
DOCSTRING, IMPORT, VALUE, INIT, SPECIAL, PUBLIC, PRIVATE, ENTRY = GROUPS = range(8)


def executed(node: ast.AST) -> Iterator[str]:
    """Names read when a statement runs: the body of a function or of a lambda waits for its call."""
    if isinstance(node, ast.Name):
        yield node.id
    if isinstance(node, FUNCTION):
        parts = [*node.decorator_list, node.args]
    else:
        parts = [node.args] if isinstance(node, ast.Lambda) else list(ast.iter_child_nodes(node))
    for part in parts:
        yield from executed(part)


def is_entry(node: ast.stmt) -> bool:
    return isinstance(node, ast.If) and "__name__" in executed(node.test)


def loaded(body: list[ast.stmt]) -> set[str]:
    """Functions the body needs while it is loaded, with the functions those call."""
    functions = {node.name: node for node in body if isinstance(node, FUNCTION)}
    # Свое имя в декораторе - не вызов функции, а свойство с записью: @size.setter.
    queue = [name for node in body if not is_entry(node)
             for name in executed(node) if name != getattr(node, "name", None)]
    found: set[str] = set()
    for name in queue:
        if name in functions and name not in found:
            found.add(name)
            queue += [inner for node in functions[name].body for inner in executed(node)]
    return found


def group(node: ast.stmt, needed: set[str]) -> int:
    if isinstance(node, FUNCTION) and node.name not in needed:
        if node.name.startswith("__") and node.name.endswith("__"):
            return INIT if node.name == "__init__" else SPECIAL
        return PRIVATE if node.name.startswith("_") else PUBLIC
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return IMPORT
    return ENTRY if is_entry(node) else VALUE


def by_mention(above: list[ast.stmt], private: list[ast.stmt]) -> list[ast.stmt]:
    """Puts private functions in the order the file names them from top to bottom."""
    left = {node.name: node for node in private}
    queue = [*above]
    for node in queue:
        names = [item for item in ast.walk(node) if isinstance(item, ast.Name)]
        for name in sorted(names, key=lambda item: (item.lineno, item.col_offset)):
            if name.id in left:
                queue.append(left.pop(name.id))
    return [*queue[len(above):], *left.values()]


def ordered(tree: ast.Module | ast.ClassDef) -> list[ast.stmt]:
    """Returns the statements of a file or of a class in their order."""
    needed = loaded(tree.body)
    groups: dict[int, list[ast.stmt]] = {number: [] for number in GROUPS}
    for node in tree.body:
        first = node is tree.body[0] and isinstance(node, ast.Expr)
        groups[DOCSTRING if first else group(node, needed)].append(node)
    if isinstance(tree, ast.Module):
        above = [node for number in range(PRIVATE) for node in groups[number]]
        groups[PRIVATE] = by_mention(above, groups[PRIVATE])
    return [node for number in GROUPS for node in groups[number]]


def label(node: ast.stmt) -> str:
    return getattr(node, "name", None) or ast.unparse(node).splitlines()[0]


def misplaced(text: str) -> list[str]:
    """Names the first statement out of place in the file and in each of its classes, and what belongs there."""
    module = ast.parse(text)
    found = []
    for tree in (module, *(node for node in ast.walk(module) if isinstance(node, ast.ClassDef))):
        pairs = zip(tree.body, ordered(tree), strict=True)
        wrong = next(((node, right) for node, right in pairs if node is not right), None)
        if wrong:
            found.append(f"{wrong[0].lineno}: {label(wrong[0])} in the place of {label(wrong[1])}")
    return found


def test_public_code_stands_above_private():
    assert not [f"{path.relative_to(SRC).as_posix()}:{found}" for path in sorted(SRC.rglob("*.py"))
                for found in misplaced(path.read_text(encoding="utf-8"))]


@pytest.mark.parametrize("text, found", [
    ("def _a(): pass\ndef b(): _a()", ["1: _a in the place of b"]),
    ("def b(): pass\nX = 1", ["1: b in the place of X = 1"]),
    ("def b(): _d(), _c()\ndef _c(): pass\ndef _d(): pass", ["2: _c in the place of _d"]),
    ("class A:\n def _b(self): pass\n def c(self): pass\n def __init__(self): pass", ["2: _b in the place of __init__"]),
    ("def _b(): pass\ndef _a(): _b()\nX = _a()\ndef c(): pass", []),
    ("def _a(f): return f\n@_a\ndef b(): pass", []),
    ("def _a(): pass\ndef b(x=_a()): pass", []),
    ("def _a(): pass\nX = lambda: _a()\ndef b(): pass", ["1: _a in the place of X = lambda: _a()"]),
    ("class A:\n @property\n def b(self): pass\n @b.setter\n def b(self, v): pass\n def __eq__(self, o): pass",
     ["3: b in the place of __eq__"]),
    ("def main(): _a()\ndef _a(): pass\nif __name__ == '__main__':\n main()", []),
])
def test_only_what_loading_needs_stands_above(text, found):
    assert misplaced(text) == found
