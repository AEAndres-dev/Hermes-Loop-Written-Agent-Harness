"""Freeze, verify or unfreeze exams.

  python scripts/freeze_exams.py --exam NAME [--exam NAME ...]   # validate, write manifest, mark read-only
  python scripts/freeze_exams.py --verify [--exam NAME ...]      # default: every exam
  python scripts/freeze_exams.py --unfreeze --exam NAME          # make one exam editable again
  python scripts/freeze_exams.py --unfreeze-grader               # make exams/_grader editable
                                                                 # (every exam must be re-frozen after)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.dont_write_bytecode = True

from harness import isolation  # noqa: E402

DEFAULT_EXAMS = REPO_ROOT / "exams"


def _grade_core(exams_root: Path):
    sys.path.insert(0, str(exams_root / isolation.GRADER_DIR))
    import grade_core  # noqa: PLC0415  (authoring-time validation only)
    return grade_core


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--exam", action="append")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify", action="store_true")
    mode.add_argument("--unfreeze", action="store_true")
    mode.add_argument("--unfreeze-grader", action="store_true")
    parser.add_argument("--exams-root", default=str(DEFAULT_EXAMS))
    args = parser.parse_args(argv)
    root = Path(args.exams_root)

    if args.unfreeze_grader:
        isolation.unfreeze_grader(root)
        print("exams/_grader is writable. Re-freeze every exam after editing it.")
        return 0

    exams = args.exam or (isolation.exam_names(root) if args.verify else None)
    if not exams:
        parser.error("--exam is required")
    missing = [e for e in exams if not (root / e).is_dir()]
    if missing:
        print(f"no such exam: {', '.join(missing)}", file=sys.stderr)
        return 2

    if args.verify:
        problems = isolation.verify_all(root, exams)
        for p in problems:
            print(f"FAIL {p}")
        if not problems:
            print(f"OK   {len(exams)} exam(s) match their manifests: {', '.join(exams)}")
        return 1 if problems else 0

    if args.unfreeze:
        for exam in exams:
            isolation.unfreeze(root, exam)
            print(f"{exam}: unfrozen (manifest removed, files writable). Re-freeze when done.")
        return 0

    grade_core = _grade_core(root)
    code = 0
    for exam in exams:
        problems = grade_core.exam_problems(root / exam)
        if problems:
            code = 1
            print(f"{exam}: NOT frozen, fix these first:")
            for p in problems:
                print(f"  - {p}")
            continue
        n = len(grade_core.load_json_list(root / exam / grade_core.SOURCE_FILE))
        isolation.write_manifest(root, exam)
        note = "  (warning: no scenarios yet)" if n == 0 else ""
        print(f"{exam}: frozen, {n} scenario(s), {len(isolation.compute(root, exam))} files locked{note}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
