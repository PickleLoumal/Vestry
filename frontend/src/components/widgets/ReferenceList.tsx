import { useEffect, useMemo, useState } from 'react'

import type { DataReference, FactRow, VerifiedClaim } from '@/shared/api/streaming'
import { cn } from '../../lib/utils'

import { FactVerificationIndicator } from './FactSpan'
import { type FactMetaRow, getPresentedFactDisplay } from './factDisplayPresenter'

/** Scope sections, in display order. Facts carry `fact_scope`; we group by it. */
const SCOPE_ORDER = ['user_financial', 'external_market', 'derived'] as const
const SCOPE_LABELS: Record<string, string> = {
  user_financial: 'Your finances',
  external_market: 'Market data',
  derived: 'Derived',
}

const FACT_FOCUS_RELEASE_KEYS = new Set([
  'ArrowDown',
  'ArrowUp',
  'End',
  'Home',
  'PageDown',
  'PageUp',
  ' ',
])

type ScopeGroup = { scope: string; label: string; rows: FactRow[] }

/** Group facts by `fact_scope` in a fixed order; sort each group by `display_order`. */
const groupFactsByScope = (facts: FactRow[]): ScopeGroup[] => {
  const byScope = new Map<string, FactRow[]>()
  for (const fact of facts) {
    const scope = fact.fact_scope ?? 'derived'
    const bucket = byScope.get(scope)
    if (bucket) {
      bucket.push(fact)
    } else {
      byScope.set(scope, [fact])
    }
  }

  const orderedScopes = [
    ...SCOPE_ORDER.filter((s) => byScope.has(s)),
    ...[...byScope.keys()].filter((s) => !SCOPE_ORDER.includes(s as never)),
  ]

  return orderedScopes.map((scope) => {
    const rows = [...(byScope.get(scope) ?? [])].sort((a, b) => {
      const ao = a.display_order ?? Number.POSITIVE_INFINITY
      const bo = b.display_order ?? Number.POSITIVE_INFINITY
      return ao - bo
    })
    return { scope, label: SCOPE_LABELS[scope] ?? scope, rows }
  })
}

interface ReferenceListProps {
  facts?: FactRow[]
  verifiedClaims?: VerifiedClaim[]
  references?: DataReference[]
  selectedFactId?: string | null
  onFocusRelease?: () => void
  scopeId?: string
  /** When false, list body is expanded on mount (e.g. tests). Default: collapsed. */
  defaultOpen?: boolean
  /** `page`: transcript tab shell — no top rule, list always visible, no collapsible toggle. */
  layout?: 'default' | 'page'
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

const humanizeIdentifier = (value: string): string => {
  return value
    .replace(/^GET\s+/i, '')
    .replace(/[/_-]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/\b\w/g, (match) => match.toUpperCase())
}

const fallbackSourceLabel = (fact: FactRow): string | null => {
  if (fact.tool_name) return humanizeIdentifier(fact.tool_name)
  if (fact.api_endpoint) return humanizeIdentifier(fact.api_endpoint)
  if (fact.source) return humanizeIdentifier(fact.source)
  return null
}

const fallbackFactMetaRows = (fact: FactRow): FactMetaRow[] => {
  const source = fallbackSourceLabel(fact)
  const rows: Array<FactMetaRow | null> = [
    source ? { label: 'Source', value: source } : null,
    fact.calculation_method ? { label: 'Method', value: fact.calculation_method } : null,
    fact.url ? { label: 'Website', value: extractDomain(fact.url) } : null,
  ]

  return rows.filter((row): row is FactMetaRow => row !== null)
}

const getScopedPanelId = (kind: 'fact' | 'ref', itemId: string, scopeId?: string): string => {
  return scopeId ? `${kind}-${scopeId}-${itemId}` : `${kind}-${itemId}`
}

export const ReferenceList = ({
  facts = [],
  verifiedClaims = [],
  references = [],
  selectedFactId = null,
  onFocusRelease,
  scopeId,
  defaultOpen = false,
  layout = 'default',
}: ReferenceListProps) => {
  const claimLookup = new Map(verifiedClaims.map((c) => [c.fact_id, c]))
  const factGroups = useMemo(() => groupFactsByScope(facts), [facts])
  const [isOpen, setIsOpen] = useState(defaultOpen || layout === 'page')
  const [focusedFactId, setFocusedFactId] = useState<string | null>(selectedFactId)
  const isPageLayout = layout === 'page'
  const showToggle = !isPageLayout
  const listOpen = isPageLayout || isOpen

  const shellClass = cn(isPageLayout ? 'mt-0 border-0 pt-0' : 'mt-8 border-t border-zinc-100 pt-6')

  useEffect(() => {
    if (selectedFactId) {
      setIsOpen(true)
    }
  }, [selectedFactId])

  useEffect(() => {
    setFocusedFactId(selectedFactId)
  }, [selectedFactId])

  useEffect(() => {
    if (!focusedFactId) {
      return
    }

    const releaseFocus = () => {
      setFocusedFactId(null)
      onFocusRelease?.()
    }
    const releaseFocusForScrollKey = (event: globalThis.KeyboardEvent) => {
      if (FACT_FOCUS_RELEASE_KEYS.has(event.key)) {
        releaseFocus()
      }
    }

    document.addEventListener('wheel', releaseFocus, { capture: true, passive: true })
    document.addEventListener('touchmove', releaseFocus, { capture: true, passive: true })
    document.addEventListener('keydown', releaseFocusForScrollKey, true)
    return () => {
      document.removeEventListener('wheel', releaseFocus, true)
      document.removeEventListener('touchmove', releaseFocus, true)
      document.removeEventListener('keydown', releaseFocusForScrollKey, true)
    }
  }, [focusedFactId, onFocusRelease])

  useEffect(() => {
    if (!selectedFactId) {
      return
    }

    document.getElementById(getScopedPanelId('fact', selectedFactId, scopeId))?.scrollIntoView({
      behavior: 'smooth',
      block: 'center',
    })
  }, [scopeId, selectedFactId, listOpen])

  if (!facts.length && !references.length) {
    return null
  }

  const toggleButton = (label: string, count: number) => (
    <button
      type="button"
      data-testid="evidence-toggle"
      aria-expanded={isOpen}
      onClick={() => setIsOpen((open) => !open)}
      className="flex items-center gap-2 text-[11px] text-zinc-400 hover:text-zinc-600 transition-colors select-none"
    >
      <svg
        className={cn('w-3 h-3 transition-transform', isOpen && 'rotate-90')}
        fill="none"
        stroke="currentColor"
        viewBox="0 0 24 24"
        role="img"
        aria-label={isOpen ? 'Collapse evidence' : 'Expand evidence'}
      >
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 5l7 7-7 7" />
      </svg>
      <span className="font-medium">{label}</span>
      <span className="text-zinc-300">({count})</span>
    </button>
  )

  const renderFactRow = (fact: FactRow) => {
    const isSelected = focusedFactId === fact.id
    const presentedDisplay = getPresentedFactDisplay(fact)
    const verification = claimLookup.get(fact.id)

    if (presentedDisplay) {
      const metaRows = [
        ...presentedDisplay.meta,
        fact.query_timestamp
          ? { label: 'Captured', value: formatTimestamp(fact.query_timestamp) }
          : null,
      ].filter((row): row is { label: string; value: string } => row !== null)

      return (
        <div
          key={fact.id}
          id={getScopedPanelId('fact', fact.id, scopeId)}
          data-fact-row-id={fact.id}
          data-selected={isSelected || undefined}
          className={cn(
            'text-[12px] leading-relaxed scroll-mt-24 transition-opacity duration-200',
            focusedFactId && !isSelected && 'opacity-30'
          )}
        >
          <div className="min-w-0">
            <div className="flex items-baseline gap-x-2">
              <span className="min-w-0 break-words text-zinc-700">{presentedDisplay.title}</span>
              {verification ? <FactVerificationIndicator verification={verification} /> : null}
              <span className="ml-auto shrink-0 pl-3 text-zinc-900 tabular-nums">
                {fact.display_value}
              </span>
            </div>

            {metaRows.length > 0 && (
              <div className="mt-1 flex flex-wrap gap-x-2 gap-y-1 text-[11px] text-zinc-500">
                {metaRows.map((row) => (
                  <span key={row.label}>
                    <span className="text-zinc-400">{row.label}:</span> {row.value}
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>
      )
    }

    const metaRows = [
      ...fallbackFactMetaRows(fact),
      fact.query_timestamp
        ? { label: 'Captured', value: formatTimestamp(fact.query_timestamp) }
        : null,
    ].filter((row): row is FactMetaRow => row !== null)

    return (
      <div
        key={fact.id}
        id={getScopedPanelId('fact', fact.id, scopeId)}
        data-fact-row-id={fact.id}
        data-selected={isSelected || undefined}
        className={cn(
          'text-[12px] leading-relaxed scroll-mt-24 transition-opacity duration-200',
          focusedFactId && !isSelected && 'opacity-30'
        )}
      >
        <div className="min-w-0">
          <div className="flex items-baseline gap-x-2">
            <span className="min-w-0 break-words text-zinc-700">{fact.label}</span>
            {verification ? <FactVerificationIndicator verification={verification} /> : null}
            <span className="ml-auto shrink-0 pl-3 text-zinc-900 tabular-nums">
              {fact.display_value}
            </span>
          </div>

          {metaRows.length > 0 && (
            <div className="mt-1 flex flex-wrap gap-x-2 gap-y-1 text-[11px] text-zinc-500">
              {metaRows.map((row) => (
                <span key={row.label}>
                  <span className="text-zinc-400">{row.label}:</span> {row.value}
                </span>
              ))}
            </div>
          )}
        </div>
      </div>
    )
  }

  if (facts.length) {
    const showSections = factGroups.length > 1

    return (
      <div className={shellClass} data-testid="evidence-panel">
        {showToggle ? toggleButton('evidence', facts.length) : null}
        {listOpen &&
          (showSections ? (
            <div className="mt-4 space-y-6">
              {factGroups.map((group) => (
                <section key={group.scope} data-testid={`evidence-group-${group.scope}`}>
                  <div className="flex items-baseline gap-2 text-[11px] font-medium text-zinc-400 select-none">
                    <span>{group.label}</span>
                    <span className="text-zinc-300">({group.rows.length})</span>
                  </div>
                  <div className="mt-3 space-y-3">{group.rows.map(renderFactRow)}</div>
                </section>
              ))}
            </div>
          ) : (
            <div className="mt-4 space-y-3">{factGroups[0]?.rows.map(renderFactRow)}</div>
          ))}
      </div>
    )
  }

  return (
    <div className={shellClass} data-testid="evidence-panel">
      {showToggle ? toggleButton('references', references.length) : null}
      {listOpen && (
        <div className="mt-4 space-y-2">
          {references.map((ref) => (
            <div
              key={ref.id}
              id={getScopedPanelId('ref', String(ref.id), scopeId)}
              className="flex gap-2 text-[12px] leading-relaxed"
            >
              <span className="text-zinc-400 tabular-nums w-6 shrink-0">[{ref.id}]</span>

              <div className="flex-1 text-zinc-600 flex flex-wrap items-baseline gap-x-1">
                <span className="text-zinc-700">{ref.label}</span>

                <span className="text-zinc-300">·</span>

                <span
                  className={cn(
                    'font-mono text-[11px] tracking-tight',
                    sourceStyles[ref.source] || 'text-zinc-500'
                  )}
                >
                  {ref.source}
                </span>

                {ref.api_endpoint && (
                  <>
                    <span className="text-zinc-300">·</span>
                    <span className="text-zinc-400 font-mono text-[11px]">{ref.api_endpoint}</span>
                  </>
                )}

                {ref.calculation_method && (
                  <>
                    <span className="text-zinc-300">·</span>
                    <span className="text-zinc-400 text-[11px]">{ref.calculation_method}</span>
                  </>
                )}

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
      )}
    </div>
  )
}
