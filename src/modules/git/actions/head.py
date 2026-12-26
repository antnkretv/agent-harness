"""git.head: the head of a branch."""

from core.api import ActionResult

from ..repo import local
from ..types import HeadIn, HeadOut


def head(i: HeadIn) -> ActionResult[HeadOut]:
    return {"status": "success", "data": {"head": local.head_of(i["branch"])}}
