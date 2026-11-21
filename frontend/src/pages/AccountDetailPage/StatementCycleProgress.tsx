import { PaymentActionButton } from '@/components/accounts/creditCardPaymentPrimitives'
import { BudgetForecastProgressChart } from '@/components/budgeting/BudgetForecastProgressChart'
import type { CreditCardStatementResponse } from '@/shared/api/generated/model/creditCardStatementResponse'

export function StatementCycleProgress({
  statement,
  currency,
  onMakePayment,
}: {
  statement: CreditCardStatementResponse
  currency: string
  onMakePayment?: () => void
}) {
  const progress = statement.spending_progress
  const showCycle =
    statement.timeline_node_state === 'active' ||
    (statement.timeline_node_state === 'pending' && statement.is_open)
  if (!progress || !showCycle) return null
  const daily = progress.daily_spend
  const cumulative = progress.cumulative_spend
  const statementAmount = statement.statement_balance
  const actual =
    daily && cumulative?.length === daily.length
      ? daily.map((amount, i) => ({
          day: i + 1,
          amount,
          cumulative: cumulative[i],
        }))
      : []
  return (
    <div className="mb-4">
      <BudgetForecastProgressChart
        plan={{
          period_start: statement.cycle_start_date,
          period_end: statement.due_date,
          as_of_date: progress.as_of_date,
          currency,
        }}
        category={{
          category_id: `${statement.account_id}:${statement.closing_date}`,
          category_name: 'Cycle spending',
          allocated_amount: statementAmount,
          spent: statement.new_charges,
        }}
        forecast={{
          state: progress.as_of_date <= statement.due_date ? 'current' : 'past',
          days: progress.period_day_count,
          observed: actual.length,
          actual,
          projected: null,
          projectedPoints: [],
          hasBudget: true,
          exhausted: false,
          exhaustionDay: null,
          exhaustionDate: null,
          utilization: null,
        }}
        gracePeriod={{
          startDay: progress.closing_day,
          endDay: progress.period_day_count,
        }}
        observationLabel="Today"
        referenceLabel="Statement amount"
        referenceSeries={{
          balances: progress.daily_statement_balances ?? [],
          closed: !statement.is_open,
        }}
        progressLabel="Statement cycle spending progress"
        summary="Statement amount, payments and spending through the due date"
        payments={{
          cashPaid: statement.cash_paid_amount,
          daily: progress.daily_payments ?? [],
          cumulative: progress.cumulative_payments ?? [],
        }}
        legendPosition="right"
        legendAction={
          onMakePayment ? (
            <PaymentActionButton
              label="Make a payment"
              className="w-full"
              onClick={onMakePayment}
            />
          ) : undefined
        }
        maxBarWidth={6}
        dailyAverage={progress.daily_average_amount}
        showTitle={false}
        showPercentiles={false}
      />
    </div>
  )
}
