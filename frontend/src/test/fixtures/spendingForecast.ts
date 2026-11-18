import type {
  SpendingForecastPoint,
  SpendingForecastReadResult,
} from '@/shared/api/generated/model'
export const point = (
  month: string,
  overrides: Partial<SpendingForecastPoint> = {}
): SpendingForecastPoint => ({
  month,
  period_state: 'future',
  actual_spend: null,
  forecast_total_spend: 258.25,
  forecast_remaining_spend: 258.25,
  comparable_spend: null,
  comparable_as_of_date: null,
  projection_method: 'historical',
  availability: 'available',
  unavailable_reason: null,
  ...overrides,
})
export const spendingForecast: SpendingForecastReadResult = {
  ledger_id: 'fixture',
  account_id: null,
  as_of_date: '2026-08-15',
  current_month: '2026-08',
  timezone: 'Asia/Hong_Kong',
  currency: 'HKD',
  query_scope: {},
  scope_fingerprint: 'fixture',
  series: [
    {
      scope: 'total',
      identity: null,
      name: 'Total',
      average_spend: 12345.67,
      current_spend: 30000,
      projected_month_end_amount: 40000,
      points: Array.from({ length: 12 }, (_, index) => {
        const month = new Date(Date.UTC(2026, 1 + index, 1)).toISOString().slice(0, 7)
        return point(
          month,
          index < 6
            ? {
                period_state: 'complete',
                actual_spend: 16000,
                comparable_spend: 7000,
                comparable_as_of_date: `${month}-15`,
                forecast_total_spend: null,
                forecast_remaining_spend: null,
              }
            : index === 6
              ? {
                  period_state: 'current',
                  actual_spend: 30000,
                  forecast_total_spend: 40000,
                  forecast_remaining_spend: 10000,
                }
              : {}
        )
      }),
    },
  ],
}
