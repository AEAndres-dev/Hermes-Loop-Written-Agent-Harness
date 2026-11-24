# Hermes Loop-Written Agent Harness

The loop writes the harness; the human writes the exam. This repo keeps the five
Hermes `SOUL.md` files under version control, grades the four local workers with
frozen LLM-free exams, and evolves the worker `SOUL.md` files overnight on the local
GPU. Nothing reaches Hermes until you merge and sync.

Python 3.11+ standard library only. Tests: `python -m unittest`.

## Layout

| Path | What it is |
|---|---|
| `profiles/<role>/SOUL.md`, `VERSION` | The harness. Roles: `pm`, `discovery`, `system-architect`, `qa`, `devops`. |
| `harness.config.json` | Local endpoint, runner and evolve settings, Hermes profile folder names. |
| `exams/_grader/grade_core.py` | Deterministic grader shared by every exam (no network, no LLM). |
| `exams/<project>/` | One frozen exam per project: scenarios, train/holdout splits, `MANIFEST.sha256`. |
| `scripts/` | `evaluate.py`, `evolve.py`, `sync_to_hermes.py`, exam tools. |
| `runs/` | Git-ignored: reply cache, evaluation output, nightly logs and reports. |

## One-time setup

1. Start the local model server (Unsloth Studio or llama.cpp) and put its URL and
   model id in `harness.config.json` under `local_endpoint` and `evolve.mutator`.
2. If the server needs a key, store it in your user environment, not in this repo:
   ```
   setx HARNESS_LLM_API_KEY "<your key>"
   ```
   Open a new terminal afterwards. The env var name is `local_endpoint.api_key_env`.
3. Check the Hermes profile folders: `python -m harness.config`.

## Nightly routine

```
python scripts/freeze_exams.py --verify
python scripts/evolve.py --exam exams/core-startup exams/notes-app
```

Options: `--roles qa devops`, `--generations 3`, `--no-promote` (report only).
`profiles/` must have no uncommitted changes, or the run stops before it starts.

Each role: baseline on the full train split, then per generation the mutator writes
4 candidates from the train failure hints only; each candidate runs on a minibatch
(failing scenarios plus 4 seeded passing ones); those that beat the current best get
a full train run; the highest fitness wins (ties: shorter SOUL.md, then lower seed).
A winner is promoted only if its train fitness is higher and its holdout pass rate
did not drop. Fitness = pass rate × 100 − 0.05 × average reply tokens.

Measured on an 8 GB GPU with the 9B Q4 model: 2-8 s per scenario in the baseline
runs. One generation for @qa over both exams took about 9 minutes, including the
holdout check. A full run of three generations for all four roles has not been
timed yet. Replies are cached in `runs/cache/`, so unchanged SOUL.md files are
never re-run.

## Morning routine

1. Read `runs/<stamp>/report.md`: scores before and after, holdout result, and the
   SOUL.md diff for each role. Check the diff makes sense; the loop can add rules
   that fit the exam but read oddly.
2. If you agree: `git merge evolve/<stamp>`. If not: `git branch -D evolve/<stamp>`.
3. `python scripts/sync_to_hermes.py` (dry run), then `--apply`. Only `SOUL.md`
   files are written; `config.yaml` and `.env` are never touched, and the previous
   `SOUL.md` is backed up under `<HERMES_HOME>/harness-backups/`.

## Check the current SOUL.md files without evolving

```
python scripts/evaluate.py --exam exams/core-startup exams/notes-app [--role qa] [--split holdout]
```

## Adding scenarios or a new project

A real bug that slipped past a worker is the best new scenario.

```
python scripts/init_exam.py --name my-project --source-dir C:/path/to/project   # new project
python scripts/freeze_exams.py --unfreeze --exam notes-app                       # or edit an existing exam
```

Write scenarios into `source/scenarios.json`, or write multiple-choice batches in
`authoring/batch-NN.json` (helpers in `scripts/mcq_authoring.py`) and then:

```
python scripts/compile_mcq_exam.py --exam my-project --lint
python scripts/compile_mcq_exam.py --exam my-project
python scripts/split_exam.py --exam my-project
python scripts/freeze_exams.py --exam my-project
```

The split keeps existing scenarios where they were. The grader refuses any check
whose hint gives away its pattern or expected value. Adding an exam never changes
another exam's manifest.

## Isolation rules

- `evolve.py` never imports exam checks: it calls `grade.py` as a subprocess.
- The mutator gets only the current SOUL.md and the train failure hints (no
  scenario ids, inputs, patterns or expected values). Holdout results are
  aggregates and are used only for the promotion gate.
- Exam manifests are checked before and after every run.
- Promotion happens in a git worktree on a new branch; your checkout is untouched.

## Known limits

- Mocked tool results are shown to the model as transcript text, so the exam does
  not test the model's native tool-call format.
- `@pm` runs in the cloud and is not evolved; its SOUL.md is only versioned and synced.
- llama.cpp is close to deterministic at temperature 0 with a fixed seed, but not
  exactly; the reply cache is what makes a candidate's grade repeatable.
