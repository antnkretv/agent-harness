"""ah workflow show: prints places in the order of the run and the files."""

# У места стоят и шаги, если проект вставил в него свои.

from collections.abc import Sequence

from core.cli.output import print_parts
from core.cli.usage import Invocation
from core.config import current
from core.context.texts import Part

from ..definition.places import Way, section, stage_of, stages, ways, workflow_named
from ..messages import msg


def run(invocation: Invocation) -> int:
    config = current.valid()
    workflow = workflow_named(config.owners, invocation.text("workflow") or "")
    changes = section(config.values.tree, workflow.id)
    files = [workflow.dir / "workflow.yaml"]
    for way, (place, stage) in zip(ways(workflow.data["stages"], changes), stages(config, workflow), strict=True):
        change = changes.get("stages", {}).get(place["id"], {})
        marks = [msg("place_optional")] if place.get("optional") else []
        marks += [msg("place_off")] if change.get("enabled") is False else []
        print(_line(way, marks))
        if stage and change.keys() & {"before", "after"}:
            for step in ways(stage.data["steps"], change):
                print(f"  {_line(step)}")
        files += [stage.dir / "stage.yaml"] if stage else []
    print_parts(config, [Part(file, file.read_text(encoding="utf-8")) for file in dict.fromkeys(files)])
    return 0


def _line(way: Way, marks: Sequence[str] = ()) -> str:
    """Returns a place or a step with its marks and the transitions other than to the next line."""
    marks = [*marks, *([msg("place_next", " | ".join(dict.fromkeys(way.next)))] if way.next else []),
             *([msg("place_failure", " | ".join(dict.fromkeys(way.on_failure)))] if way.on_failure else [])]
    stage = stage_of(way.item)
    return " ".join(["-", way.item["id"], *([f"({stage})"] if stage != way.item["id"] else []),
                     *([f"[{', '.join(marks)}]"] if marks else [])])
