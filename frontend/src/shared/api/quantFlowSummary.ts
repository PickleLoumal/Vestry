import { useQuery } from '@tanstack/react-query'
import { quantFlowSummaryQuantFlowSummaryPost } from './generated/endpoints/quant/quant'
import type { QuantFlowSummaryRequest } from './generated/model'

/** Same canonical flow facts as deepscan, scoped to this consumer's read needs. */
export function useQuantFlowSummary(
  cashFlowMonths: QuantFlowSummaryRequest['cash_flow_months'],
  asOfDate: string
) {
  return useQuery({
    queryKey: ['quant', 'flow-summary', { cashFlowMonths, asOfDate }],
    queryFn: ({ signal }) =>
      quantFlowSummaryQuantFlowSummaryPost({ cash_flow_months: cashFlowMonths }, { signal }),
    staleTime: 5 * 60_000,
  })
}
