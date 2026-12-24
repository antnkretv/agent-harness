"""ah workflow requirement defer: defers a requirement to the next PR."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ...cli.answer import name, show
from ...run.human import Order, number, obey
from ...run.service import Service


def run(invocation: Invocation) -> int:
    order = Order("requirement defer", "shell", run=invocation.text("id"), number=number(invocation.text("number") or "", 1),
                  text=invocation.text("reason"))
    return show(obey(Service(current.valid(), warn), order, name))
