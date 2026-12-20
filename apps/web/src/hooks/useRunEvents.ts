import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api/endpoints';
import type { Event, RunSummary } from '../api/contract-types';

export function useRunEvents(runId: string | undefined) {
  return useQuery({
    queryKey: ['run-events', runId],
    queryFn: () => api.getRunEvents(runId!),
    enabled: Boolean(runId),
  });
}

export function useAllRunEvents(runs: RunSummary[]): Record<string, Event[]> {
  const results = useQueries({
    queries: runs.map((r) => ({
      queryKey: ['run-events', r.run_id],
      queryFn: () => api.getRunEvents(r.run_id),
      staleTime: 10000,
    })),
  });

  const map: Record<string, Event[]> = {};
  runs.forEach((r, idx) => {
    const data = results[idx]?.data;
    if (data) map[r.run_id] = data;
  });
  return map;
}

export function useFlagEvent(runId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ eventId, reason }: { eventId: string; reason: string }) =>
      api.flagEvent(eventId, reason),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['run-events', runId] });
      queryClient.invalidateQueries({ queryKey: ['run-graph', runId] });
    },
  });
}
