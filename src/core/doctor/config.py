"""Every config layer passes the schema and everything it references exists."""

from collections.abc import Iterator

from ..api.types import Finding
from ..config.effective import Config
from ..gates import gates
from ..install.checks import finding, owners
from ..lib.refusal import Refusal
from ..messages import msg

NEEDS_VALID_CONFIG = False


def check(config: Config) -> Iterator[Finding]:
    """Names problems of the layers, owners of parts that cannot be read and wrong checks entries."""
    yield from (finding("core/config", text) for text in _problems(config))


def _problems(config: Config) -> Iterator[str]:
    yield from config.problems
    if config.problems:
        return
    labels = {label for owner in owners(config) for label in owner.data.get("labels", [])}
    broken = set()
    for owner in config.owners.values():
        try:
            labels.update(owner.data["labels"])
        except Refusal as refusal:
            broken.add(owner.id)
            yield str(refusal)
    for name, entry in config.checks().items():
        if name.partition("/")[0] in broken:
            continue
        gate = gates.find(config, name)
        if gate is None and entry != "off":
            yield msg("check_no_owner", name)
        if gate and (text := gate.problem()):
            yield text
        yield from (msg("check_no_label", name, label) for label in (gate.labels if gate else [])
                    if label not in labels)
