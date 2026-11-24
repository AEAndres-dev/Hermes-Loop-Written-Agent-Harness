"""Grader entry point for this exam. All logic lives in exams/_grader/grade_core.py."""

import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "_grader"))

import grade_core  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(grade_core.main(HERE))
