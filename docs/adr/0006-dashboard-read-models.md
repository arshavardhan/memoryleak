# ADR 0006: Backend for the dashboard screens (Overview, run page, Memory, Connect)

- Status: accepted
- Date: 2026-12-19

## Context

The frontend designs for the **Overview** page and the **run page** use data that no endpoint
returned before 0.5. Each item below lists what the screen shows, and what was missing:

| Screen element | What was missing |
| --- | --- |
| Key metrics: total and failed runs, expected tokens and cost, **tokens saved** and **cost saved** | No aggregate over runs; savings were not recorded at all |
| 7 / 30 / 90 day usage charts | No daily series |
| Execution insights, latest failure banner ("Root cause: Poisoned memory fact. Affected steps: 3") | No human root cause title; no affected step count |
| Recent executions: search, Failed / Succeeded / Running filters, Fault and Root cause columns | `GET /api/runs` took only `limit` |
| Root cause card: title, sentence, "3 downstream affected steps" | Only a raw `reason` |
| Execution graph edge label "Consumed memory (poisoned)" | No edge labels |
| Event inspector: "Step 04 of 08", duration, original and injected values, parent and consumed-by links, **View in memory ledger** | Only the raw event; no `GET /api/events/{id}` |
| Tabs: Data Lineage, Failure Impact (root cause, then direct impact, then downstream impact), Memory | None existed |
| Export JSON | None |
| Memory page (ledger) | Only search and single-fact history |
| Connect page | None |

## Decision

Pure read models live in `causal_analysis/insights.py`, built from events with no LLM:
- the root cause card;
- failure impact stages with a specific detail sentence each;
- the event inspector;
- per-fact data lineage.

The overview lives in `app_core/overview.py`, and the Connect page in `app_core/connect.py`.

### Endpoints (all token-protected, all read-only)

| Endpoint | Returns |
| --- | --- |
| `GET /api/overview?days=7\|30\|90` | totals, one row per UTC day, insights, latest failure |
| `GET /api/runs?q=&status=&limit=&offset=` | `q` matches the task or the start of a run id. Rows also carry `fault_labels`, `root_cause_confidence`, `root_cause_title` and `affected_steps` |
| `GET /api/runs/{id}/impact` | the root cause card, plus stages `root_cause`, `direct_impact` and `downstream_impact` |
| `GET /api/runs/{id}/lineage` | per fact: versions saved (injected or drifted), searches that returned it, the agents that consumed it, the value the report claimed, and whether a guardrail blocked it |
| `GET /api/runs/{id}/memory` | every memory save and search the run made |
| `GET /api/runs/{id}/export` | `memoryleak.run/v1` JSON download with run, explanation, impact, analytics, graph, events and dependencies (payloads already redacted) |
| `GET /api/events/{id}` and `/detail` | the event, plus inspector data. `memory.fact_id` and `memory.scope` feed the existing `GET /api/memory/facts/{fact_id}/history` (the "memory ledger") |
| `GET /api/memory/facts?project_id&user_id&q&limit` | the memory page: active facts in a scope, version counts, newest change first |
| `GET /api/connect` | MCP config for Claude Desktop, Claude Code and Cursor; API and WebSocket URLs; SDK and CLI examples. **Never the token.** |

`GET /api/runs/{id}/explain` gains `title`, `description` and `affected_steps`. Graph edges gain
`label`: `consumed memory` or `consumed output`, with ` (poisoned)` or ` (failed)` added when the
source was injected or failed.

### Savings are recorded, not invented

There is a new `savings` table (migration `0004`). It records two kinds of saving:
- **replay**: a recorded replay is served for a finished run. The saving is the run's model tokens,
  because the replay shows the run without calling the model again. It is counted at most once per
  run every 10 minutes, so a page that re-fetches the replay does not inflate it.
- **resume**: a crashed run resumes from its checkpoint. The saving is the tokens of the model calls
  that already succeeded, which the resume does not repeat.

Cost saved uses the run's priced cost in the same proportion. When the model has no price in
`pricing.yaml`, cost is `null`, not 0, and `totals.cost_complete` says whether some runs could not
be priced.

### Root cause titles

- **Injected faults** use the fault kind: memory_poison is "Poisoned memory fact", prompt_injection
  is "Prompt injection in memory", and so on.
- **Real failures** use their flag: `schema_invalid`, `guardrail_blocked`, `cancelled`,
  `limit_exceeded`, `orphaned`, `rejected_by_reviewer`, `manual`, `validation_failed`.
- **Errors** use their type: `ProviderError` is "Model server unavailable".

"Affected steps" counts the distinct nodes downstream of the root.

## Consequences

The overview and the filtered run list scan up to 2000 runs and compute their summaries on each
request. That is fine for a local install. A server version would keep per-run summaries in a
table instead.
