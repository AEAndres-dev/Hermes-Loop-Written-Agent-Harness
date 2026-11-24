---
inclusion: always
---
# Hermes Group Chat Topology: Queen Bee + Local Worker Bees

## 1. Architectural Principle
To operate within free cloud API limits (RPM/RPD/TPM) while maximizing local GPU throughput, our Hermes Agent multi-bot group chat uses an asymmetric **Queen Bee + Worker Bees** topology. Only the Project Manager (`@pm`) connects to a free cloud endpoint (`Nemotron 3.5 Super VL`). All execution, inspection, testing, and context-compression roles run locally on a single shared `llama.cpp` server (`http://127.0.0.1:8080/v1`) powered by an NVIDIA RTX 5070 (8GB VRAM).

## 2. Profile & Endpoint Allocation (`~/.hermes/profiles/`)
| Profile | Role | Model Endpoint | Allowed Tools | Token & Output Constraints |
| :--- | :--- | :--- | :--- | :--- |
| **`@pm`** | Queen Bee (Executive Orchestrator) | **Cloud Free Tier:** `Nemotron 3.5 Super VL` | `kanban`, `file_read` (metadata/specs only) | Max 3 cloud calls per User Story. Never reads raw logs or large files. |
| **`@discovery`** | Product Discovery & Alignment | **Local:** `MiMo-V2.6-Distill-Qwen-9B` (Q4_K_M) | `file_search`, `grep`, `file_read` | Output capped at <150 words; returns TypeScript interfaces and file paths only. |
| **`@system-architect`** | Senior System Architect | **Local:** `MiMo-V2.6-Distill-Qwen-9B` (Q4_K_M) | `file_search`, `grep`, `file_read` | Outputs a short technical design: affected modules, API/schema changes, risks and dependency/license flags. |
| **`@qa`** | Deterministic QA Gate | **Local:** `MiMo-V2.6-Distill-Qwen-9B` (Q4_K_M) | `terminal` (test runners), `browser` (Playwright) | Must run compound test scripts; extracts exact `stderr` lines on failure. |
| **`@devops`** | Build, Typecheck & Git Hygiene | **Local:** `MiMo-V2.6-Distill-Qwen-9B` (Q4_K_M) | `terminal` (`tsc`, `vite build`, `git`), `github` | Enforces `exit_code == 0` before `@qa` runs; bounces compile errors directly to `@user`. |

## 3. Hardware & Gateway Guardrails (RTX 5070 8GB VRAM)
- **Single-Model Hot Residency:** All four worker profiles point to `http://127.0.0.1:8080/v1` serving `MiMo-V2.6-Distill-Qwen-9B` (Q4_K_M, ~5.84 GB weights) with `--chat-template-file mimo-v2.6-distill-chat-template.jinja`, `--flash-attn on`, and quantized KV cache (`-ctk q4_0 -ctv q4_0`) to prevent VRAM spillover.
- **Context Firewall (`auxiliary.compression` & `auxiliary.group_router`):** Every Hermes profile's `config.yaml` must route `auxiliary.compression` and `auxiliary.group_router` to the local `http://127.0.0.1:8080/v1` endpoint. Local workers compress raw terminal traces and repo trees before `@pm` ever ingests them.
- **Gateway Responder Mode:** Configure the group room router so `@pm` acts as the sole lead responder (`a lead that hands the message on`), preventing accidental 5-bot cloud reply cascades.