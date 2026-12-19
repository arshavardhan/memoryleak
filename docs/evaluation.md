# Evaluation: scoring runs and benchmarking the agents

Every metric is computed by plain code from recorded events and the dataset's ground truth. No LLM
grades another LLM.

## Per-run scorecard (`memoryleak score <run>`, `GET /api/runs/{id}/score`, MCP `score_run`)

| Metric | Definition |
| --- | --- |
| `claim_accuracy` | claims whose value equals the dataset value ÷ all claims |
| `grounding_rate` | claims copied exactly from a fact the agent retrieved ÷ all claims (hallucination check) |
| `coverage` | required claims present ÷ required (price + range for every scooter considered; details for the pick) |
| `retrieval_recall` | required facts that memory search actually returned ÷ required facts |
| `decision_correct` | the recommendation equals the dataset's `selection_rule` pick (judgement) |
| `trace_integrity` | trace checks passed ÷ run: contiguous sequences, start/end events, every step has a recorded parent and dependency row, every agent after the first records its input, every search records the saves it returned, every agent records its searches |
| `derived_links` | links the root-cause walk had to read off recorded results because they were not recorded |
| `fault_detected` | sandbox runs: the run failed |
| `root_cause_correct` | sandbox runs: the reported root cause is the injected step |
| `duration_ms`, `llm_calls`, `retries`, `total_tokens` | from the events (`None` when unavailable) |
| `step_attempts` | highest attempt per gated step (`planner`, `research`, `analysis`); 2 means a gate rejected the first try |
| `gate_rejections` | gate results that were `retry` or `fail` |
| `first_pass` | every gate passed on the first attempt |
| `memory_drift` | retrieved facts whose sandbox value differs from the baseline value |

**Quality score (0–100).**
- **Normal runs:** 30 claim accuracy + 20 decision + 20 grounding + 15 coverage + 10 trace
  integrity + 5 retrieval recall. A run **passes** when it succeeded and scores ≥ 90.
- **Sandbox runs:** 50 detection + 40 root-cause correctness + 10 trace integrity. A run passes when
  the fault was detected *and* blamed on the injected step.

`issues` lists every problem found, in plain words.

## Benchmark (`memoryleak eval`)

```bash
memoryleak eval                                  # 5 healthy runs + 1 run of each of the 5 faults
memoryleak eval --healthy 10 --fault-repeats 3 --json eval.json
```

Runs execute one at a time through the normal `RunService` (stable latency, no overload of a local
model). Each is scored, and the report is saved to `$MEMORY_LEAK_HOME/evals/eval-<time>.json`
(latest: `GET /api/evals/latest`). The command exits 1 if a threshold is missed, so it can gate CI or
a demo.

| Summary metric | Default threshold |
| --- | --- |
| healthy pass rate | 100 % |
| mean quality score (healthy runs) | ≥ 90 |
| fault detection rate (all 5 kinds) | 100 % |
| root-cause accuracy | 100 % |
| also reported | first-pass rate and mean attempts per step (healthy runs), claim accuracy, grounding, decision accuracy, trace integrity, latency p50/p95, tokens per run, retries, per-fault results |

## Reading results

- **Low grounding:** the model invented or "corrected" values. The analysis gate rejects such an
  answer and retries once, so grounding below 100 % on a passing run points at a recording problem.
- **First-pass rate below 100 % with a 100 % pass rate:** the gates are doing their job. A small local
  model slipped and the retry with feedback fixed it. Each retry costs one more model call.
- **Low decision accuracy with high claim accuracy:** the model reads facts correctly but ignores
  the selection rule. Try a stronger chat model.
- **Trace integrity below 100 %:** instrumentation missed a link; `issues` names the event.
- **Latency p95 near `LLM_TIMEOUT_SECONDS`:** raise the timeout, or use a smaller or faster model.
