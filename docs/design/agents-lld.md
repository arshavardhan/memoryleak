# AI agents: low-level design

The HLD and LLD show the layers and ports. This document shows what happens *inside* the AI-agent
packages: the LangGraph workflow, the memory engine's save and search flows, the classes and their
injected dependencies, how root cause walks the recorded links, and how runs are validated and scored.
Diagrams are Mermaid (rendered on GitHub).

## 1. The LangGraph workflow

A validated, retrying, checkpointed graph (v0.3, ADR 0004). Every step's output goes through a
deterministic **gate** before the next step may use it. A gate that finds problems sends the step
back once with the problems as feedback; a second failure halts the run with a failed validation.
Research fans out one worker per scooter in parallel (`Send`). With `require_approval` the run pauses
before the Validator until a person decides (`interrupt`). A SQLite checkpointer keeps the graph state
after every step, so a paused run survives a restart and a crashed run resumes where it stopped.

This is LangGraph's own drawing of the compiled graph (`graph.get_graph().draw_mermaid()`, with
approval on; dotted arrows are conditional edges):

```mermaid
graph TD;
	__start__([<p>__start__</p>]):::first
	planner(planner)
	plan_gate(plan_gate)
	research(research)
	research_worker(research_worker)
	research_join(research_join)
	research_gate(research_gate)
	analysis(analysis)
	analysis_gate(analysis_gate)
	approval(approval)
	validator(validator)
	__end__([<p>__end__</p>]):::last
	__start__ --> planner;
	analysis --> analysis_gate;
	analysis_gate -.-> __end__;
	analysis_gate -.-> analysis;
	analysis_gate -.-> approval;
	approval -.-> __end__;
	approval -.-> validator;
	plan_gate -.-> __end__;
	plan_gate -.-> planner;
	plan_gate -.-> research;
	planner --> plan_gate;
	research -.-> research_join;
	research -.-> research_worker;
	research_gate -.-> __end__;
	research_gate -.-> analysis;
	research_gate -.-> research;
	research_join --> research_gate;
	research_worker --> research_join;
	validator --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

| Node | Agent / step | Reads | Writes | Model call | Fault hooks |
| --- | --- | --- | --- | --- | --- |
| `planner` | planner / planner (counts an attempt) | `task`, `feedback` | `plan` | `Plan` schema | `transform_state` |
| `plan_gate` | plan_gate / planner | `plan`, `step_errors` | `gates` (+ `feedback` or `validation`) | none | none |
| `research` | research / research (counts) | `task`, `plan` | `products` | none | `before_tool` |
| `research_worker` × N | research / research | `product` (its `Send` payload) | `research_results` (appended) | none | `transform_memory_fact` |
| `research_join` | research / research | `research_results` | `facts` (this attempt's, in product order) | none | `transform_state` |
| `research_gate` | research_gate / research | `products`, `facts` | `gates` | none | none |
| `analysis` | analysis / analysis (counts) | `task`, `facts`, `feedback` | `report`, `retrieved`, `memory_warnings` | `Recommendation` schema | `transform_output`, `transform_state` |
| `analysis_gate` | analysis_gate / analysis | `report`, `retrieved`, `step_errors` | `gates` | none | none |
| `approval` (optional) | approval | `report`, `gates` | `approval` | none (a person) | none |
| `validator` | validator | `task`, `report` | `validation` | none | `force_validation_failure` |

**State reducers.** `research_results` appends (parallel workers); `attempts`, `gates`, `feedback`,
`step_errors` merge as dicts; `_provenance` merges with `observability.merge_provenance` (a field
written by parallel workers keeps a list of producers). `traced_node` records each node's merge rules
on its `state_update` (`metadata.merge`) and `replay.apply_update` follows them, so recorded replay
rebuilds exactly the state LangGraph had.

**Gates** (`agent_runtime/gates.py`, pure, no LLM). They check only what the step had, never the
dataset's ground truth, which stays the Validator's job:

| Gate | Checks |
| --- | --- |
| `plan_gate` | a plan parsed; exactly 3 tasks; non-empty; distinct; ≤ 300 characters |
| `research_gate` | products found; all 5 facts saved for every product (this attempt) |
| `analysis_gate` | grounding (claims copied from *retrieved* facts); coverage (comparison facts for every scooter, details for the pick); the pick is among the retrieved scooters and within budget; the selection rule applied to the *retrieved* values; detail claims describe the pick. Warns (`memory_drift`) when a retrieved fact differs from the baseline value |

Each gate records a `validation_result`: **pass** → succeeded; **retry** → flagged `gate_retry` and the
problems go to the step as `feedback` (the prompt's `previous_attempt_problems`); **fail** (attempts
exhausted, `AGENT_MAX_ATTEMPTS`, default 2) → failed `validation_failed`, `validation.halted_at` names
the gate, and the run ends. A model reply that does not fit the schema even after the adapter's
retries is no longer a crash: the node returns it as `step_errors[step]`, links the failed `llm_call`
as consumed, and the gate retries the step.

**Steps and attempts.** `traced_node(..., step=, counts_attempt=)` stamps `metadata.step` and
`metadata.attempt` on every event recorded inside a node. Root cause and scoring use them: events
from an attempt that a gate rejected are *superseded* and never chosen as the run's failure or root.

**Parallel safety.** The agent-frame and span stacks are context variables, so workers that LangGraph
runs at the same time each see only their own frame; every `memory_save` is the child of the worker
that made it. `AGENT_MAX_CONCURRENCY` (default 4) bounds the pool; fixtures use 1 for determinism.

**Inside Analysis:** it searches memory once per scooter plus once for the task, with a metadata
filter limited to this run's fact keys (`fact_key eq …` operands), notes the searches as consumed, and
sends the model only the retrieved facts, `budget_inr` and the dataset's `selection_rule`.

**Inside Validator** (deterministic, after the gates). It fails the run when a claimed value differs
from `scooters.json`, the pick is unknown or over budget, details describe another scooter, or the pick
is not what `selection_rule` chooses. Gates catch what a step can know; the Validator catches what
only ground truth shows (e.g. a poisoned fact that was faithfully copied).

**Entry points (`agent_runtime/workflow.py`).**
- `run_workflow(run_id, deps)`: `start_run` (initial state + options) → `graph.invoke` with
  `thread_id = run_id`. If it pauses at `approval`, the run stays `running` with
  `awaiting_approval = true` and no `run_completed`. Otherwise `finish_run` → `runs.finish`. A crash is
  an `error` event; it never raises.
- `resume_check(run_id, deps)` → `("approval" | "crash", next nodes)` or `CannotResume`.
- `resume_workflow(run_id, deps, decision=)`: `observability.resume_run` reuses the run's original
  `run_started` id and trace id (kept in the checkpoint's `_trace`), records a `state_update` with
  `metadata.resumed`, then `Command(resume=decision)` (approval) or `invoke(None)` (crash: continue from
  the last checkpoint; completed steps are not repeated).

## 2. Memory engine flows

### Save

```mermaid
sequenceDiagram
    participant R as Research node
    participant S as DefaultMemoryService
    participant O as observability.span
    participant E as EmbeddingProvider
    participant DB as SqliteMemoryRepository
    R->>S: save_fact(scope, key, content, metadata)
    S->>S: validate scope + fact (format, size, JSON metadata)
    S->>O: open memory_save span (event id pre-generated)
    S->>DB: active_version(scope, key)
    alt same content as the active version
        S->>DB: log_activity(save, unchanged)
        S-->>R: active version (span metadata.unchanged = true)
    else new or changed
        S->>E: embed([content]) (retries, timeout)
        E-->>S: vector (exact dimensions, else EmbeddingError and nothing stored)
        S->>DB: upsert_version (one BEGIN IMMEDIATE transaction)
        Note over DB: upsert memory_facts · insert version (agent, run, source_event_id = span id)<br/>insert vector (is_active=1) + FTS row · old vector is_active=0<br/>point active_version_id · write save activity
        DB-->>S: FactVersion
        S-->>R: FactVersion (span output: fact_id, version_id, key, version, content)
    end
```

### Search

```mermaid
sequenceDiagram
    participant A as Analysis node
    participant S as DefaultMemoryService
    participant E as EmbeddingProvider
    participant DB as SqliteMemoryRepository
    A->>S: search(scope, query, limit, filter?, threshold?, include_forgotten?)
    S->>S: validate filter (operators, depth ≤ 5, ≤ 200 operands) and threshold (0-1)
    S->>E: embed([query])
    S->>DB: vector_search (vec0, partition scope_key, is_active = 1, top 20, or 200 with a filter or threshold)
    S->>DB: keyword_search (FTS5, same scope, active versions only, same pool)
    S->>S: drop forgotten (expires_at passed) and filtered-out versions, re-rank each list
    S->>S: Reciprocal Rank Fusion: score = Σ 1/(60 + rank)
    S->>DB: similarities (cosine, 1 - vec_distance_cosine) for the fused results
    S->>S: drop results below threshold, keep top `limit`
    S->>DB: log_activity(search: query, version ids, ranks)
    S-->>A: SearchResults (score, ranks, similarity)
    Note over S: the memory_search span's caused_by = the source_event_id<br/>(the memory_save) of every returned version
```

Scopes are enforced in SQL in every query (`scope_key` partition for vectors, `WHERE` on project
and user elsewhere). Updates match on `fact_key` only; similar embeddings never merge facts.

**Ideas taken from Supermemory's docs, built locally (ADR 0004):** a new value for a key records an
**updates** relation (`metadata.relation`, `updates_version_id`, `previous_content`); the old version
stays in history. A fact can be **forgotten** by time (`save_fact(..., expires_at=)`): search skips it
unless `include_forgotten`, history keeps it. Search takes Supermemory's **filter** shape
(`eq`/`neq`/`gt`/`gte`/`lt`/`lte`/`contains`/`notContains`/`arrayContains`/`arrayNotContains`, nested
`and`/`or`) and a **similarity threshold**. New for MEMORY LEAK: a save into a `sandbox-*` scope whose
value differs from the `baseline` scope's current value is marked `diverges_from_baseline` (memory
drift), on the version and on the `memory_save` event; the analysis gate surfaces it as a warning.

## 3. Classes and dependencies

```mermaid
classDiagram
    direction LR
    class FaultPlan {
      +from_specs(specs, defaults) FaultPlan
      +before_tool(agent, tool)
      +transform_output(agent, output) dict
      +transform_state(agent, update) dict
      +transform_memory_fact(agent, key, content) str
      +force_validation_failure(agent) bool
    }
    class FaultHandler {
      <<registered by FaultKind>>
      +spec: FaultSpec
      +validate()
      #_inject(original, injected, target)
    }
    FaultHandler <|-- WrongOutputHandler
    FaultHandler <|-- ToolErrorHandler
    FaultHandler <|-- CorruptStateHandler
    FaultHandler <|-- MemoryPoisonHandler
    FaultHandler <|-- ValidationFailureHandler
    FaultPlan o-- "0..*" FaultHandler

    class ChatModel {
      <<Protocol>>
      +complete_json(messages, schema) tuple
    }
    ChatModel <|.. OpenAICompatibleChatModel
    ChatModel <|.. FakeChatModel

    class MemoryService {
      <<Protocol>>
      +save_fact() FactVersion
      +search() SearchResult[]
      +get_history() FactVersion[]
    }
    MemoryService <|.. DefaultMemoryService
    DefaultMemoryService --> MemoryRepository
    DefaultMemoryService --> EmbeddingProvider
    MemoryRepository <|.. SqliteMemoryRepository
    MemoryRepository <|.. InMemoryMemoryRepository

    class Gate {
      +step: str
      +max_attempts: int
      +problems(state) Problem[]
      +warnings(state) dict[]
    }
    Gate <|-- PlanGate
    Gate <|-- ResearchGate
    Gate <|-- AnalysisGate
    PlannerNode --> ChatModel
    ResearchNode --> SearchProducts
    ResearchWorker --> MemoryService
    ResearchWorker --> FaultPlan
    AnalysisNode --> ChatModel
    AnalysisNode --> MemoryService
    AnalysisNode --> FaultPlan
    ValidatorNode --> Dataset
    ValidatorNode --> FaultPlan
```

- **Open/closed:** a new fault kind is one new `FaultHandler` subclass with `@register`; nothing else
  changes. A new model provider is one new `ChatModel` implementation.
- **Dependency injection:** nodes receive everything through their constructors; `build_graph`
  wires them; `app_core.build_container` is the only composition root. `agent_runtime` depends on
  the `MemoryService` port, never on the memory engine (an import-linter rule).
- **Both chat adapters** record the `llm_call` span through the same `traced_completion` helper,
  so real and fake calls produce identical events.

## 4. Root cause: walking the recorded links

```mermaid
flowchart TD
    A[All events + dependency rows] --> B{Any failure?}
    B -- no --> N[confidence = none]
    B -- yes --> C0
    C[Terminal failure:<br/>failing validation_result,<br/>else the last failed event]
    C0["Ignore superseded events (an attempt a gate rejected)<br/>and failures before the latest resume"] --> C
    C --> D["Walk back from it:<br/>• parent (step → its agent_started)<br/>• consumed (consumer → producer)<br/>• agent_completed → every step inside its agent"]
    D --> E[Faulty ancestors: failed, injected,<br/>schema_invalid, tool_exception, validation_failed, manual<br/>injected_fault events are evidence only]
    E --> F{Any faulty ancestor?}
    F -- yes --> G[Root = the non-superseded one<br/>with the lowest sequence]
    F -- "only the terminal" --> H{Validator named a fact?}
    H -- yes --> I[Root = newest consumed memory_save of that fact<br/>confidence = suspected]
    H -- no --> J[Root = the terminal failure]
    G --> K["confirmed if injected / failed / schema_invalid / tool_exception<br/>suspected if only flagged manual"]
    I --> L
    J --> L
    K --> L["Impact path = shortest forward path root → terminal<br/>Affected = descendants along consumed links + the path<br/>Evidence = short specific lines"]
```

Links come from recorded dependency rows. One exception is read off recorded data, never guessed:
if a `memory_search` lists in its recorded results a version written by a `memory_save` of the same
run but did not record that link, the link is **derived**. The evidence says so, the graph edge has
`derived: true`, and the run's trace-integrity score drops.

Example (`memory_poison`): `memory_save scooter:volta-x1:range_km v1` (injected: 115 → 40) →
`memory_search 'volta x1'` → `agent_completed analysis` → `agent_started validator` →
`validation_result` (expected 115, got 40). Confidence: confirmed.

Example (`wrong_output`): the analysis gate rejects attempt 1 (selection rule: expected volta-x1, got
zippa-city) and retries; attempt 2 is swapped again and the gate halts the run. The root is attempt
2's injected `state_update`, and the evidence adds "analysis_gate rejected analysis attempt 1 of 2 …
and retried it".

## 5. Validation and scoring

Checks during a run: schema (every model reply, adapter retries), the three step gates (with one
retry and feedback), the optional human approval, then the Validator (facts, budget, consistency,
selection rule) against ground truth. After a run: root cause, plus a scorecard
(`evaluation.score_run`, now with attempts per step, gate rejections, first-pass and memory drift)
and the benchmark (`memoryleak eval`, now with first-pass rate and mean attempts per step). Metrics and thresholds:
[docs/evaluation.md](../evaluation.md).

## 6. Production controls (ADR 0005)

```mermaid
flowchart LR
    R([run requested]) --> PF{"preflight<br/>GET /models"}
    PF -- "server down / model not pulled" --> X1[error event with the fix<br/>run failed]
    PF -- ok --> N[node starts]
    N --> G{"RunGuard.check<br/>cancel? deadline?"}
    G -- stop --> X2["node failed: cancelled / limit_exceeded<br/>error event, run failed"]
    G -- go --> C{"model call?"}
    C -- yes --> G2{"calls / tokens left?"}
    G2 -- no --> X2
    G2 -- yes --> F{"primary model"}
    F -- ProviderError --> FB["fallback model<br/>(primary call: recovered_by)"]
    F -- ok --> IG
    FB --> IG
    C -- no --> IG["node work<br/>Analysis: input guard on facts,<br/>output guard on summary"]
    IG --> N
```

- **Heartbeat:** `RunService` stamps `heartbeat_at` every 15 s for the runs it executes. At startup,
  runs that are `running`, not paused, and silent for 120 s are recorded as `OrphanedRun` and become
  resumable.
- **Input guard:** a blocked fact becomes a `guardrail` problem. The analysis gate cannot fix that by
  retrying, so it halts the run at once. Root cause blames the earliest faulty step on the path: the
  planted `memory_save` when the injection was a fault, otherwise the guard's own event.
- **What root cause ignores:** a failed model call that the fallback redid (`recovered_by`), an
  attempt that a gate retried, and failures before the latest resume.
