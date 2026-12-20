import { useQuery } from '@tanstack/react-query';
import { api } from '../api/endpoints';

export function useReplay(runId: string | undefined) {
  return useQuery({
    queryKey: ['run-replay', runId],
    queryFn: () => api.getRunReplay(runId!),
    enabled: Boolean(runId),
  });
}
