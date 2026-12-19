# ADR 0005: Production controls: run limits, cancel, crash recovery, guardrails, fallback model

- Status: accepted
- Date: 2026-12-19
- Builds on: ADR 0004 (validated graph, approval, resume)

## Context

After v0.3, every step was checked and could be retried or resumed. Four things that production
agent systems need were still missing:

1. Nothing bounded a run. A hung or looping local model could use calls, tokens and hours, and a
   person had no way to stop it.
2. If the process died mid-run (laptop sleep, app closed), the run stayed `running` forever.
3. Text from memory went into the model unchecked, and text from the model went out unchecked.
4. One model was a single point of failure. If the model server was down, or the model was not
   pulled, a run only failed after the full retry and timeout path, with a generic message.

## Decision

### Run limits and cancel (`agent_runtime/resilience.py`)

`RunGuard` is created for each run invocation. It is checked at **every node start** (inside
`traced_node`, so the stop is recorded on that node) and **before every model call**
(`GuardedChatModel`). It enforces three limits:

| Limit | Setting | Default |
| --- | --- | --- |
| Wall-clock deadline | `RUN_DEADLINE_SECONDS` | 1800 (Ollama setup: 3600) |
| Model calls | `RUN_MAX_LLM_CALLS` | 12 (a normal run uses 2) |
| Tokens | `RUN_MAX_TOKENS` | 120 000 |

The guard also reads the run's `cancel_requested` flag. It reads it from the database, so a cancel
works across processes: `memoryleak cancel` stops a run that `memoryleak serve` is executing.

Breaking a limit raises `RunLimitExceeded` (flag `limit_exceeded`); a cancel raises `RunCancelled`
(flag `cancelled`). The run fails with an `error` event. A cancelled run cannot be resumed. A run
stopped by a limit can be resumed, and gets a fresh budget.

Cancelling a run that is waiting for approval resumes it, and the approval node stops it at once.

New: `POST /api/runs/{id}/cancel`, `memoryleak cancel <id>`, `RunService.cancel`.

### Heartbeat and crash recovery

`RunService` writes `runs.heartbeat_at` every 15 s for runs it is executing. When a container
starts (server or CLI), `recover_orphans()` looks for runs that are `running`, not paused, and have
no heartbeat for 120 s. Each one gets an `error` event (`OrphanedRun`, flag `orphaned`) and a
`run_completed`. It is then analysed, and can be resumed from its checkpoint with
`memoryleak resume`. The recovery records under the run's original `run_started`, in an isolated
context, so it never leaks a trace context into the caller.

### Guardrails (`agent_runtime/guardrails.py`, no LLM)

- **Input guard (Analysis).** Before any retrieved fact reaches the model, it must look like a fact:
  - one line, at most 200 characters;
  - `<field>: <value>` with a plain value;
  - no prompt-injection patterns: override instructions, role hijack, system-prompt talk, chat
    markup, tool or exfiltration requests, answer steering.

  Blocked facts are removed from the prompt. A `validation_result` span (input `guard: "input"`)
  records them, flagged `guardrail_blocked` and linked to the searches that returned them. The
  analysis gate turns each blocked fact into a `guardrail` problem. This problem cannot be retried,
  because asking the model again cannot fix its input, so the gate halts the run at once.
- **Output guard.** Secrets (OpenAI-style keys, bearer tokens, AWS keys, GitHub tokens, private
  keys, JWTs) are redacted from the model's summary. This is recorded as `guardrail_redacted`, which
  is a warning, not a failure.
- `guardrail_blocked` is a faulty and confirming flag for root cause. When the bad fact was injected
  on purpose, root cause still blames the injected `memory_save`, which is earlier on the path.
- `GUARDRAILS_ENABLED=false` turns both guards off.

New fault kind `prompt_injection` (research): it appends instruction text to the right answer's
range fact at save time. The benchmark now runs six fault kinds.

### Fallback model and circuit breaker

When `FALLBACK_CHAT_MODEL` is set, `FallbackChatModel` calls the primary model first. On a
`ProviderError` it calls the fallback. A schema error is not passed to the fallback, because
schema errors are the gates' job.

After 2 primary failures in a row, the breaker opens for 120 s and calls go straight to the fallback.
After that the primary is tried again.

A primary call that failed and was then redone by the fallback is recorded as failed with
`metadata.recovered_by = "fallback_model"`. Root cause treats it as superseded, so a run the fallback
saved is not blamed on it. If the fallback fails too, the fallback's failure is the root.

### Preflight

Before each run (and before a crash resume), `ModelPreflight` calls `GET {LLM_BASE_URL}/models` once.
A success is cached for 30 s. It fails fast with a fix in the message:
- server not reachable: "Is `ollama serve` running?";
- key refused;
- chat or embedding model not pulled: "run `ollama pull …`".

If only the fallback model is available, the run goes ahead with a warning. `memoryleak doctor`
shows the same check. `PREFLIGHT_CHECK=false` turns it off.

### Contract impact (additive)

- Migration `0003` adds `runs.cancel_requested` and `runs.heartbeat_at`, with matching `Run` fields.
  `RunSummary.cancel_requested` is also added.
- `RunRepository` gains `request_cancel`, `heartbeat` and `stale_running`.
- New errors: `RunAborted` → `RunCancelled`, `RunLimitExceeded`; also `OrphanedRun`.
- `FaultKind.PROMPT_INJECTION`.
- New settings: `RUN_DEADLINE_SECONDS`, `RUN_MAX_LLM_CALLS`, `RUN_MAX_TOKENS`,
  `FALLBACK_CHAT_MODEL`, `GUARDRAILS_ENABLED`, `PREFLIGHT_CHECK`.
- New event flags: `cancelled`, `limit_exceeded`, `orphaned`, `guardrail_blocked`,
  `guardrail_redacted`. New event metadata: `recovered_by`.

## Consequences

- No run can run without bounds, and every stop is recorded with the reason and the step it hit.
- A closed laptop no longer leaves ghost runs; the next start marks them, and they can be resumed.
- Planted instructions in memory never reach the model; the trace shows which fact was blocked and
  why.
- A run whose primary model is down finishes on the fallback, and the trace shows that.
- The input guard is a set of patterns, not a classifier. It catches common injection phrasing and
  anything that does not look like a fact, but it is not a guarantee against every attack.
