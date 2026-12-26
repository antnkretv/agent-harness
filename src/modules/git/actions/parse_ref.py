"""git.parse-ref: parses a commit title or a branch name."""

from core.api import ActionResult

from ..repo import refs
from ..types import ParseRefIn, ParseRefOut


def parse_ref(i: ParseRefIn) -> ActionResult[ParseRefOut]:
    return {"status": "success", "data": refs.parse(i["kind"], i["text"])}
