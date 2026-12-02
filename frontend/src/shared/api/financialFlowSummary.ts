import { useQuery } from '@tanstack/react-query'
import { financialFlowSummaryFinancialFlowSummaryPost } from './generated/endpoints/financial/financial'
import type { FinancialFlowSummaryRequest } from './generated/model'

/** Same canonical flow facts as financial report, scoped to this consumer's read needs. */
export function useFinancialFlowSummary(
  cashFlowMonths: FinancialFlowSummaryRequest['cash_flow_months'],
  asOfDate: string
) {
  return useQuery({
    queryKey: ['financial', 'flow-summary', { cashFlowMonths, asOfDate }],
    queryFn: ({ signal }) =>
      financialFlowSummaryFinancialFlowSummaryPost({ cash_flow_months: cashFlowMonths }, { signal }),
    staleTime: 5 * 60_000,
  })
}
