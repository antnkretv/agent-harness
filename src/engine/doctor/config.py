"""Files of workflows, their stages and their sections in the config refer to existing parts."""

from collections.abc import Iterator

from core.api.types import Finding
from core.config.effective import Config
from core.install.checks import finding

from ..definition.checks import problems
from ..definition.owners import name_of
from ..definition.places import workflows
from ..messages import msg


def check(config: Config) -> Iterator[Finding]:
    """Checks every workflow with its section and names sections and stages without a workflow."""
    known = workflows(config.owners)
    for workflow in workflows({owner.id: owner for owner in config.sound_owners()}).values():
        yield from (finding("engine/config", text) for text in problems(config, workflow))
    yield from (finding("engine/config", msg("workflow_section_unknown", f"workflows.{name}"))
                for name in config.values.at(("workflows",)) or {} if name not in known)
    for path in sorted((config.project.ah / "workflows").glob("*/stages/*/stage.yaml")):
        name = name_of(path.parents[2])
        if name not in known:
            yield finding("engine/config", msg("workflow_section_unknown", name),
                          path=path.relative_to(config.project.root).as_posix())
