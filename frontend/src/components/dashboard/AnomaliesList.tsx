import type { AnomalyReport } from '@/shared/api/types'
import { formatCurrency } from '../../lib/utils'
import { Card } from '../ui'

export interface AnomaliesListProps {
  anomalies: AnomalyReport | null
}

export function AnomaliesList({ anomalies }: AnomaliesListProps) {
  const spikes = anomalies?.monthly_expense_spikes || []
  const dupes = anomalies?.duplicate_review_groups || []
  const isEmpty = spikes.length === 0 && dupes.length === 0

  return (
    <Card className="p-8">
      <h3 className="text-lg font-sans italic text-red-800 mb-6 flex items-center gap-3">
        <span className="w-1.5 h-1.5 bg-red-800 rounded-full" />
        Anomalies
      </h3>
      <ul className="space-y-4 text-xs font-mono h-[300px] overflow-y-auto pr-2">
        {isEmpty ? (
          <li className="text-brown-900/40 italic flex items-center gap-2">
            <span className="w-1.5 h-1.5 rounded-full bg-green-500" />
            System Clean. No anomalies.
          </li>
        ) : (
          <>
            {spikes.map((s, i) => (
              <li
                key={`spike-${i}`}
                className="text-red-800 bg-red-50 p-2 rounded border border-red-100"
              >
                <div className="text-[10px] font-medium tracking-tight opacity-70">
                  Expense Spike
                </div>
                {s.period}: {formatCurrency(s.expense ?? 0)} (Z-Score: {(s.zscore ?? 0).toFixed(1)})
              </li>
            ))}
            {dupes.map((d, i) => (
              <li
                key={`dupe-${i}`}
                className="text-brown-600 bg-brown-50 p-2 rounded border border-brown-100"
              >
                <div className="text-[10px] font-medium tracking-tight opacity-70">
                  Possible Duplicate
                </div>
                {d.representative_date}: {d.representative_description} (
                {formatCurrency(d.representative_amount)}) · {d.member_transaction_ids.length}{' '}
                transactions
              </li>
            ))}
          </>
        )}
      </ul>
    </Card>
  )
}
