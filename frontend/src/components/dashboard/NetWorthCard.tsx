import type { NetWorth } from '@/shared/api/types'
import { ArcElement, Chart as ChartJS, Legend, Tooltip } from 'chart.js'
import type { TooltipItem } from 'chart.js'
import { Doughnut } from 'react-chartjs-2'
import { formatCurrency } from '../../lib/utils'

ChartJS.register(ArcElement, Tooltip, Legend)

export interface NetWorthCardProps {
  data: NetWorth | undefined
}

export function NetWorthCard({ data }: NetWorthCardProps) {
  if (!data) {
    return (
      <div className="h-full flex items-center justify-center text-zinc-300 font-mono text-xs uppercase tracking-widest">
        Data pending...
      </div>
    )
  }

  const chartData = {
    labels: data.assets_breakdown.map((a) => a.name),
    datasets: [
      {
        data: data.assets_breakdown.map((a) => a.value),
        backgroundColor: [
          '#18181b', // zinc-900
          '#52525b', // zinc-600
          '#a1a1aa', // zinc-400
          '#e4e4e7', // zinc-200
          '#f4f4f5', // zinc-100
        ],
        borderWidth: 0,
      },
    ],
  }

  const options = {
    cutout: '85%',
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: 'rgba(24, 24, 27, 0.95)',
        titleFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace' },
        bodyFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace' },
        padding: 12,
        cornerRadius: 2,
        callbacks: {
          label: (context: TooltipItem<'doughnut'>) => {
            const val = context.raw as number
            const pct = ((val / data.total_assets) * 100).toFixed(1)
            return `${formatCurrency(val)} (${pct}%)`
          },
        },
      },
    },
  }

  return (
    <div className="h-full flex flex-col">
      <div className="flex-1 flex items-center gap-12">
        <div className="w-48 h-48 shrink-0 relative">
          <Doughnut data={chartData} options={options} />
          <div className="absolute inset-0 flex items-center justify-center flex-col pointer-events-none">
            <div className="text-[10px] font-mono uppercase tracking-widest text-zinc-400 mb-1">
              Total
            </div>
            <div className="text-xl font-light text-zinc-900">{formatCurrency(data.net_worth)}</div>
          </div>
        </div>
        <div className="flex-1 space-y-3">
          {data.assets_breakdown.map((asset, i) => (
            <div
              key={i}
              className="flex justify-between items-center text-sm border-b border-zinc-50 pb-2 last:border-0"
            >
              <div className="flex items-center gap-3">
                <span
                  className="w-1.5 h-1.5 rounded-full"
                  style={{ backgroundColor: chartData.datasets[0].backgroundColor[i % 5] }}
                ></span>
                <span className="text-zinc-600 font-light">{asset.name}</span>
              </div>
              <div className="flex items-center gap-4">
                <span className="text-zinc-900 font-mono text-xs">
                  {formatCurrency(asset.value)}
                </span>
                <span className="font-mono text-zinc-400 text-xs w-12 text-right">
                  {(asset.allocation * 100).toFixed(1)}%
                </span>
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="mt-8 pt-6 border-t border-zinc-100 flex justify-between items-center">
        <div className="text-[10px] uppercase tracking-widest text-zinc-400">Total Liabilities</div>
        <div className="font-mono text-rose-600">{formatCurrency(data.total_liabilities)}</div>
      </div>
    </div>
  )
}
