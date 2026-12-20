import { isFixtureMode, request } from './client';
import type {
  ConnectInfo,
  Event,
  FactVersion,
  FaultSpec,
  HealthStatus,
  Overview,
  ReplayTimeline,
  RunAnalytics,
  RunGraph,
  RunSummary,
} from './contract-types';
import {
  buildFixtureReplay,
  createFixtureSandboxRun,
  FIXTURE_ANALYTICS,
  FIXTURE_EVENTS,
  FIXTURE_GRAPHS,
  FIXTURE_HEALTH,
  FIXTURE_MEMORY_HISTORY,
  FIXTURE_RUNS,
} from '../test/fixtures';

export const api = {
  async getHealth(): Promise<HealthStatus> {
    if (isFixtureMode()) return FIXTURE_HEALTH;
    return request<HealthStatus>('/api/health');
  },

  async getOverview(days: 7 | 30 | 90 = 7): Promise<Overview> {
    if (isFixtureMode()) {
      const total = FIXTURE_RUNS.length;
      const failed = FIXTURE_RUNS.filter((r) => r.status === 'failed');
      const succeeded = FIXTURE_RUNS.filter((r) => r.status === 'succeeded');
      const running = FIXTURE_RUNS.filter((r) => r.status === 'running');
      const expectedTokens = FIXTURE_RUNS.reduce((a, r) => a + (r.total_tokens ?? 0), 0);
      const replayable = FIXTURE_RUNS.filter((r) => r.status !== 'running');
      const tokensSaved = replayable.reduce(
        (a, r) => a + Math.round((r.total_tokens ?? 0) * 0.25),
        0,
      );
      const expectedCost = FIXTURE_RUNS.reduce((a, r) => a + (r.estimated_cost_usd ?? 0), 0);
      const costSaved = replayable.reduce(
        (a, r) => a + Number(((r.estimated_cost_usd ?? 0) * 0.25).toFixed(6)),
        0,
      );
      const latest = failed[0];
      return {
        window_days: days,
        since: new Date(Date.now() - days * 86400_000).toISOString(),
        generated_at: new Date().toISOString(),
        totals: {
          total_runs: total,
          failed_runs: failed.length,
          succeeded_runs: succeeded.length,
          running_runs: running.length,
          awaiting_approval: 0,
          expected_tokens: expectedTokens,
          tokens_saved: tokensSaved,
          expected_cost_usd: expectedCost,
          cost_saved_usd: costSaved,
          cost_complete: true,
        },
        daily: FIXTURE_RUNS.map((r) => {
          const tok = r.total_tokens ?? 0;
          const savedTok = r.status !== 'running' ? Math.round(tok * 0.25) : 0;
          const savedCost =
            r.status !== 'running' && r.estimated_cost_usd !== null
              ? Number((r.estimated_cost_usd * 0.25).toFixed(6))
              : null;
          return {
            date: r.started_at.slice(0, 10),
            runs: 1,
            failed_runs: r.status === 'failed' ? 1 : 0,
            expected_tokens: tok,
            tokens_saved: savedTok,
            expected_cost_usd: r.estimated_cost_usd,
            cost_saved_usd: savedCost,
          };
        }).reverse(),
        insights: {
          replay_tokens_saved: tokensSaved,
          resume_tokens_saved: 0,
          cost_avoided_usd: costSaved,
          failures_needing_investigation: failed.length,
          root_cause_confirmed: failed.filter((r) => r.root_cause?.confidence === 'confirmed').length,
          root_cause_suspected: failed.filter((r) => r.root_cause?.confidence === 'suspected').length,
        },
        latest_failure: latest
          ? {
              run_id: latest.run_id,
              task: latest.task,
              started_at: latest.started_at,
              is_sandbox: latest.is_sandbox,
              fault_labels: latest.faults.map((f) => f.kind),
              root_cause_title: latest.faults[0]?.kind ?? 'Execution failure',
              root_cause_confidence: latest.root_cause?.confidence ?? null,
              affected_steps: latest.root_cause?.affected_event_ids.length ?? null,
            }
          : null,
      };
    }
    return request<Overview>(`/api/overview?days=${days}`);
  },

  async getConnectInfo(): Promise<ConnectInfo | null> {
    if (isFixtureMode()) return null;
    return request<ConnectInfo>('/api/connect');
  },

  async listRuns(limit = 50): Promise<RunSummary[]> {
    if (isFixtureMode()) return [...FIXTURE_RUNS];
    return request<RunSummary[]>(`/api/runs?limit=${limit}`);
  },

  async getRun(runId: string): Promise<RunSummary> {
    if (isFixtureMode()) {
      const found = FIXTURE_RUNS.find((r) => r.run_id === runId);
      if (!found) throw new Error('Run not found');
      return { ...found };
    }
    return request<RunSummary>(`/api/runs/${encodeURIComponent(runId)}`);
  },

  async startRun(payload: {
    task?: string;
    faults?: FaultSpec[];
  }): Promise<{ run_id: string }> {
    if (isFixtureMode()) {
      const created = createFixtureSandboxRun(
        payload.task ?? '',
        payload.faults ?? [],
      );
      return { run_id: created.run_id };
    }
    return request<{ run_id: string }>('/api/runs', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async injectFailure(
    runId: string,
    faults: FaultSpec[],
  ): Promise<{ run_id: string }> {
    if (isFixtureMode()) {
      const source = FIXTURE_RUNS.find((r) => r.run_id === runId);
      const created = createFixtureSandboxRun(source?.task ?? '', faults);
      return { run_id: created.run_id };
    }
    return request<{ run_id: string }>(
      `/api/runs/${encodeURIComponent(runId)}/inject-failure`,
      {
        method: 'POST',
        body: JSON.stringify({ faults }),
      },
    );
  },

  async getRunEvents(
    runId: string,
    afterSequence?: number,
  ): Promise<Event[]> {
    if (isFixtureMode()) {
      const evts = FIXTURE_EVENTS[runId] ?? [];
      return afterSequence !== undefined
        ? evts.filter((e) => (e.sequence ?? 0) > afterSequence)
        : evts;
    }
    const q =
      afterSequence !== undefined ? `?after_sequence=${afterSequence}` : '';
    return request<Event[]>(`/api/runs/${encodeURIComponent(runId)}/events${q}`);
  },

  async getRunGraph(runId: string): Promise<RunGraph> {
    if (isFixtureMode()) {
      return FIXTURE_GRAPHS[runId] ?? { nodes: [], edges: [] };
    }
    return request<RunGraph>(`/api/runs/${encodeURIComponent(runId)}/graph`);
  },

  async getRunReplay(runId: string): Promise<ReplayTimeline> {
    if (isFixtureMode()) {
      return buildFixtureReplay(runId);
    }
    return request<ReplayTimeline>(
      `/api/runs/${encodeURIComponent(runId)}/replay`,
    );
  },

  async getRunAnalytics(runId: string): Promise<RunAnalytics> {
    if (isFixtureMode()) {
      return (
        FIXTURE_ANALYTICS[runId] ?? {
          run_id: runId,
          duration_ms: null,
          input_tokens: null,
          output_tokens: null,
          estimated_cost_usd: null,
          pricing_version: null,
          per_agent: [],
        }
      );
    }
    return request<RunAnalytics>(
      `/api/runs/${encodeURIComponent(runId)}/analytics`,
    );
  },

  async flagEvent(eventId: string, reason: string): Promise<Event> {
    if (isFixtureMode()) {
      for (const events of Object.values(FIXTURE_EVENTS)) {
        const idx = events.findIndex((e) => e.event_id === eventId);
        if (idx !== -1) {
          const updated: Event = {
            ...events[idx],
            status: 'flagged',
            flags: Array.from(new Set([...events[idx].flags, 'manual'])),
            metadata: { ...events[idx].metadata, flag_reason: reason },
          };
          events[idx] = updated;
          return updated;
        }
      }
      throw new Error('Event not found');
    }
    return request<Event>(`/api/events/${encodeURIComponent(eventId)}/flag`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    });
  },

  async getMemoryHistory(
    factId: string,
    projectId = 'demo',
    userId?: string | null,
  ): Promise<FactVersion[]> {
    if (isFixtureMode()) {
      return FIXTURE_MEMORY_HISTORY[factId] ?? [];
    }
    const params = new URLSearchParams({ project_id: projectId });
    if (userId) params.set('user_id', userId);
    return request<FactVersion[]>(
      `/api/memory/facts/${encodeURIComponent(factId)}/history?${params.toString()}`,
    );
  },
};
