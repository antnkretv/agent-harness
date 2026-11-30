#!/usr/bin/env python3
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import docs_checks  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(docs_checks.agents())
