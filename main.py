#!/usr/bin/env python3
"""Startpunkt für Gideon's Stammbaum (Windows: python main.py bzw. pythonw main.py)."""

import sys

from stammbaum.app import main

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
