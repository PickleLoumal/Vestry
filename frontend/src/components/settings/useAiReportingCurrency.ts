import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { customFetch } from '@/shared/api'
import type { AiReportingCurrency } from '@/shared/api/generated/model'
import { useQuery } from '@tanstack/react-query'

export function useAiReportingCurrency() {
  const { currency, ledger } = useReportingCurrency()
  const query = useQuery({
    queryKey: ['ai-reporting-currency', ledger?.id, currency],
    queryFn: ({ signal }) =>
      customFetch<AiReportingCurrency>('/ai/usage/reporting-currency', {}, signal),
    enabled: Boolean(currency && ledger?.id),
    staleTime: 300_000,
  })
  const value = query.data?.currency === currency ? Number(query.data?.usd_rate) : Number.NaN
  const rate = Number.isFinite(value) && value > 0 ? value : null
  return { currency, rate, asOf: query.data?.as_of }
}
