"""Files of MSBuild."""

import xml.etree.ElementTree as ET

from core.api.types import ApiError

from ..messages import msg
from .files import text


def elements(path: str) -> list[tuple[str, ET.Element]]:
    """Returns elements of a file with their names without the namespace."""
    try:
        return [(node.tag.rpartition("}")[2], node) for node in ET.fromstring(text(path)).iter()]
    except ET.ParseError as error:
        raise ApiError(msg("dotnet_unreadable", path, error)) from None
