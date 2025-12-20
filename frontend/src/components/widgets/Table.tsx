import React from 'react'
import { cn } from '../../lib/utils'
import type { TableWidget } from './types'

export const Table: React.FC<TableWidget> = ({
  title,
  columns,
  rows,
  max_rows,
  show_total,
}) => {
  const displayRows = max_rows ? rows.slice(0, max_rows) : rows

  return (
    <div className="w-full py-2">
      {title && (
        <div className="text-[9px] font-mono uppercase tracking-[0.15em] text-[#999] mb-6">
          {title}
        </div>
      )}
      
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-black/10">
              {columns.map((col) => (
                <th
                  key={col.key}
                  className={cn(
                    "pb-3 text-[9px] font-mono uppercase tracking-[0.15em] text-[#999] font-medium",
                    col.align === 'right' ? "text-right" : "text-left"
                  )}
                >
                  {col.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-[#F5F5F5]">
            {displayRows.map((row, i) => (
              <tr key={i} className="group transition-colors">
                {columns.map((col) => (
                  <td
                    key={col.key}
                    className={cn(
                      "py-4 text-[13px] font-light",
                      col.align === 'right' ? "text-right font-mono text-black tabular-nums" : "text-left text-[#333]"
                    )}
                  >
                    {String(row[col.key] ?? '')}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
