"""git.render-ref: builds a commit title or a branch name."""

from core.api import ActionResult

from ..repo import refs
from ..types import RenderRefIn, RenderRefOut


def render_ref(i: RenderRefIn) -> ActionResult[RenderRefOut]:
    return {"status": "success", "data": {"name": refs.render(i["kind"], i["vars"])}}
