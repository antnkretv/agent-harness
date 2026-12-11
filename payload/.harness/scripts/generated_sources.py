import fnmatch
from pathlib import Path
import re

from ci_common import IGNORED, ROOT, generated_path, git_run, ignored_path, kit_owned, rule_setting

VENDORED = (".specify/",)


def authored(path: str, owned: set[str], patterns: list[str] = ()) -> bool:
    return not (path in owned or generated_path(path)
                or path.startswith(VENDORED)
                or any(fnmatch.fnmatch(path, pattern) for pattern in patterns))


def authored_files(fork: str, cwd: str | Path = ROOT) -> list[str]:
    owned, exclude = kit_owned(), rule_setting("pr-size", "exclude")
    changed = git_run("diff", "--name-only", "-M", "-z", fork, cwd=str(cwd)).stdout.split("\0")
    return [path for path in changed if path and authored(path, owned, exclude)]


def generated(path: str) -> bool:
    if ignored_path(path, IGNORED):
        return True
    if not path.endswith(".cs"):
        return False
    file = Path(ROOT, path)
    if file.name.endswith("ModelSnapshot.cs"):
        source = file.read_text(encoding="utf-8")
        return bool(re.search(r"class\s+\w+\s*:\s*ModelSnapshot\b", source) and "[DbContext(typeof(" in source)
    if not re.fullmatch(r"\d{14}_.+(?:\.Designer)?\.cs", file.name):
        return False
    stem = file.name.removesuffix(".Designer.cs").removesuffix(".cs")
    designer = file.with_name(stem + ".Designer.cs")
    body = file.with_name(stem + ".cs")
    if not designer.is_file() or not body.is_file():
        return False
    metadata = designer.read_text(encoding="utf-8")
    return (f'[Migration("{stem}")]' in metadata and "[DbContext(typeof(" in metadata
            and bool(re.search(r"class\s+\w+\s*:\s*Migration\b", body.read_text(encoding="utf-8"))))
