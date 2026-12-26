"""Package metadata from src/kit.json, the single source of the release version and Python requirement."""
import json
from pathlib import Path
from typing import Any

from hatchling.metadata.plugin.interface import MetadataHookInterface


class KitMetadataHook(MetadataHookInterface):
    def update(self, metadata: dict[str, Any]) -> None:
        kit = json.loads(Path(self.root, "src", "kit.json").read_text(encoding="utf-8"))
        metadata["version"] = kit["version"]
        metadata["requires-python"] = kit["python"]
