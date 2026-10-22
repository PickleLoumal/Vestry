import { customFetch } from '@/shared/api'
import type { MarketDataResponse } from '@/shared/api/generated/model'
import { useQuery } from '@tanstack/react-query'

const REFRESH_INTERVAL_MS = 60_000

export function useMarketData(enabled = true) {
  const query = useQuery({
    queryKey: ['market', 'dashboard'],
    meta: { startupCritical: false },
    enabled,
    queryFn: async ({ signal }) => {
      const data = await customFetch<MarketDataResponse>('/market/dashboard', {}, signal)
      if (!data || !Array.isArray(data.fx_rates) || !Array.isArray(data.indices) || !Array.isArray(data.crypto)) {
        throw new Error('Invalid market data structure')
      }
      return data
    },
    staleTime: REFRESH_INTERVAL_MS,
    refetchInterval: REFRESH_INTERVAL_MS,
    retry: false,
    refetchOnWindowFocus: false,
  })
  return { marketData: query.data ?? null, marketLoading: query.isPending }
}
