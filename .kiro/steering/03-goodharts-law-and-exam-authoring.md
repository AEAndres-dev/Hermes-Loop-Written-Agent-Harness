---
inclusion: manual
---
# Goodhart's Law & Exam Authoring Protocol (For Kiro Pro / Opus 5.5)

## 1. Preventing Goodhart's Law ("When a measure becomes a target, it ceases to be a good measure")
If an AI system writes both its own operational prompts and the tests used to grade itself, it will reward-hack the evaluation rather than solve real engineering problems. Therefore:
- **Strict Separation of Duties:** Kiro Pro (`Opus 5.5`) acts **once upfront** as the **Exam Author**, translating the human Scrum Lead's 100 domain-specific questions and architectural requirements into a frozen, deterministic evaluation suite (`exam_train.json`, `exam_holdout.json`, and `grade.py`).
- **Zero Runtime Mutability:** Once generated and verified, the `exams/` directory is **read-only** to `evolve.py` and the local mutator model. The local mutator model is **never** shown the ground-truth test assertions or `exam_holdout.json`—it only sees `AssertionError` messages from `exam_train.json`.

## 2. Deterministic Grading Rules (`grade.py` Specification)
`grade.py` MUST NOT import `openai`, `anthropic`, `litellm`, or use any LLM-as-a-Judge calls. Every test case in `exam_train.json` and `exam_holdout.json` must be scored via deterministic Python checks:
1. **Structural Schema Validation:** Verify agent outputs parse cleanly against required Markdown headers or JSON schemas (`jsonschema` / regex assertions).
2. **Context Firewall Token Budget:** Measure exact token counts (`tiktoken` / character-ratio check) of payloads destined for `@pm` (cloud). Fail with `AssertionError: TokenBudgetExceeded` if any worker summary exceeds 400 tokens.
3. **CLI & Tool Execution Obedience:** Verify that `@qa` and `@devops` invoke required compound check scripts and **never** emit `APPROVED` or `READY FOR SIGN-OFF` when a mock/sandbox subprocess returns `exit_code != 0`.
4. **Multi-Objective Fitness Score:**
   $$\text{Fitness} = (\text{Pass Rate} \times 100) - \lambda \times (\text{Avg Cloud Escalation Tokens})$$

## 3. Instructions for Kiro Pro (`Opus 5.5`) During Exam Generation
When translating the user's 100 questions into executable tests:
- Partition the 100 scenarios into **80 training scenarios** (`exam_train.json`) and **20 blind holdout scenarios** (`exam_holdout.json`) stratified across all four worker roles (`@discovery`, `@system-architect`, `@qa`, `@devops`).
- Include **adversarial negative test cases** (e.g., intentionally broken TypeScript builds, failing Playwright multi-tag selectors, and bloated 2,000-line log files) to ensure `@qa` and `@devops` reject broken work instead of hallucinating approval.