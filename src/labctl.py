#!/usr/bin/env python3
"""Small, explicit melSanKel operations on the core services. The code is in cli/ (one file per area)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

if __name__ == '__main__':
    import acting
    acting.go_on(Path(__file__).resolve(), sys.argv[1:])
    from cli.main import entry
    entry()
