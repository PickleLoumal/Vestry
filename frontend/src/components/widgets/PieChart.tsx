import React from 'react'
import { Chart as ChartJS, ArcElement, Tooltip, Legend, type TooltipItem } from 'chart.js'
import { Doughnut, Pie } from 'react-chartjs-2'
import { formatCurrency } from '../../lib/utils'
import type { PieChartWidget } from './types'

ChartJS.register(ArcElement, Tooltip, Legend)

export const PieChart: React.FC<PieChartWidget> = ({
  title,
  data,
  donut = true,
  show_legend = true,
  currency,
}) => {
  const SWISS_PALETTE = ['#111111', '#555555', '#999999', '#CCCCCC', '#E6E6E6']
  
  const chartData = {
    labels: data.map(d => d.name),
    datasets: [
      {
        data: data.map(d => d.value),
        backgroundColor: data.map((_, i) => SWISS_PALETTE[i % SWISS_PALETTE.length]),
        borderWidth: 0,
        hoverOffset: 4,
      },
    ],
  }

  const total = data.reduce((sum, item) => sum + item.value, 0)

  const options = {
    cutout: donut ? '82%' : '0%',
    maintainAspectRatio: false,
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: '#111',
        titleFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace', size: 10 },
        bodyFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace', size: 10 },
        padding: 10,
        cornerRadius: 0,
        displayColors: false,
        callbacks: {
          label: (context: TooltipItem<'doughnut' | 'pie'>) => {
            const val = context.raw as number
            const pct = total > 0 ? (val / total * 100).toFixed(1) : '0.0'
            const formatted = currency === 'HKD' ? formatCurrency(val) : val.toLocaleString()
            return `${context.label}: ${formatted} (${pct}%)`
          }
        }
      }
    }
  }

  const ChartComponent = donut ? Doughnut : Pie

  return (
    <div className="w-full py-4">
      {title && (
        <div className="text-[9px] font-mono uppercase tracking-[0.15em] text-[#999] mb-8">
          {title}
        </div>
      )}

      <div className="flex flex-col md:flex-row items-center gap-12">
        {/* Chart - Smaller and more integrated */}
        <div className="w-40 h-40 md:w-48 md:h-48 relative shrink-0">
          <ChartComponent data={chartData} options={options} />
          {donut && (
            <div className="absolute inset-0 flex items-center justify-center pointer-events-none">
              <div className="text-center">
                <div className="text-[18px] font-sans text-black leading-none tabular-nums">
                  {total > 1000000 
                    ? `${(total / 1000000).toFixed(1)}M` 
                    : (total / 1000).toFixed(0) + 'k'
                  }
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Legend - Minimalist vertical list with more spacing */}
        {show_legend && (
          <div className="flex-1 space-y-4 w-full">
            {data.map((item, i) => (
              <div key={i} className="flex justify-between items-center text-xs group border-b border-[#F5F5F5] pb-2 last:border-none">
                <div className="flex items-center gap-3 overflow-hidden">
                  <span 
                    className="w-1.5 h-1.5 shrink-0" 
                    style={{ backgroundColor: SWISS_PALETTE[i % SWISS_PALETTE.length] }}
                  />
                  <span className="text-[#666] font-sans truncate group-hover:text-black transition-colors">
                    {item.name}
                  </span>
                </div>
                <div className="flex items-center gap-4">
                  <span className="text-[11px] text-black/40 tabular-nums">
                    {currency === 'HKD' ? formatCurrency(item.value) : item.value.toLocaleString()}
                  </span>
                  <span className="font-mono text-black tabular-nums w-8 text-right">
                    {total > 0 ? ((item.value / total) * 100).toFixed(0) : 0}%
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
