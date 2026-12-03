#!/usr/bin/env python3
"""Коды выхода forge-setup.py: нехватка секретов CI не блокирует установку.

Контракт скриптов дает 0, 1, 2 и 3. Недостающий секрет - предупреждение и код 0,
блокер площадки - код 1.

    python3 .harness/tests/forge-setup.py
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

_root = Path(__file__).resolve().parents[2]
if not (_root / ".harness").is_dir():
    _root = _root.parent
SCRIPT = _root / ".harness" / "kit" / "scripts" / "release" / "forge-setup.py"
if not SCRIPT.is_file():
    raise SystemExit(f"Installed harness file is missing: {SCRIPT}")
_spec = importlib.util.spec_from_file_location("forge_setup", SCRIPT)
setup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(setup)

failed = 0


def report(name: str, want, got) -> None:
    global failed
    if want == got:
        print(f"  ok    {name}")
        return
    failed += 1
    print(f"  FAIL  {name}\n        ждали: {want}\n        было:  {got}", file=sys.stderr)


def run(secrets: set[str], problems: list[str]) -> tuple[int, str]:
    forge = setup.forge
    patches = {
        (forge, "missing"): lambda: "",
        (forge, "secret_names"): lambda environment="": secrets,
        (forge, "setup_problems"): lambda base, release: problems,
        (forge, "owner_steps"): lambda base, release: "",
        (setup, "required_secrets"): lambda: {"AGENT_TOKEN": "review"},
        (setup, "ensure_labels"): lambda: 0,
        (setup, "ensure_event_hook"): lambda: 0,
        (setup, "release_branches"): lambda: ("master", "develop"),
        (setup, "secrets_use"): lambda owner: "",
    }
    saved = {key: getattr(*key) for key in patches}
    errors = io.StringIO()
    argv = sys.argv
    try:
        for (owner, name), value in patches.items():
            setattr(owner, name, value)
        sys.argv = [str(SCRIPT)]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
            code = setup.main()
    finally:
        sys.argv = argv
        for (owner, name), value in saved.items():
            setattr(owner, name, value)
    return code, errors.getvalue()


code, errors = run(set(), [])
report("секрета CI нет - код 0", 0, code)
report("секрета CI нет - предупреждение владельцу", True, setup.msg("setup_secrets_owner") in errors)
code, errors = run({"AGENT_TOKEN"}, [])
report("секреты на месте - код 0 без предупреждения", (0, False), (code, setup.msg("setup_secrets_owner") in errors))
code, _ = run(set(), ["защита ветки не стоит"])
report("блокер площадки - код 1", 1, code)
sys.exit(1 if failed else 0)
