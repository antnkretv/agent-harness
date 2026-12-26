"""Preset gates added by a kit upgrade are offered for enabling."""

from collections.abc import Iterator

from ..api.types import Finding
from ..config.effective import Config
from ..gates.gates import preset_gates
from ..messages import msg
from .shared import finding, owners


def check(config: Config) -> Iterator[Finding]:
    """Names gates of the preset of the project that have no checks entry."""
    # Имя пресета в конфиг не пишется: проект на самом малом пресете, который покрывает его гейты.
    entries = config.checks()
    presets = preset_gates(owners(config))
    known = {gate for names in presets.values() for gate in names}
    chosen = known & entries.keys()
    fitting = [names for names in presets.values() if chosen <= names.keys()]
    if chosen and fitting:
        for gate in min(fitting, key=len):
            if gate not in entries:
                yield finding("core/preset-gates", msg("preset_gate_missing", gate))
