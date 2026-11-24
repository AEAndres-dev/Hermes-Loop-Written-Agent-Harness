---
inclusion: manual
---
# End-to-End Dev Story Walkthrough (Reference Scenario: `US-04`)

## Daytime Production Flow (Building the App)
1. **Story Intake (`@user` -> `@pm`):**
   `@user` posts in Hermes: `"@pm Spec out US-04: Pastel color-coding for sticky notes and #tag filtering."`
2. **Local Context Gathering (`@pm` -> `@discovery` & `@system-architect`):**
   `@pm` (Nemotron) delegates repo inspection to local workers. `@discovery` greps `src/types/note.ts` and returns the interface in <120 words; `@system-architect` reads the affected modules and returns a short technical design (files to touch, schema changes, risks) in <200 words.
3. **Dev Story Lock (`@pm` -> `@user`):**
   `@pm` synthesizes both local briefs into a structured Dev Story with explicit acceptance criteria and hands off to `@user` in VS Code Cline.
4. **Implementation (`@user` + Cline / Nemotron):**
   `@user` executes the Dev Story in Cline (using local context distillation to keep prompts lean) and pushes `feat/us-04`.
5. **Zero-Cloud Verification Gate (`@devops` -> `@qa`):**
   - `@devops` (local MiMo 9B) runs `npx tsc --noEmit && npm run build`. If it fails, `@devops` sends the exact error line straight to `@user` without waking `@pm`.
   - `@qa` (local MiMo 9B) runs `npm test` and Playwright E2E checks. If all assertions pass, `@qa` tags `@pm` for final Kanban closure.

## Night-Shift Evolutionary Flow (Upgrading the Harness)
1. **Trigger:** After Sprint 1, `@user` notices `@discovery` leaked 900 tokens on one ticket and `@qa` missed a multi-tag Playwright failure.
2. **Offline Evolution:** `@user` adds those two edge cases to `exams/notes-app/exam_train.json` and runs `python scripts/evolve.py --exam exams/notes-app` overnight on the RTX 5070.
3. **Promotion:** `evolve.py` generates 4 candidate edits to `discovery/SOUL.md` and `qa/SOUL.md`, grades them deterministically with `grade.py`, and promotes the highest-scoring variants to `v2` via `sync_to_hermes.py` before the next morning's sprint (`US-05`).