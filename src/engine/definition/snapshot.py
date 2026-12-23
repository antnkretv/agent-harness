"""Files of a workflow a run goes by, whatever has happened to them since it started."""

from collections.abc import Iterator, Mapping
from pathlib import Path

from core.config.effective import Config
from core.registry.declarations import Owner

from .owners import name_of, owners

WORKFLOW = "workflow.yaml"


# Пути - от каталога workflow: этап проекта рядом со встроенным workflow лежит в другом каталоге.
def files(workflow: Owner, stages: Iterator[Owner | None]) -> dict[str, Path]:
    """Returns the files of a workflow and of its stages by their path in the snapshot."""
    found = {WORKFLOW: workflow.dir / WORKFLOW}
    for stage in stages:
        if stage:
            found[_path(name_of(stage.dir))] = stage.dir / "stage.yaml"
    return found


# Код, тексты и раздел конфига берутся нынешние.
def restore(config: Config, name: str, texts: Mapping[str, str]) -> None:
    """Puts the files of a snapshot instead of the present ones."""
    present = config.owners
    if name not in present:
        return
    directory = present[name].dir
    given = {directory / WORKFLOW: texts[WORKFLOW]}
    for path in texts.keys() - {WORKFLOW}:
        owner = present.get(f"{name}.{Path(path).parent.name}")
        given[owner.dir / "stage.yaml" if owner else directory / path] = texts[path]
    restored = {owner.id: owner for owner in owners(config.registry, config.values.tree, given)}
    present.update({id_: owner for id_, owner in restored.items() if id_.partition(".")[0] == name})


def _path(stage: str) -> str:
    return f"stages/{stage}/stage.yaml"
