"""The title template uses only Summary, Type, Priority and Area."""

import re
from collections.abc import Iterator

from core.api import Finding, config

from ..messages import msg
from ..types import TitleVars


def check() -> Iterator[Finding]:
    """Names variables that issues have no value for."""
    known = TitleVars.__annotations__
    for name in dict.fromkeys(re.findall(r"\$\{(\w+)\}", config.settings("tracker")["title"])):
        if name not in known:
            yield {"ruleId": "tracker/title-vars", "message": {"text": msg("title_var_unknown", name, ", ".join(known))}}
