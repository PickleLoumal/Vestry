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
  const barColor = activeTab === 'income' ? 'bg-emerald-600' : 'bg-zinc-800'

  if (!data || data.length === 0) {
    return (
      <div className="h-full flex items-center justify-center text-zinc-300 font-mono text-xs uppercase tracking-widest">
        No data available
      </div>
    )
  }

  const parsedData = data.slice(0, 10).map(([acct, amtStr]) => {
    const cleanName = acct.split(':').slice(1).join(':').replace(/-/g, ' ')
    const parsed = parseBeancountAmount(amtStr)
    return { name: cleanName, amount: Math.abs(parsed.amount), currency: parsed.currency }
  }).sort((a, b) => b.amount - a.amount)

  const maxVal = parsedData.length > 0 ? parsedData[0].amount : 1

  return (
    <div className="h-full flex flex-col">
      <div className="flex justify-between items-center mb-6">
        <div className="text-[10px] font-mono uppercase tracking-widest text-zinc-400">{title}</div>
        <div className="flex gap-4">
          <button
            onClick={() => setActiveTab('expense')}
            className={`text-[10px] uppercase tracking-widest transition-colors ${
              activeTab === 'expense' 
                ? 'text-zinc-900 font-medium border-b border-zinc-900' 
                : 'text-zinc-400 hover:text-zinc-600'
            }`}
          >
            Expense
          </button>
          <button
            onClick={() => setActiveTab('income')}
            className={`text-[10px] uppercase tracking-widest transition-colors ${
              activeTab === 'income' 
                ? 'text-zinc-900 font-medium border-b border-zinc-900' 
                : 'text-zinc-400 hover:text-zinc-600'
            }`}
          >
            Income
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto pr-2 custom-scrollbar">
        <ul className="space-y-6">
          {parsedData.map((item, i) => {
            const width = (item.amount / maxVal) * 100
            const formattedAmount = formatCurrency(item.amount, item.currency)

            return (
              <li key={i} className="group">
                <div className="flex justify-between items-end mb-2">
                  <span 
                    className="text-xs text-zinc-600 tracking-wide truncate pr-4 group-hover:text-zinc-900 transition-colors" 
                    title={item.name}
                  >
                    {item.name}
                  </span>
                  <span className="font-mono text-xs text-zinc-900">
                    {formattedAmount}
                  </span>
                </div>
                <div className="h-px w-full bg-zinc-100 overflow-hidden">
                  <div 
                    className={`h-full ${barColor} transition-all duration-500`} 
                    style={{ width: `${width}%` }}
                  />
                </div>
              </li>
            )
          })}
        </ul>
      </div>
    </div>
  )
}
