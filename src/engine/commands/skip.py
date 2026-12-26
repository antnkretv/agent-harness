"""ah workflow skip: skips a step or a whole stage of a blocked run."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ..cli.answer import name, show
from ..run.human import Order, obey
from ..run.service import Service


def run(invocation: Invocation) -> int:
    order = Order("skip", "shell", run=invocation.text("id"), place=invocation.text("stage") or "", text=invocation.text("reason"))
    return show(obey(Service(current.valid(), warn), order, name))
