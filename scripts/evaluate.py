"""Score the current profiles/<role>/SOUL.md files against one or more exams.

  python scripts/evaluate.py --exam exams/core-startup exams/notes-app [--split train] [--role qa]

Needs the local endpoint running. If it requires a key, set the env var named by
local_endpoint.api_key_env in harness.config.json (default HARNESS_LLM_API_KEY).
Replies are cached under runs/cache/, so a re-run with unchanged SOUL.md files is instant.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.dont_write_bytecode = True

from harness import config as harness_config  # noqa: E402
from harness import isolation  # noqa: E402
from harness.evaluation import GradeError, RoleEval  # noqa: E402
from harness.runner import Runner  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--exam", nargs="+", required=True)
    parser.add_argument("--split", choices=("train", "holdout"), default="train")
    parser.add_argument("--role", action="append")
    parser.add_argument("--config")
    parser.add_argument("--profiles-root", default=str(REPO_ROOT / "profiles"))
    parser.add_argument("--runs-dir", default=str(REPO_ROOT / "runs"))
    args = parser.parse_args(argv)

    cfg = harness_config.load(args.config)
    exams = [Path(e).resolve() for e in args.exam]
    roots = {e.parent for e in exams}
    problems = [
        p
        for root in roots
        for p in isolation.verify_all(root, [e.name for e in exams if e.parent == root])
    ]
    if problems:
        print(
            "exam manifests do not verify; refusing to run:\n  " + "\n  ".join(problems),
            file=sys.stderr,
        )
        return 2
    roles = args.role or cfg["worker_roles"]
    lam = cfg["evolve"]["lambda"]
    runner = Runner.from_config(cfg, Path(args.runs_dir) / "cache")
    out_dir = Path(args.runs_dir) / f"eval-{datetime.now():%Y%m%d-%H%M%S}"
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"endpoint {runner.base_url}  model {runner.model}  split {args.split}")
    print(f"{'role':<18}{'n':>4}{'pass':>6}{'rate':>8}{'tokens':>9}{'fitness':>10}{'secs':>7}")
    summary = {}
    for role in roles:
        soul = (Path(args.profiles_root) / role / "SOUL.md").read_text(encoding="utf-8")
        t0 = time.time()
        try:
            ev = RoleEval(exams, role, lam)
            res = (
                ev.run_train(runner, soul)
                if args.split == "train"
                else ev.run_holdout(runner, soul)
            )
        except GradeError as exc:
            print(f"{role}: {exc}", file=sys.stderr)
            return 2
        secs = time.time() - t0
        print(
            f"{role:<18}{res['n']:>4}{res['passed']:>6}{res['pass_rate']:>8.2f}{res['avg_tokens']:>9.1f}"
            f"{res['fitness']:>10.2f}{secs:>7.0f}"
        )
        summary[role] = {k: v for k, v in res.items() if k != "outputs"}
        if "outputs" in res:
            (out_dir / f"{role}-outputs.json").write_text(
                json.dumps(res["outputs"], indent=2, ensure_ascii=False), encoding="utf-8"
            )
    (out_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"\nmodel calls {runner.calls}, cache hits {runner.hits}, errors {len(runner.errors)}")
    for sid, err in list(runner.errors.items())[:5]:
        print(f"  error {sid}: {err}")
    print(f"details: {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
