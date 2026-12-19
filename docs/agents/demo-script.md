# Demo script (Step 9) and pitch-claim check

Task: "Which electric scooter under ₹1.5 lakh should a Bengaluru commuter buy?" (fictional dataset:
Volta X1, Zippa City, Kaveri E2, Ampro Lite; Volta X1 is the right answer).

## Script (≈ 4 minutes)

| # | Action | What the audience sees | Backed by |
| - | --- | --- | --- |
| 1 | `memoryleak run-demo` (healthy) | Four agents light up live; Validator passes; per-agent duration and tokens | `healthy.json` fixture |
| 2 | Dashboard → Inject failure → `memory_poison` on Research | A new **sandbox** run; one `memory_save` turns red: `scooter:volta-x1:range_km` 115 → 40 | `injected_fault`, injected `memory_save` |
| 3 | Run fails at the Validator | "scooter:volta-x1:range_km expected 115, got 40" | `validation_result.failed_claims` |
| 4 | Root-cause banner | **Confirmed**: memory_save … v1 was injected (original 115, injected 40). Impact path memory_save → memory_search → Analysis → Validator highlighted on the graph | `analyze_run`, `build_graph` |
| 5 | Memory panel on the fact | Writer (Research, this run, event id), version history, readers (the search) — and the **baseline** scope still says 115 | `get_history`, scope isolation test |
| 6 | Replay, step through | State rebuilt step by step; the poisoned value appears in Analysis's claims; "no LLM calls" badge | `build_replay`, import-guard test |
| 7 | Claude Code: "why did run 42 fail?" | `explain_failure` returns the same root cause and evidence | MCP over stdio, same `app_core` |
| 8 | `memoryleak eval` | 5 healthy runs pass (quality ≥ 90), all 5 fault kinds detected with the right root cause; latency and tokens | `evaluation` package, ADR 0003 |

Backup if the LLM provider is down: replay and root cause work on recorded runs with no model.

## Pitch-claim check

| Claim | Status | Evidence |
| --- | --- | --- |
| Root cause with an evidence trail, confirmed vs suspected | **True** | `causal_analysis` tests: each fault kind confirmed; unmarked wrong fact → suspected; never blames an unlinked event |
| Memory forensics: writer, version, readers of every fact | **True** | versions carry `created_by_agent`, `source_run_id`, `source_event_id`; searches list the saves they returned; activity rows |
| Poisoned facts never leak | **True** | sandbox scope `sandbox-<run_id>`; e2e test shows baseline unchanged |
| Replay with no LLM calls | **True** | replay imports only `shared`; subprocess test blocks `openai`, `langgraph`, `agent_runtime`, `memory` |
| Local-first, inside your tools (MCP) | Backend-owned | depends on the backend's `mcp_server`; agents side is pure functions it can call |
| Works with a real model | **Verify before the demo** | `memoryleak eval` on your model (OpenAI key or `scripts/setup_ollama.sh`) |
| Measured quality, not vibes | **True** | scorecard + benchmark thresholds, computed by code from recorded events |
| "Exact cost" | **Do not claim** | cost appears only when `pricing.yaml` is filled in by hand; otherwise "Unavailable" |

Say "sandbox run" and "fictional dataset" out loud; do not describe planned work (roadmap) as done.
