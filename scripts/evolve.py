"""Night-shift loop: mutate worker SOUL.md files and keep only what the grader scores higher.

  python scripts/evolve.py --exam exams/core-startup exams/notes-app [--roles qa devops]
                           [--generations 3] [--no-promote]

Per role:
  1. Score the current SOUL.md on the full train split (baseline).
  2. Each generation: ask the mutator for N candidates using only the train failure
     hints; score each on a minibatch (failing scenarios + k seeded passing ones);
     candidates that beat the current best on that minibatch get a full train run;
     keep the max-fitness one (ties: shorter SOUL.md, then lower seed).
  3. Holdout gate: promote only if train fitness went up and the holdout pass rate
     did not drop. Holdout numbers are aggregates only and never reach the mutator.
Exam manifests are verified before and after the run. Winners are committed on a
new branch evolve/<date> through a git worktree, so your checkout is never touched.
Read runs/<stamp>/report.md in the morning.
"""

from __future__ import annotations

import argparse
import difflib
import json
import random
import re
import subprocess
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
from harness.mutator import Mutator, hint_digest  # noqa: E402
from harness.runner import Runner  # noqa: E402


class Log:
    def __init__(self, path: Path, echo: bool = True):
        self.path = path
        self.echo = echo
        path.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, event: str, **data) -> None:
        rec = {"t": datetime.now().isoformat(timespec="seconds"), "event": event, **data}
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if self.echo:
            short = {k: v for k, v in data.items() if k not in ("soul", "problems", "digest")}
            print(f"[{rec['t'][11:]}] {event} {json.dumps(short, ensure_ascii=False)}", flush=True)


def subset_fitness(results: list[dict], ids: set[str], lam: float) -> float:
    sub = [r for r in results if r["id"] in ids]
    if not sub:
        return 0.0
    rate = sum(r["passed"] for r in sub) / len(sub)
    return round(rate * 100 - lam * sum(r["tokens"] for r in sub) / len(sub), 4)


def pick_best(entries: list[dict]) -> dict:
    """max fitness; ties -> shorter SOUL.md -> lower seed."""
    return sorted(entries, key=lambda e: (-e["fitness"], len(e["soul"]), e["seed"]))[0]


def evolve_role(
    role: str,
    soul: str,
    ev: RoleEval,
    runner: Runner,
    mutator: Mutator,
    cfg: dict,
    generations: int,
    log: Log,
) -> dict:
    ecfg = cfg["evolve"]
    lam, n_cand, k = ecfg["lambda"], ecfg["candidates"], ecfg["minibatch_passing_sample"]
    base = ev.run_train(runner, soul)
    log("baseline", role=role, n=base["n"], pass_rate=base["pass_rate"], fitness=base["fitness"])
    best = {"soul": soul, "seed": 0, "fitness": base["fitness"], "res": base}
    history = []
    for gen in range(1, generations + 1):
        failing = [r["id"] for r in best["res"]["results"] if not r["passed"]]
        if not failing:
            log("converged", role=role, generation=gen)
            break
        passing = sorted(r["id"] for r in best["res"]["results"] if r["passed"])
        sample = random.Random(f"{role}:{gen}").sample(passing, min(k, len(passing)))
        mini_ids = set(failing) | set(sample)
        best_mini = subset_fitness(best["res"]["results"], mini_ids, lam)
        digest = hint_digest(best["res"]["results"])
        attempts = mutator.propose(role, best["soul"], digest, n_cand, ecfg["max_soul_chars"])
        survivors = []
        for a in attempts:
            if a["soul"] is None:
                log(
                    "candidate_rejected",
                    role=role,
                    generation=gen,
                    seed=a["seed"],
                    problems=a["problems"],
                )
                continue
            mini = ev.run_train(runner, a["soul"], mini_ids)
            log(
                "minibatch",
                role=role,
                generation=gen,
                seed=a["seed"],
                fitness=mini["fitness"],
                best=best_mini,
                size=len(mini_ids),
            )
            if mini["fitness"] > best_mini:
                survivors.append(a)
        full = []
        for a in survivors:
            res = ev.run_train(runner, a["soul"])
            log(
                "full_train",
                role=role,
                generation=gen,
                seed=a["seed"],
                fitness=res["fitness"],
                pass_rate=res["pass_rate"],
                best=best["fitness"],
            )
            full.append(
                {"soul": a["soul"], "seed": a["seed"], "fitness": res["fitness"], "res": res}
            )
        gen_best = pick_best(full) if full else None
        improved = gen_best is not None and gen_best["fitness"] > best["fitness"]
        if improved:
            assert gen_best is not None
            best = gen_best
        history.append(
            {
                "generation": gen,
                "candidates": len(attempts),
                "valid": sum(a["soul"] is not None for a in attempts),
                "survivors": len(survivors),
                "best_fitness": best["fitness"],
                "improved": improved,
            }
        )
        log("generation_done", role=role, generation=gen, improved=improved, best=best["fitness"])

    out = {
        "role": role,
        "baseline": {k2: base[k2] for k2 in ("n", "passed", "pass_rate", "avg_tokens", "fitness")},
        "best": {
            k2: best["res"][k2] for k2 in ("n", "passed", "pass_rate", "avg_tokens", "fitness")
        },
        "history": history,
        "soul": best["soul"],
        "old_soul": soul,
        "promote": False,
        "reason": "no train improvement",
    }
    if best["soul"] != soul and best["fitness"] > base["fitness"]:
        hb = ev.run_holdout(runner, soul)
        hc = ev.run_holdout(runner, best["soul"])
        out["holdout_baseline"], out["holdout_best"] = hb, hc
        log("holdout", role=role, baseline_pass=hb["pass_rate"], best_pass=hc["pass_rate"])
        if hc["pass_rate"] >= hb["pass_rate"]:
            out["promote"], out["reason"] = True, "train fitness up, holdout pass rate held"
        else:
            out["reason"] = "holdout pass rate dropped"
    return out


# ------------------------------------------------------------------ git promotion


def git(repo: Path, *args: str, check: bool = True) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8"
    )
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def profiles_dirty(repo: Path) -> bool:
    return bool(git(repo, "status", "--porcelain", "--", "profiles"))


def bump(version: str) -> str:
    m = re.fullmatch(r"v(\d+)", version.strip())
    return f"v{int(m.group(1)) + 1}" if m else "v2"


def promote(repo: Path, winners: list[dict], run_dir: Path, stamp: str) -> str:
    branch = f"evolve/{stamp}"
    n = 2
    while git(repo, "branch", "--list", branch):
        branch = f"evolve/{stamp}-{n}"
        n += 1
    wt = run_dir / "wt"
    git(repo, "worktree", "add", "-q", "-b", branch, str(wt), "HEAD")
    try:
        lines = []
        for w in winners:
            pdir = wt / "profiles" / w["role"]
            (pdir / "SOUL.md").write_text(w["soul"], encoding="utf-8", newline="\n")
            vfile = pdir / "VERSION"
            old = vfile.read_text(encoding="utf-8").strip() if vfile.is_file() else "v1"
            new = bump(old)
            vfile.write_text(new + "\n", encoding="utf-8", newline="\n")
            w["version"] = f"{old} -> {new}"
            lines.append(
                f"{w['role']} {old}->{new}: train {w['baseline']['fitness']} -> {w['best']['fitness']}"
            )
        git(wt, "add", "--", "profiles")
        git(
            wt,
            "commit",
            "-q",
            "-m",
            f"evolve {stamp}: " + ", ".join(w["role"] for w in winners),
            "-m",
            "\n".join(lines),
        )
    finally:
        git(repo, "worktree", "remove", "--force", str(wt), check=False)
    return branch


def write_report(path: Path, results: list[dict], branch: str | None, meta: dict) -> None:
    out = [
        f"# Evolve report {meta['stamp']}",
        "",
        f"- Exams: {', '.join(meta['exams'])}",
        f"- Model: {meta['model']}  (mutator: {meta['mutator']})",
        f"- Generations: {meta['generations']}, candidates per generation: {meta['candidates']}",
        f"- Runtime: {meta['minutes']:.0f} min, model calls {meta['calls']}, cache hits {meta['hits']}, errors {meta['errors']}",
        "- Exam manifests: verified before and after the run",
        "",
    ]
    out += [
        "| Role | Train pass (before → after) | Train fitness | Holdout pass (before → after) | Decision |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        hb, hc = r.get("holdout_baseline"), r.get("holdout_best")
        hold = f"{hb['pass_rate']:.2f} → {hc['pass_rate']:.2f}" if hb and hc else "n/a"
        if r["promote"] and r.get("version"):
            dec = f"PROMOTE {r['version']}"
        elif r["promote"]:
            dec = "eligible, not promoted (--no-promote)"
        else:
            dec = f"keep ({r['reason']})"
        out.append(
            f"| {r['role']} | {r['baseline']['pass_rate']:.2f} → {r['best']['pass_rate']:.2f} | "
            f"{r['baseline']['fitness']:.2f} → {r['best']['fitness']:.2f} | {hold} | {dec} |"
        )
    out.append("")
    if branch:
        out += [
            "## Next steps",
            "",
            "Review the diffs below, then:",
            "",
            "```",
            f"git merge {branch}",
            "python scripts/sync_to_hermes.py          # dry run, check the diff",
            "python scripts/sync_to_hermes.py --apply",
            "```",
            "",
        ]
    else:
        out += ["No role was promoted, so no branch was created.", ""]
    for r in results:
        if r["soul"] != r["old_soul"]:
            diff = "".join(
                difflib.unified_diff(
                    r["old_soul"].splitlines(True),
                    r["soul"].splitlines(True),
                    fromfile=f"profiles/{r['role']}/SOUL.md (current)",
                    tofile=f"profiles/{r['role']}/SOUL.md (best candidate)",
                )
            )
            state = (
                "promoted"
                if r.get("version")
                else ("eligible, not promoted" if r["promote"] else "not promoted")
            )
            out += [f"## {r['role']}: {state}", "", "```diff", diff.rstrip(), "```", ""]
        hist = r["history"]
        if hist:
            out.append(
                f"{r['role']} generations: "
                + "; ".join(
                    f"g{h['generation']} {h['valid']}/{h['candidates']} valid, {h['survivors']} survived, best {h['best_fitness']}"
                    for h in hist
                )
            )
            out.append("")
    path.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")


# ------------------------------------------------------------------ main


def run(
    argv: list[str] | None = None,
    *,
    runner: Runner | None = None,
    mutator: Mutator | None = None,
    repo: Path = REPO_ROOT,
) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--exam", nargs="+", required=True)
    parser.add_argument("--roles", nargs="+")
    parser.add_argument("--generations", type=int)
    parser.add_argument("--no-promote", action="store_true")
    parser.add_argument("--config")
    parser.add_argument("--stamp", help="override the run id (default: current date-time)")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    cfg = harness_config.load(args.config)
    roles = args.roles or cfg["worker_roles"]
    bad = [r for r in roles if r not in cfg["worker_roles"]]
    if bad:
        print(f"not worker roles: {', '.join(bad)}", file=sys.stderr)
        return 2
    generations = args.generations or cfg["evolve"]["generations"]
    exams = [Path(e) if Path(e).is_absolute() else (Path.cwd() / e) for e in args.exam]
    exams = [e.resolve() for e in exams]
    stamp = args.stamp or datetime.now().strftime("%Y-%m-%d-%H%M")
    run_dir = repo / "runs" / stamp
    log = Log(run_dir / "log.jsonl", echo=not args.quiet)

    def verify() -> list[str]:
        return [p for e in exams for p in isolation.verify(e.parent, e.name)]

    problems = verify()
    if problems:
        log("abort", reason="manifest verification failed", problems=problems)
        print("exam manifests do not verify:\n  " + "\n  ".join(problems), file=sys.stderr)
        return 2
    if not args.no_promote and profiles_dirty(repo):
        log("abort", reason="profiles/ has uncommitted changes")
        print(
            "profiles/ has uncommitted changes; commit or stash them, or pass --no-promote",
            file=sys.stderr,
        )
        return 2

    runner = runner or Runner.from_config(cfg, repo / "runs" / "cache")
    mutator = mutator or Mutator.from_config(cfg)
    log(
        "start",
        exams=[e.name for e in exams],
        roles=roles,
        generations=generations,
        model=runner.model,
    )
    t0 = time.time()
    results = []
    try:
        for role in roles:
            soul = (repo / "profiles" / role / "SOUL.md").read_text(encoding="utf-8")
            ev = RoleEval(exams, role, cfg["evolve"]["lambda"])
            results.append(evolve_role(role, soul, ev, runner, mutator, cfg, generations, log))
    except GradeError as exc:
        log("abort", reason=str(exc))
        print(exc, file=sys.stderr)
        return 2

    problems = verify()
    if problems:
        log("abort", reason="manifest changed during the run", problems=problems)
        print(
            "exam manifests changed during the run; nothing promoted:\n  " + "\n  ".join(problems),
            file=sys.stderr,
        )
        return 2

    winners = [r for r in results if r["promote"]]
    branch = None
    if winners and not args.no_promote:
        if profiles_dirty(repo):
            log("abort", reason="profiles/ became dirty during the run")
            print("profiles/ changed during the run; nothing promoted", file=sys.stderr)
            return 2
        branch = promote(repo, winners, run_dir, stamp)
        log("promoted", branch=branch, roles=[w["role"] for w in winners])
    meta = {
        "stamp": stamp,
        "exams": [e.name for e in exams],
        "model": runner.model,
        "mutator": mutator.model,
        "generations": generations,
        "candidates": cfg["evolve"]["candidates"],
        "minutes": (time.time() - t0) / 60,
        "calls": runner.calls,
        "hits": runner.hits,
        "errors": len(runner.errors),
    }
    write_report(run_dir / "report.md", results, branch, meta)
    (run_dir / "results.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    log("done", report=str(run_dir / "report.md"), branch=branch)
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
