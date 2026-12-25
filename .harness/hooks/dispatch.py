import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / ".harness" / "kit" / "lib"


def main(args: list[str]) -> int:
    sys.path[0] = str(LIB)
    sys.path.append(str(ROOT / ".harness"))
    import hook_dispatch
    return hook_dispatch.main(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
