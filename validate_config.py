#!/usr/bin/env python3
"""Command wrapper for grade processing configuration validation."""

import sys

from grade_processing.validation import main, validate_config


if __name__ == "__main__":
    sys.exit(main())
