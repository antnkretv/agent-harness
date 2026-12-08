from __future__ import annotations

KIT_LINK = ".harness/kit"
KIT_PLACES = ((".harness/", ""), (".agents/skills/", "skills/"), (".agents/rules/", "rules/"), (".specify/", "specify/"),
              (".vale/styles/", "vale/styles/"), (".githooks/", "githooks/"))
LINK_DEPTH = {".agents/skills/": 1, ".agents/rules/": 1, ".specify/memory/": 1, ".specify/": 1, ".vale/styles/": 2}
GITHOOKS = KIT_LINK + "/githooks"
GITHOOKS_TASK = GITHOOKS + "/task"


def kit_place(path: str) -> str:
    return next(folder + path[len(prefix):] for prefix, folder in KIT_PLACES if path.startswith(prefix))


def kit_path(path: str) -> str:
    return f"{KIT_LINK}/{kit_place(path)}"


def link_of(path: str) -> str:
    for prefix, depth in LINK_DEPTH.items():
        if path.startswith(prefix):
            return prefix + "/".join(path[len(prefix):].split("/")[:depth])
    return ""


def visible_path(path: str) -> str:
    if link_of(path):
        return path
    return kit_path(path) if any(path.startswith(prefix) for prefix, _ in KIT_PLACES) else path


def source_of(path: str) -> str:
    if not path.startswith(KIT_LINK + "/"):
        return path
    rest = path[len(KIT_LINK) + 1:]
    return next((prefix + rest[len(folder):] for prefix, folder in KIT_PLACES if folder and rest.startswith(folder)),
                ".harness/" + rest)
