import { useEffect } from 'react'

import { cn } from '../../lib/utils'
import type { DataReference, FactRow } from '@/shared/api/streaming'

interface ReferenceListProps {
  facts?: FactRow[]
  references?: DataReference[]
  selectedFactId?: string | null
  scopeId?: string
}

/** Source type styles - grayscale only for evidence surfaces */
const sourceStyles: Record<string, string> = {
  quant: 'text-zinc-700',
  calc: 'text-zinc-500',
  scout: 'text-zinc-400',
}

/** Extract domain from URL for display */
const extractDomain = (url: string): string => {
  try {
    return new URL(url).hostname.replace('www.', '')
  } catch {
    return url.slice(0, 30)
  }
}

const formatTimestamp = (value: string): string => {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) {
    return value
  }

  return parsed.toLocaleString('en-US', {
    hour12: false,
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

const getScopedPanelId = (kind: 'fact' | 'ref', itemId: string, scopeId?: string): string => {
  return scopeId ? `${kind}-${scopeId}-${itemId}` : `${kind}-${itemId}`
}

/**
 * ReferenceList - structured fact evidence panel with legacy reference fallback.
 */
export const ReferenceList = ({
  facts = [],
  references = [],
  selectedFactId = null,
  scopeId,
}: ReferenceListProps) => {
  useEffect(() => {
    if (!selectedFactId) {
      return
    }

    document.getElementById(getScopedPanelId('fact', selectedFactId, scopeId))?.scrollIntoView({
      behavior: 'smooth',
      block: 'nearest',
    })
  }, [scopeId, selectedFactId])

  if (!facts.length && !references.length) {
    return null
  }

  if (facts.length) {
    return (
      <div className="mt-8 pt-6 border-t border-zinc-100">
        <div className="mb-4 text-[11px] font-medium text-zinc-500 select-none">evidence</div>
        <div className="space-y-3">
          {facts.map((fact) => {
            const isSelected = selectedFactId === fact.id

            return (
              <div
                key={fact.id}
                id={getScopedPanelId('fact', fact.id, scopeId)}
                className={cn('flex gap-3 text-[12px] leading-relaxed scroll-mt-24', isSelected && 'text-zinc-900')}
              >
                <span className="w-20 shrink-0 font-mono text-[11px] text-zinc-400 tracking-tight">
                  {fact.id}
                </span>

                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                    <span className="text-zinc-700">{fact.label}</span>
                    <span className="text-zinc-900 tabular-nums">{fact.display_value}</span>
                    <span
                      className={cn(
                        'font-mono text-[11px] tracking-tight',
                        sourceStyles[fact.source] ?? 'text-zinc-500'
                      )}
                    >
                      {fact.source}
                    </span>
                  </div>

                  <div className="mt-1 flex flex-wrap gap-x-2 gap-y-1 text-[11px] text-zinc-500">
                    {fact.tool_name && (
                      <span className="font-mono tracking-tight">{fact.tool_name}</span>
                    )}
                    {fact.api_endpoint && (
                      <>
                        <span className="text-zinc-300">·</span>
                        <span className="font-mono tracking-tight">{fact.api_endpoint}</span>
                      </>
                    )}
                    {fact.calculation_method && (
                      <>
                        <span className="text-zinc-300">·</span>
                        <span>{fact.calculation_method}</span>
                      </>
                    )}
                    {fact.url && (
                      <>
                        <span className="text-zinc-300">·</span>
                        <a
                          href={fact.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="hover:text-zinc-700 hover:underline"
                        >
                          {extractDomain(fact.url)}
                        </a>
                      </>
                    )}
                    {fact.query_timestamp && (
                      <>
                        <span className="text-zinc-300">·</span>
                        <span>{formatTimestamp(fact.query_timestamp)}</span>
                      </>
                    )}
                  </div>
                </div>
              </div>
            )
          })}
        </div>
      </div>
    )
  }

  return (
    <div className="mt-8 pt-6 border-t border-zinc-100">
      <div className="mb-4 text-[11px] font-medium text-zinc-500 select-none">
        references
      </div>
      <div className="space-y-2">
        {references.map((ref) => (
          <div
            key={ref.id}
            id={getScopedPanelId('ref', String(ref.id), scopeId)}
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
