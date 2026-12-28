"""Launcher for running from source:  python run.py  [--run-once] [--data-dir DIR]"""
import sys

from app.main import main

if __name__ == "__main__":
    sys.exit(main())
