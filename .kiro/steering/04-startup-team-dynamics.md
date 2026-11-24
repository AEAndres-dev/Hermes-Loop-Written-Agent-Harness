---
inclusion: manual
---
# Mini-Startup Organizational Dynamics & Compute Allocation

## 1. Executive & Operational Hierarchy
Our development workflow mirrors a lean software startup where frontier cloud reasoning is reserved strictly for upfront governance and high-leverage architectural execution, while local GPU compute handles continuous operations and overnight self-improvement:

- **Kiro Pro / Opus 5.5 ($20/mo sub) = The Board / External Auditor (*Deus Ex Machina*):**
  Touches the project **once upfront** to architect the `Hermes-Loop-Written-Agent-Harness` repository, generate baseline `SOUL.md` files, and compile the permanent 100-question evaluation suite and `grade.py`. Never runs in the daily coding loop.
- **Nemotron 3.5 Super VL (Cloud Free Tier) = The President / Executive Orchestrator:**
  High-throughput, multimodal reasoning engine serving two high-leverage roles:
  1. **`@pm` (Queen Bee)** inside Hermes Group Chat—synthesizing worker briefs, locking Dev Stories, and signing off on completed sprints.
  2. **Primary Coding Engine** inside VS Code Cline—writing multi-file features and inspecting UI screenshots.
- **Local Models on RTX 5070 (8GB VRAM) = The Operational Staff & Night-Shift Harness Mutator:**
  Fast, zero-cost local workers (`MiMo-V2.6-Distill-Qwen-9B` for tool-calling day shifts; `Gemma 4 E4B IT QAT` or `MiMo-9B` for night-shift `SOUL.md` mutations) running 24/7 inside an 8GB VRAM envelope.
- **User (`@user`) = Scrum Team Lead (in VS Code + Cline):**
  Owns product vision, feeds User Stories into Hermes, drives implementation in Cline, and intervenes if a ticket trips the `MAX_RETRIES = 2` circuit breaker.

## 2. Circuit Breakers & Cloud Quota Protection
- **No Unbounded Retry Loops:** If `@qa` rejects Cline's implementation twice (`MAX_RETRIES = 2`), the harness halts automated cloud retries, locks the ticket, and escalates directly to `@user` in Hermes to preserve daily free-tier RPD limits.
- **Capture Production Scars into the Exam:** Whenever a real-world bug trips the circuit breaker during daytime app development, `@user` logs that edge case into `exams/<project>/exam_train.json` so the night-shift loop evolves the harness to prevent that failure class on future stories.