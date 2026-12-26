"""Paths of hook events and calls as the diff names them."""

from pathlib import Path


# Последнее звено не раскрывается: в диффе стоит сама ссылка.
def inside(workdir: str, path: str) -> str | None:
    """Returns a path from the root of a working copy, nothing for a path outside of it."""
    root = Path(workdir).resolve()
    place = root / path
    real = place.parent.resolve() / place.name
    return real.relative_to(root).as_posix() if real.is_relative_to(root) else None


# В .ah/ лежат отчеты и другие файлы запуска, а не изменение задачи.
def project_file(workdir: str, path: str) -> str | None:
    """Returns the path of a file a task may change, nothing for other files."""
    found = inside(workdir, path)
    return None if found is None or found.startswith(".ah/") else found
