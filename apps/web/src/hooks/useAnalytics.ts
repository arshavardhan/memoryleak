import { useQuery } from '@tanstack/react-query';
import { api } from '../api/endpoints';

export function useAnalytics(runId: string | undefined) {
  return useQuery({
    queryKey: ['run-analytics', runId],
    queryFn: () => api.getRunAnalytics(runId!),
    enabled: Boolean(runId),
  });
}
