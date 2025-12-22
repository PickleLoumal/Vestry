import { Chart as ChartJS, ArcElement, Tooltip, Legend } from 'chart.js'
import type { TooltipItem } from 'chart.js'
import { Doughnut } from 'react-chartjs-2'
import { Card } from '../ui'
import { formatCurrency } from '../../lib/utils'
import type { NetWorth } from '@/shared/api/types'

ChartJS.register(ArcElement, Tooltip, Legend)

export interface NetWorthCardProps {
  data: NetWorth | undefined
}

export function NetWorthCard({ data }: NetWorthCardProps) {
  if (!data) {
    return (
      <Card className="p-6">
        <div className="text-[10px] font-mono uppercase tracking-widest text-brown-900/40 mb-3">Net Worth Snapshot</div>
        <div className="text-brown-900/40 italic text-xs font-mono">Data pending...</div>
      </Card>
    )
  }

  const chartData = {
    labels: data.assets_breakdown.map(a => a.name),
    datasets: [
      {
        data: data.assets_breakdown.map(a => a.value),
        backgroundColor: [
          '#4A3B32', // brown-800
          '#8C6B50', // brown-600
          '#C4B5A8', // brown-400
          '#E6DDD3', // brown-100
          '#261C19', // brown-900
        ],
        borderWidth: 0,
      },
    ],
  }

  const options = {
    cutout: '75%',
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: 'rgba(74, 59, 50, 0.95)',
        titleFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace' },
        bodyFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace' },
        padding: 12,
        cornerRadius: 2,
        callbacks: {
          label: (context: TooltipItem<'doughnut'>) => {
            const val = context.raw as number
            const pct = (val / data.total_assets * 100).toFixed(1)
            return `${formatCurrency(val)} (${pct}%)`
          }
        }
      }
    }
  }

  return (
    <Card className="p-6 h-full flex flex-col">
      <div className="flex justify-between items-start mb-6">
        <div>
          <div className="text-[10px] font-mono uppercase tracking-widest text-brown-900/40 mb-1">Total Net Worth</div>
          <div className="text-3xl font-sans text-brown-900">{formatCurrency(data.net_worth)}</div>
        </div>
        <div className="text-right">
          <div className="text-[10px] font-mono uppercase tracking-widest text-brown-900/40 mb-1">Liabilities</div>
          <div className="text-sm font-mono text-red-800">{formatCurrency(data.total_liabilities)}</div>
        </div>
      </div>

      <div className="flex-1 flex items-center gap-6">
        <div className="w-24 h-24 shrink-0 relative">
          <Doughnut data={chartData} options={options} />
        </div>
        <div className="flex-1 space-y-2">
          {data.assets_breakdown.map((asset, i) => (
            <div key={i} className="flex justify-between items-center text-xs">
              <div className="flex items-center gap-2">
                <span className="w-2 h-2 rounded-full" style={{ backgroundColor: chartData.datasets[0].backgroundColor[i % 5] }}></span>
                <span className="text-brown-900/70">{asset.name}</span>
              </div>
              <span className="font-mono text-brown-900">{(asset.allocation * 100).toFixed(1)}%</span>
            </div>
          ))}
        </div>
      </div>
    </Card>
  )
}

