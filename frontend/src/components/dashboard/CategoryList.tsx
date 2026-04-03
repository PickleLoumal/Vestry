import { formatCurrency, parseLedgerAmount } from '../../lib/utils'
import { Card } from '../ui'

export interface CategoryListProps {
  title: string
  data: [string, string][] | null
  type: 'income' | 'expense'
}

export function CategoryList({ title, data, type }: CategoryListProps) {
  if (!data || data.length === 0) {
    return (
      <Card className="p-8">
        <h3 className="text-lg font-sans italic text-brown-900 mb-6">{title}</h3>
        <ul className="h-[300px]">
          <li className="text-brown-900/40 italic text-xs font-mono">No data available</li>
        </ul>
      </Card>
    )
  }

  const parsedData = data
    .slice(0, 20)
    .map(([acct, amtStr]) => {
      const cleanName = acct.split(':').slice(1).join(':').replace(/-/g, ' ')
      const parsed = parseLedgerAmount(amtStr)
      return { name: cleanName, amount: Math.abs(parsed.amount), currency: parsed.currency }
    })
    .sort((a, b) => b.amount - a.amount)

  const maxVal = parsedData.length > 0 ? parsedData[0].amount : 1
  const barColor = type === 'income' ? 'bg-brown-600' : 'bg-brown-400'

  return (
    <Card className="p-8">
      <h3 className="text-lg font-sans italic text-brown-900 mb-6">{title}</h3>
      <ul className="space-y-0 h-[300px] overflow-y-auto pr-2">
        {parsedData.map((item, i) => {
          const width = (item.amount / maxVal) * 100
          const formattedAmount = formatCurrency(item.amount, item.currency)

          return (
            <li key={i} className="relative group py-3 border-b border-brown-900/5 last:border-0">
              <div className="flex justify-between items-end relative z-10 mb-2">
                <span
                  className="font-medium text-brown-900 text-sm tracking-wide truncate pr-4"
                  title={item.name}
                >
                  {item.name}
                </span>
                <span className="font-sans text-brown-600 text-lg whitespace-nowrap">
                  {formattedAmount}
                </span>
              </div>
              <div className="h-1 w-full bg-brown-900/5 rounded-full overflow-hidden">
                <div
                  className={`h-full ${barColor} rounded-full opacity-80`}
                  style={{ width: `${width}%` }}
                />
              </div>
            </li>
          )
        })}
      </ul>
    </Card>
  )
}
