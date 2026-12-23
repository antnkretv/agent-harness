"""ah doctor: runs the checks of the core, parts, modules and extensions."""

from ..cli.output import print_check
from ..cli.usage import Invocation
from ..config import current
from ..install.doctor import check_all


def run(invocation: Invocation) -> int:
    return print_check(check_all(current.load()))
