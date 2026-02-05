import React from 'react'
import { cn } from '../../lib/utils'
import type { DataReference } from '@/shared/api/streaming'

interface ReferenceListProps {
  references: DataReference[]
}

/** Source type styles - following minimalist typography rules */
const sourceStyles: Record<string, string> = {
  quant: 'text-emerald-700',
  calc: 'text-amber-700',
  scout: 'text-blue-700',
}

/** Extract domain from URL for display */
const extractDomain = (url: string): string => {
  try {
    return new URL(url).hostname.replace('www.', '')
  } catch {
    return url.slice(0, 30)
  }
}

/**
 * ReferenceList - Displays data source references at the bottom of the response.
 * 
 * Follows minimalist typography rules:
 * - Reference numbers: text-zinc-400 tabular-nums
 * - Labels: text-zinc-700 (display names, not monospace)
 * - Source type: font-mono text-[11px] + source color
 * - API endpoint: text-zinc-400 font-mono
 * - Separator: middle dot (·) with text-zinc-300
 * - No borders, cards, or background colors
 * - Whitespace for grouping
 */
export const ReferenceList: React.FC<ReferenceListProps> = ({ references }) => {
  if (!references.length) return null

  return (
    <div className="mt-8 pt-6 border-t border-zinc-100">
      <div className="text-[11px] font-medium text-zinc-400 mb-4 select-none tracking-wide uppercase">
        References
      </div>
      <div className="space-y-2">
        {references.map((ref) => (
          <div
            key={ref.id}
            id={`ref-${ref.id}`}
            className="flex gap-2 text-[12px] leading-relaxed"
          >
            {/* Reference number */}
            <span className="text-zinc-400 tabular-nums w-6 shrink-0">
              [{ref.id}]
            </span>
            
            {/* Reference details */}
            <div className="flex-1 text-zinc-600 flex flex-wrap items-baseline gap-x-1">
              {/* Label */}
              <span className="text-zinc-700">{ref.label}</span>
              
              {/* Separator */}
              <span className="text-zinc-300">·</span>
              
              {/* Source type */}
              <span
                className={cn(
                  'font-mono text-[11px] tracking-tight',
                  sourceStyles[ref.source] || 'text-zinc-500'
                )}
              >
                {ref.source}
              </span>

              {/* API endpoint (for quant sources) */}
              {ref.api_endpoint && (
                <>
                  <span className="text-zinc-300">·</span>
                  <span className="text-zinc-400 font-mono text-[11px]">
                    {ref.api_endpoint}
                  </span>
                </>
              )}

              {/* Calculation method (for calc sources) */}
              {ref.calculation_method && (
                <>
                  <span className="text-zinc-300">·</span>
                  <span className="text-zinc-400 text-[11px]">
                    {ref.calculation_method}
                  </span>
                </>
              )}

              {/* URL (for scout sources) */}
              {ref.url && (
                <>
                  <span className="text-zinc-300">·</span>
                  <a
                    href={ref.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-zinc-400 hover:text-zinc-600 hover:underline text-[11px]"
                  >
                    {extractDomain(ref.url)}
                  </a>
                </>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
