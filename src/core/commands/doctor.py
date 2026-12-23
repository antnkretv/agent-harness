"""ah doctor: runs the checks of the core, parts, modules and extensions."""

from ..checks.run import check_all
from ..cli.output import print_check
from ..cli.usage import Invocation
from ..config import current


def run(invocation: Invocation) -> int:
    return print_check(check_all(current.load()))
