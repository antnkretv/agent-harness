#!/usr/bin/env python3

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401
from text_scan import main  # noqa: E402

if __name__ == "__main__":
    argparse.ArgumentParser().parse_args()
    sys.exit(main())
