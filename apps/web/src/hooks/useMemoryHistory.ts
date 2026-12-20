import { useQuery } from '@tanstack/react-query';
import { api } from '../api/endpoints';

export function useMemoryHistory(
  factId: string | undefined,
  projectId = 'demo',
  userId?: string | null,
) {
  return useQuery({
    queryKey: ['memory-history', factId, projectId, userId ?? null],
    queryFn: () => api.getMemoryHistory(factId!, projectId, userId),
    enabled: Boolean(factId),
  });
}
