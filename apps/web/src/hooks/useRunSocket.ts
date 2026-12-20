import { useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { isFixtureMode } from '../api/client';
import { api } from '../api/endpoints';
import { connectRunSocket, type SocketState } from '../api/socket';
import type { Event, RunSummary } from '../api/contract-types';

export function mergeEventsBySequence(
  existing: Event[],
  incoming: Event[],
): Event[] {
  const byId = new Map<string, Event>();
  for (const e of existing) byId.set(e.event_id, e);
  for (const e of incoming) byId.set(e.event_id, e);
  return Array.from(byId.values()).sort(
    (a, b) => (a.sequence ?? 0) - (b.sequence ?? 0),
  );
}

export function useRunSocket(runId: string | undefined, enabled = true): SocketState {
  const queryClient = useQueryClient();
  const [socketState, setSocketState] = useState<SocketState>(
    isFixtureMode() ? 'live' : 'offline',
  );
  const graphTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (!runId || !enabled) {
      setSocketState('offline');
      return;
    }

    if (isFixtureMode()) {
      setSocketState('live');
      return;
    }

    const scheduleGraphRefetch = () => {
      if (graphTimerRef.current) clearTimeout(graphTimerRef.current);
      graphTimerRef.current = setTimeout(() => {
        queryClient.invalidateQueries({ queryKey: ['run-graph', runId] });
      }, 250);
    };

    const disconnect = connectRunSocket(runId, {
      onStateChange: setSocketState,
      onReconnect: async () => {
        const current =
          queryClient.getQueryData<Event[]>(['run-events', runId]) ?? [];
        const maxSeq = current.reduce(
          (max, e) => Math.max(max, e.sequence ?? 0),
          0,
        );
        try {
          const missed = await api.getRunEvents(runId, maxSeq);
          if (missed.length > 0) {
            queryClient.setQueryData<Event[]>(['run-events', runId], (prev) =>
              mergeEventsBySequence(prev ?? [], missed),
            );
            scheduleGraphRefetch();
          }
        } catch {
          // Backfill failed; next poll or reconnect will retry
        }
      },
      onMessage: (msg) => {
        if (msg.type === 'event_created') {
          queryClient.setQueryData<Event[]>(['run-events', runId], (prev) =>
            mergeEventsBySequence(prev ?? [], [msg.event]),
          );
          scheduleGraphRefetch();
        } else if (msg.type === 'run_status') {
          queryClient.setQueryData<RunSummary>(['run', runId], (prev) =>
            prev ? { ...prev, status: msg.status } : prev,
          );
          queryClient.invalidateQueries({ queryKey: ['runs'] });
        } else if (msg.type === 'analysis_ready') {
          queryClient.invalidateQueries({ queryKey: ['run', runId] });
          queryClient.invalidateQueries({ queryKey: ['run-graph', runId] });
          queryClient.invalidateQueries({ queryKey: ['run-analytics', runId] });
        }
      },
    });

    return () => {
      if (graphTimerRef.current) clearTimeout(graphTimerRef.current);
      disconnect();
    };
  }, [runId, enabled, queryClient]);

  return socketState;
}
