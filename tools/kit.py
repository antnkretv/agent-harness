#!/usr/bin/env python3
"""Сборка и сверка комплекта harness в репозитории-источнике."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    from kit_support.cli import main
except SyntaxError as error:
    if not error.filename:
        raise
    sys.exit(f"{error.filename}:{error.lineno}: синтаксическая ошибка Python: {error.msg}")

if __name__ == "__main__":
    sys.exit(main())
