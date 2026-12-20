import { useQuery } from '@tanstack/react-query';
import { api } from '../api/endpoints';

export function useOverview(days: 7 | 30 | 90 = 7) {
  return useQuery({
    queryKey: ['overview', days],
    queryFn: () => api.getOverview(days),
  });
}

export function useConnectInfo() {
  return useQuery({
    queryKey: ['connect-info'],
    queryFn: () => api.getConnectInfo(),
  });
}
