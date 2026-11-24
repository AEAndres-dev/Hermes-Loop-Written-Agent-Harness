---
inclusion: manual
---
# Implementation Plan: Loop-Written AI Agent Harness

## 1. Core Concept & Reference Literature
Inspired by the 2026 research paradigm **"The End of Harness Engineering: The loop writes the harness, the human writes the exam"**, this repository decouples our AI startup's orchestration layer (`SOUL.md` prompts, routing configs, and context-compression rules) from our target application repositories. Instead of humans manually tweaking agent prompts indefinitely, an offline evolutionary loop mutates the harness files against a frozen, deterministic exam.

### Reference Links & Documentation
- **Conceptual Analysis:** [The Convergence Chronicles (Part 3): Disposable Frameworks and "The End of Harness Engineering"](https://www.moongladeai.net/blog/2026-11-15-convergence-part-3-the-end-of-harness-engineering/)
- **Hermes Multi-Agent Profiles:** [Nous Research — Profiles: Running Multiple Agents](https://hermes-agent.nousresearch.com/docs/user-guide/profiles)
- **Hermes Configuration & Auxiliary Routing:** [Nous Research — Hermes Agent Configuration](https://hermes-agent.nousresearch.com/docs/user-guide/configuration)
- **Hermes `SOUL.md` Architecture:** [Hermes SOUL.md Guide & Templates](https://www.betterclaw.io/blog/hermes-soul-md-guide)

## 2. Repository Directory Structure (`Hermes-Loop-Written-Agent-Harness`)
```text
Hermes-Loop-Written-Agent-Harness/
├── .kiro/
│   ├── steering/                   # Context & architectural guardrails for Kiro Pro
│   └── hooks/                      # Automated py_compile & determinism checks
├── profiles/                       # Version-controlled Hermes SOUL.md & config templates
│   ├── pm/SOUL.md
│   ├── discovery/SOUL.md
│   ├── system-architect/SOUL.md
│   ├── qa/SOUL.md
│   └── devops/SOUL.md
├── exams/                          # Pluggable, frozen evaluation suites
│   ├── core-startup/               # Domain-agnostic handoff, token-cap & CLI tests
│   │   ├── exam_train.json         # 80% loop-optimization scenarios
│   │   ├── exam_holdout.json       # 20% blind generalization scenarios
│   │   └── grade.py                # 100% deterministic assertion & token-budget grader
│   └── notes-app/                  # Domain-specific scenarios for local sticky-notes app
├── scripts/
│   ├── evolve.py                   # Overnight mutation, minibatch eval & selection script
│   └── sync_to_hermes.py           # Deploys winning profiles/ to ~/.hermes/profiles/
└── harness.config.json             # Local endpoint URLs, candidate count (N=4), & target paths