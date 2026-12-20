import { useQuery } from '@tanstack/react-query';
import { api } from '../api/endpoints';

export function useGraph(runId: string | undefined) {
  return useQuery({
    queryKey: ['run-graph', runId],
    queryFn: () => api.getRunGraph(runId!),
    enabled: Boolean(runId),
  });
}
