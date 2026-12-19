# AI agents: low-level design

The HLD and LLD show the layers and ports. This document shows what happens *inside* the AI-agent
packages: the LangGraph workflow, the memory engine's save and search flows, the classes and their
injected dependencies, how root cause walks the recorded links, and how runs are validated and scored.
Diagrams are Mermaid (rendered on GitHub).

## 1. The LangGraph workflow

Four nodes in a straight line. `traced_node(agent, reads, writes)` wraps each one: it records
`agent_started`, the spans, `state_update` and `agent_completed`, and keeps `_provenance` (state field
→ the `agent_completed` that produced it). `reads` decides which producers become the agent's
recorded inputs; nodes never touch `_provenance`.

```mermaid
flowchart LR
    S([run_started<br/>state: task]) --> P
    P["Planner<br/>reads: task<br/>writes: plan"] --> R
    R["Research<br/>reads: task, plan<br/>writes: facts"] --> A
    A["Analysis<br/>reads: task, facts<br/>writes: report"] --> V
    V["Validator (no LLM)<br/>reads: task, report<br/>writes: validation"] --> E([run_completed<br/>succeeded / failed])

    P -. "ChatModel.complete_json(Plan)" .-> LLM[(LLM)]
    R -. "search_products()" .-> T[(scooters.json)]
    R -. "save_fact × 20" .-> M[(memory)]
    A -. "search × 5" .-> M
    A -. "complete_json(Recommendation)" .-> LLM
    V -. "compare claims" .-> T
```

| Node | Reads | Writes | Model call | Fault hooks that fire here |
| --- | --- | --- | --- | --- |
| Planner | `task` | `plan` (3 tasks) | `Plan` schema | `transform_state` |
| Research | `task`, `plan` | `facts` (20 fact keys) | none | `before_tool` (inside the tool span), `transform_memory_fact` (per fact, marks the *next* `memory_save`), `transform_state` |
| Analysis | `task`, `facts` | `report` (recommendation, claims, considered scooters, budget) | `Recommendation` schema | `transform_output` (marks the agent's output), `transform_state` |
| Validator | `task`, `report` | `validation` (verdict, failed claims) | none | `force_validation_failure` (inside the validation span), `transform_state` |

Each node's return value passes through `fault_plan.transform_state(agent, update)` before
`traced_node` records it. Every hook that changes something records an `injected_fault` event first
(evidence) and then marks the altered step `injected`, keeping both values in its metadata.

**Inside Analysis:** it reads `facts`, runs one memory search per scooter plus one for the task, and
calls `note_consumed(search ids)`. It sends the model only the retrieved facts plus `budget_inr` and
the dataset's `selection_rule`, then checks every returned claim. The `fact_key` must be one it
retrieved, and the value must be copied exactly from that fact's content; anything else fails the
node with `schema_invalid`.

**Inside Validator** (deterministic). It fails the run when any of these is wrong:
1. a claimed value differs from `scooters.json`;
2. the recommended scooter is unknown or over budget;
3. the detail claims describe a different scooter than the one recommended;
4. the recommendation is not what `selection_rule` picks. This is the judgement check: true facts
   with the wrong choice still fail.

**`run_workflow(run_id, deps)`:** loads the run, picks the memory scope (`baseline`, or
`sandbox-<run_id>` when it has faults), `start_run` → build `FaultPlan` → `graph.invoke(…,
trace_config(ctx))` → `finish_run` → `runs.finish`. A crash becomes an `error` event linked to the
last failed event; it never raises.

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
    A->>S: search(scope, query, limit)
    S->>E: embed([query])
    S->>DB: vector_search (vec0, partition scope_key, is_active = 1, top 20)
    S->>DB: keyword_search (FTS5, same scope, active versions only, top 20)
    S->>S: Reciprocal Rank Fusion: score = Σ 1/(60 + rank)
    S->>DB: log_activity(search: query, version ids, ranks)
    S-->>A: top `limit` SearchResults
    Note over S: the memory_search span's caused_by = the source_event_id<br/>(the memory_save) of every returned version
```

Scopes are enforced in SQL in every query (`scope_key` partition for vectors, `WHERE` on project
and user elsewhere). Updates match on `fact_key` only; similar embeddings never merge facts.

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

    PlannerNode --> ChatModel
    ResearchNode --> MemoryService
    ResearchNode --> FaultPlan
    ResearchNode --> SearchProducts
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
    B -- yes --> C[Terminal failure:<br/>failing validation_result,<br/>else the last failed event]
    C --> D["Walk back from it:<br/>• parent (step → its agent_started)<br/>• consumed (consumer → producer)<br/>• agent_completed → every step inside its agent"]
    D --> E[Faulty ancestors: failed, injected,<br/>schema_invalid, tool_exception, validation_failed, manual<br/>injected_fault events are evidence only]
    E --> F{Any faulty ancestor?}
    F -- yes --> G[Root = the one with the lowest sequence]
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

## 5. Validation and scoring

Checks during a run: schema (every model reply), grounding (claims copied from retrieved facts),
Validator (facts, budget, consistency, selection rule). After a run: root cause, plus a scorecard
(`evaluation.score_run`) and the benchmark (`memoryleak eval`). Metrics and thresholds:
[docs/evaluation.md](../evaluation.md).
