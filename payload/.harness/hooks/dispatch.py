import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / ".harness" / "kit" / "lib"
MSG_kit_missing='ah: комплект не найден в %s'


def msg(key: str, *args: object) -> str:
    return globals()["MSG_" + key] % args


def main(args: list[str]) -> int:
    if not (LIB / "hook_dispatch.py").is_file():
        try:
            spec = importlib.util.spec_from_file_location("harness_loader", ROOT / ".harness" / "ah.py")
            ah = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(ah)
            ah.utility(ah.prepared(None, args[:1] == ["--fetch"]), ["install"], stdout=sys.stderr)
        except (SystemExit, Exception) as error:
            print(error.code if isinstance(error, SystemExit) else error, file=sys.stderr)
    if not (LIB / "hook_dispatch.py").is_file():
        print(msg("kit_missing", LIB.parent), file=sys.stderr)
        return 0 if "session-start" in args or "stop" in args else 2
    sys.path[0] = str(LIB)
    import hook_dispatch
    return hook_dispatch.main(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
