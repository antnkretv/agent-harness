"""ah doctor: runs the checks of the core, parts, modules and extensions."""

from ..config import current
from ..install.doctor import check_all
from .console.output import print_check
from .console.usage import Invocation


def run(invocation: Invocation) -> int:
    return print_check(check_all(current.load()))
