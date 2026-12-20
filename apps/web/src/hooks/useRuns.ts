import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api/endpoints';
import type { FaultSpec } from '../api/contract-types';

export function useRuns(limit = 50) {
  return useQuery({
    queryKey: ['runs', limit],
    queryFn: () => api.listRuns(limit),
  });
}

export function useStartRun() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: { task?: string; faults?: FaultSpec[] }) =>
      api.startRun(payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['runs'] });
    },
  });
}

export function useInjectFailure(runId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (faults: FaultSpec[]) => api.injectFailure(runId, faults),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['runs'] });
    },
  });
}
