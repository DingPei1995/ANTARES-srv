#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Kept for the old name. The read-only connection test is tools/readonly_test.py."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.readonly_test import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
