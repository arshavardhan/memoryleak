export type EventType =
  | 'run_started'
  | 'run_completed'
  | 'agent_started'
  | 'agent_completed'
  | 'llm_call'
  | 'tool_call'
  | 'state_update'
  | 'memory_save'
  | 'memory_search'
  | 'validation_result'
  | 'injected_fault'
  | 'error';

export type EventStatus = 'started' | 'succeeded' | 'failed' | 'flagged';
export type RunStatus = 'running' | 'succeeded' | 'failed';
export type AgentName = 'planner' | 'research' | 'analysis' | 'validator';
export type FaultKind =
  | 'wrong_output'
  | 'tool_error'
  | 'corrupt_state'
  | 'validation_failure'
  | 'memory_poison';

export interface Usage {
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
}

export interface Event {
  event_id: string;
  schema_version: '1.0';
  run_id: string;
  project_id: string;
  trace_id: string;
  sequence: number | null;
  parent_event_id: string | null;
  caused_by_event_ids: string[];
  event_type: EventType;
  status: EventStatus;
  agent_name: string | null;
  node_name: string | null;
  started_at: string;
  ended_at: string | null;
  input_payload: Record<string, unknown> | null;
  output_payload: Record<string, unknown> | null;
  tool_name: string | null;
  model_name: string | null;
  usage: Usage | null;
  error_type: string | null;
  error_message: string | null;
  flags: string[];
  is_injected: boolean;
  metadata: Record<string, unknown>;
}

export interface FaultSpec {
  kind: FaultKind;
  target_agent: AgentName;
  params?: Record<string, unknown>;
}

export interface RootCauseReport {
  run_id: string;
  root_cause_event_id: string | null;
  confidence: 'confirmed' | 'suspected' | 'none';
  reason: string;
  evidence: string[];
  affected_event_ids: string[];
  impact_path: string[];
}

export interface RunSummary {
  run_id: string;
  project_id: string;
  task: string;
  status: RunStatus;
  is_sandbox: boolean;
  faults: FaultSpec[];
  started_at: string;
  ended_at: string | null;
  duration_ms: number | null;
  total_tokens: number | null;
  estimated_cost_usd: number | null;
  root_cause_event_id: string | null;
  event_count: number;
  awaiting_approval?: boolean;
  fault_labels?: string[];
  root_cause_confidence?: 'confirmed' | 'suspected' | 'none' | null;
  root_cause_title?: string | null;
  affected_steps?: number | null;
  root_cause?: RootCauseReport | null;
}

export interface OverviewTotals {
  total_runs: number;
  failed_runs: number;
  succeeded_runs: number;
  running_runs: number;
  awaiting_approval: number;
  expected_tokens: number;
  tokens_saved: number;
  expected_cost_usd: number | null;
  cost_saved_usd: number | null;
  cost_complete: boolean;
}

export interface OverviewDay {
  date: string;
  runs: number;
  failed_runs: number;
  expected_tokens: number;
  tokens_saved: number;
  expected_cost_usd: number | null;
  cost_saved_usd: number | null;
}

export interface OverviewInsights {
  replay_tokens_saved: number;
  resume_tokens_saved: number;
  cost_avoided_usd: number | null;
  failures_needing_investigation: number;
  root_cause_confirmed: number;
  root_cause_suspected: number;
}

export interface LatestFailure {
  run_id: string;
  task: string;
  started_at: string;
  is_sandbox: boolean;
  fault_labels: string[];
  root_cause_title: string | null;
  root_cause_confidence: 'confirmed' | 'suspected' | 'none' | null;
  affected_steps: number | null;
}

export interface Overview {
  window_days: number;
  since: string;
  generated_at: string;
  totals: OverviewTotals;
  daily: OverviewDay[];
  insights: OverviewInsights;
  latest_failure: LatestFailure | null;
}

export interface McpClientConfig {
  client: string;
  config_path_hint: string;
  json_config: Record<string, unknown>;
}

export interface ConnectInfo {
  version: string;
  api_base_url: string;
  websocket_url: string;
  token_file: string;
  memoryleak_home: string;
  mcp_command: string[];
  mcp_clients: McpClientConfig[];
  mcp_tools: string[];
  sdk_example: string;
  cli_examples: string[];
}

export type GraphNodeKind =
  | 'agent'
  | 'tool'
  | 'memory_save'
  | 'memory_search'
  | 'validation'
  | 'fault';

export interface GraphNode {
  id: string;
  event_id: string;
  kind: GraphNodeKind;
  label: string;
  agent_name: string | null;
  status: EventStatus;
  sequence: number;
  flags: string[];
  is_root_cause: boolean;
  on_impact_path: boolean;
  is_injected: boolean;
  llm_calls: number;
  tokens: number | null;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  kind: 'parent' | 'consumed';
  on_impact_path: boolean;
}

export interface RunGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface ReplayStep {
  index: number;
  event: Event;
  state_snapshot: Record<string, unknown>;
}

export interface ReplayTimeline {
  run_id: string;
  mode: 'recorded';
  steps: ReplayStep[];
}

export interface AgentMetrics {
  agent_name: string;
  duration_ms: number | null;
  llm_calls: number;
  tool_calls: number;
  retries: number;
  input_tokens: number | null;
  output_tokens: number | null;
  estimated_cost_usd: number | null;
  tool_latency_ms: number | null;
}

export interface RunAnalytics {
  run_id: string;
  duration_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  estimated_cost_usd: number | null;
  pricing_version: string | null;
  per_agent: AgentMetrics[];
}

export interface Scope {
  project_id: string;
  user_id: string | null;
}

export interface FactVersion {
  fact_id: string;
  version_id: string;
  fact_key: string;
  version: number;
  content: string;
  metadata: Record<string, unknown>;
  is_active: boolean;
  created_by_agent: string | null;
  source_run_id: string | null;
  source_event_id: string | null;
  embedding_model: string | null;
  created_at: string;
}

export interface SearchResult {
  fact: FactVersion;
  score: number;
  vector_rank: number | null;
  keyword_rank: number | null;
}

export interface HealthStatus {
  status: 'ok' | 'degraded';
  database: string;
  memory_backend: string;
  memory_fallback: boolean;
  llm_configured: boolean;
  version: string;
}

export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
  };
}

export type WsMessage =
  | { type: 'event_created'; event: Event }
  | { type: 'run_status'; run_id: string; status: RunStatus }
  | { type: 'analysis_ready'; run_id: string };
