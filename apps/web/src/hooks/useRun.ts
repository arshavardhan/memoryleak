import { useQuery } from '@tanstack/react-query';
import { api } from '../api/endpoints';

export function useRun(runId: string | undefined) {
  return useQuery({
    queryKey: ['run', runId],
    queryFn: () => api.getRun(runId!),
    enabled: Boolean(runId),
  });
}
