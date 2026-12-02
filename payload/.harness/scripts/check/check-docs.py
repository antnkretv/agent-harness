#!/usr/bin/env python3
"""Документы проекта: область docs, ссылки и якоря Markdown по всему дереву, пути снятых спек.

    ./.harness/hooks/python.cmd .harness/kit/scripts/check/check-docs.py --area docs
    ./.harness/hooks/python.cmd .harness/kit/scripts/check/check-docs.py --anchors
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import docs_checks  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(docs_checks.main(__doc__))
