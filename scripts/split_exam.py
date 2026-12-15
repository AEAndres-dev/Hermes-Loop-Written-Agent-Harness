"""Split exams/<name>/source/scenarios.json into exam_train.json and exam_holdout.json.

Stratified by role. Scenarios already in a split keep their assignment, so adding
new scenarios never moves old ones. New scenarios fill each role's holdout share
up to round(ratio * role_total), picked in sha256(id) order (deterministic).

  python scripts/split_exam.py --exam NAME [--ratio 0.2]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from harness import isolation  # noqa: E402

SOURCE = Path("source") / "scenarios.json"
TRAIN, HOLDOUT = "exam_train.json", "exam_holdout.json"


def _load(path: Path) -> list:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


def _key(sid: str) -> str:
    return hashlib.sha256(sid.encode("utf-8")).hexdigest()


def assign(
    scenarios: list[dict], prev_train: set[str], prev_holdout: set[str], ratio: float
) -> dict[str, str]:
    """Return id -> 'train' | 'holdout'."""
    out: dict[str, str] = {}
    roles: dict[str, list[dict]] = {}
    for s in scenarios:
        roles.setdefault(s["role"], []).append(s)
    for role in sorted(roles):
        items = roles[role]
        target = round(ratio * len(items))
        holdout = [s["id"] for s in items if s["id"] in prev_holdout]
        new = sorted(
            (s["id"] for s in items if s["id"] not in prev_holdout and s["id"] not in prev_train),
            key=_key,
        )
        need = max(0, target - len(holdout))
        for sid in holdout:
            out[sid] = "holdout"
        for s in items:
            if s["id"] in prev_train:
                out[s["id"]] = "train"
        for i, sid in enumerate(new):
            out[sid] = "holdout" if i < need else "train"
    return out


def split(exam_dir: Path, ratio: float = 0.2) -> dict[str, dict[str, int]]:
    scenarios = _load(exam_dir / SOURCE)
    ids = [s["id"] for s in scenarios]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate scenario ids in source/scenarios.json")
    prev_train = {s["id"] for s in _load(exam_dir / TRAIN)}
    prev_holdout = {s["id"] for s in _load(exam_dir / HOLDOUT)}
    where = assign(scenarios, prev_train, prev_holdout, ratio)
    train = [s for s in scenarios if where[s["id"]] == "train"]
    holdout = [s for s in scenarios if where[s["id"]] == "holdout"]
    for name, items in ((TRAIN, train), (HOLDOUT, holdout)):
        (exam_dir / name).write_text(
            json.dumps(items, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
        )
    counts: dict[str, dict[str, int]] = {}
    for s in scenarios:
        counts.setdefault(s["role"], {"train": 0, "holdout": 0})[where[s["id"]]] += 1
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--exam", required=True)
    parser.add_argument("--ratio", type=float, default=0.2)
    parser.add_argument("--exams-root", default=str(REPO_ROOT / "exams"))
    args = parser.parse_args(argv)
    exam_dir = Path(args.exams_root) / args.exam
    if not (exam_dir / SOURCE).is_file():
        print(f"missing {exam_dir / SOURCE}", file=sys.stderr)
        return 2
    if (exam_dir / isolation.MANIFEST).exists():
        print(
            f"{args.exam} is frozen. Run: python scripts/freeze_exams.py --unfreeze --exam {args.exam}",
            file=sys.stderr,
        )
        return 2
    if not 0 <= args.ratio < 1:
        parser.error("--ratio must be in [0, 1)")
    counts = split(exam_dir, args.ratio)
    total_t = sum(c["train"] for c in counts.values())
    total_h = sum(c["holdout"] for c in counts.values())
    for role, c in sorted(counts.items()):
        print(f"  {role:<18} train {c['train']:>3}  holdout {c['holdout']:>3}")
    print(f"{args.exam}: {total_t} train / {total_h} holdout")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
