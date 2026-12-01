"""Run every test:  .venv\\Scripts\\python.exe -m tests   (add -v to list each test)

The same as `python -m unittest discover -s tests -t .`, except that the
warning filters set in tests/__init__.py are kept (unittest's own runner
resets them)."""
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent

unittest.main(module=None, argv=[sys.argv[0], "discover", "-s", str(TESTS), "-t", str(TESTS.parent), *sys.argv[1:]],
              warnings="")
