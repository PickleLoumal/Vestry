import { useState } from 'react'
import { Card } from '../ui'
import { formatCurrency, parseBeancountAmount } from '../../lib/utils'

export interface BreakdownPanelProps {
  income: [string, string][] | null | undefined
  expense: [string, string][] | null | undefined
}

export function BreakdownPanel({ income, expense }: BreakdownPanelProps) {
  const [activeTab, setActiveTab] = useState<'income' | 'expense'>('expense')

  const data = activeTab === 'income' ? income : expense
  const title = activeTab === 'income' ? 'Income Sources' : 'Top Expenditures'
  const barColor = activeTab === 'income' ? 'bg-brown-600' : 'bg-brown-400'

  if (!data || data.length === 0) {
    return (
      <Card className="p-6 h-full">
        <div className="flex justify-between items-center mb-6">
          <h3 className="text-lg font-serif italic text-brown-900">{title}</h3>
        </div>
        <div className="text-brown-900/40 italic text-xs font-mono">No data available</div>
      </Card>
    )
  }

  const parsedData = data.slice(0, 10).map(([acct, amtStr]) => {
    const cleanName = acct.split(':').slice(1).join(':').replace(/-/g, ' ')
    const parsed = parseBeancountAmount(amtStr)
    return { name: cleanName, amount: Math.abs(parsed.amount), currency: parsed.currency }
  }).sort((a, b) => b.amount - a.amount)

  const maxVal = parsedData.length > 0 ? parsedData[0].amount : 1

  return (
    <Card className="p-6 h-full flex flex-col">
      <div className="flex justify-between items-center mb-6">
        <h3 className="text-lg font-serif italic text-brown-900">{title}</h3>
        <div className="flex bg-brown-900/5 p-1 rounded-full">
          <button
            onClick={() => setActiveTab('expense')}
            className={`px-3 py-1 rounded-full text-[9px] uppercase tracking-widest transition-all ${
              activeTab === 'expense' 
                ? 'bg-white text-brown-900 shadow-sm' 
                : 'text-brown-900/40 hover:text-brown-900/60'
            }`}
          >
            Exp
          </button>
          <button
            onClick={() => setActiveTab('income')}
            className={`px-3 py-1 rounded-full text-[9px] uppercase tracking-widest transition-all ${
              activeTab === 'income' 
                ? 'bg-white text-brown-900 shadow-sm' 
                : 'text-brown-900/40 hover:text-brown-900/60'
            }`}
          >
            Inc
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto pr-2">
        <ul className="space-y-0">
          {parsedData.map((item, i) => {
            const width = (item.amount / maxVal) * 100
            const formattedAmount = formatCurrency(item.amount, item.currency)

            return (
              <li key={i} className="relative group py-2.5 border-b border-brown-900/5 last:border-0">
                <div className="flex justify-between items-end relative z-10 mb-1.5">
                  <span 
                    className="font-medium text-brown-900 text-xs tracking-wide truncate pr-4" 
                    title={item.name}
                  >
                    {item.name}
                  </span>
                  <span className="font-serif text-brown-600 text-sm whitespace-nowrap">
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
      </div>
    </Card>
  )
}

