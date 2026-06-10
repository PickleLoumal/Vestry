import katex from 'katex'
import 'katex/dist/katex.min.css'
import {
  type CSSProperties,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { createPortal } from 'react-dom'

import type { FactRow, VerifiedClaim } from '@/shared/api/streaming'
import { cn } from '../../lib/utils'

import { formatFactHoverTime, sourceLabelEn } from './factHoverCopy'

interface FactSpanProps {
  fact: FactRow
  verification?: VerifiedClaim | null
  onSelect?: (factId: string) => void
  selected?: boolean
  className?: string
}

const HOVER_SHOW_MS = 200

const verificationUnderline = (v: VerifiedClaim | null | undefined): string => {
  if (!v) return 'decoration-zinc-300'
  if (v.confidence >= 0.9) return 'decoration-emerald-400'
  if (v.confidence >= 0.7) return 'decoration-amber-400'
  return 'decoration-red-400'
}

const confidenceLabel = (v: VerifiedClaim): string =>
  `${Math.round(v.confidence * 100)}% ${v.match_type}`

const humanizeFactPath = (value: string): string =>
  value
    .split('.')
    .map((part) => {
      const knownLabels = new Map([
        ['category_allocations', 'Category allocation'],
        ['monthly_income_mean', 'Monthly income mean'],
        ['current_budget', 'Current budget'],
        ['proposed_budget', 'Proposed budget'],
        ['category_buffer', 'Category buffer'],
        ['summary', 'Summary'],
        ['mean', 'Mean'],
        ['p75', 'P75'],
        ['p90', 'P90'],
        ['p95', 'P95'],
        ['sd', 'SD'],
        ['cv', 'CV'],
      ])
      return knownLabels.get(part) ?? part.replace(/_/g, ' ')
    })
    .join(' / ')

const humanizeToolName = (value: string): string =>
  value
    .replace(/^propose_/, '')
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (char) => char.toUpperCase())

const humanizeMethod = (value: string): string =>
  value.trim().replace(/^\w/, (char) => char.toUpperCase())

type FactHoverRow = { label: string; value: string; tone?: 'default' | 'formula' }
type FactHoverGroup = { title: string; rows: FactHoverRow[] }

const compactFactHoverRows = (rows: Array<FactHoverRow | null>): FactHoverRow[] =>
  rows.filter((row): row is FactHoverRow => row !== null)

const factCalculationRows = (fact: FactRow): FactHoverRow[] => {
  const method = fact.calculation_method?.trim() ?? ''
  if (method === 'mean') {
    return [
      {
        label: 'Formula',
        value: String.raw`\bar{x}=\frac{1}{n}\sum_{i=1}^{n}x_i`,
        tone: 'formula',
      },
      { label: 'Window', value: 'Complete historical months' },
    ]
  }
  if (method === 'percentile:p75') {
    return [
      { label: 'Formula', value: String.raw`P_{75}=Q(0.75)`, tone: 'formula' },
      { label: 'Window', value: 'Complete historical months' },
    ]
  }
  if (method === 'percentile:p90') {
    return [
      { label: 'Formula', value: String.raw`P_{90}=Q(0.90)`, tone: 'formula' },
      { label: 'Window', value: 'Complete historical months' },
    ]
  }
  if (method === 'current_budget') {
    return [
      {
        label: 'Formula',
        value: String.raw`B_{\mathrm{before}}=\mathrm{active\ budget\ cap}`,
        tone: 'formula',
      },
      { label: 'Window', value: 'Current proposal month' },
    ]
  }
  if (method === 'sum_targets_plus_buffer') {
    return [
      {
        label: 'Formula',
        value: String.raw`B_{\mathrm{after}}=\sum \mathrm{targets}+\mathrm{buffer}`,
        tone: 'formula',
      },
      { label: 'Window', value: 'Proposed budget month' },
    ]
  }
  if (method === 'p90_tail_reserve') {
    return [
      {
        label: 'Formula',
        value: String.raw`\mathrm{buffer}\geq\max(0,P_{90}-\mathrm{target})`,
        tone: 'formula',
      },
      { label: 'Window', value: 'Proposed budget month' },
    ]
  }
  return fact.calculation_method ? [{ label: 'Calculation', value: humanizeMethod(method) }] : []
}

const FactFormula = ({ tex }: { tex: string }) => {
  const html = useMemo(
    () => katex.renderToString(tex, { displayMode: true, throwOnError: false }),
    [tex]
  )

  return (
    <div
      className="rounded-sm bg-zinc-50 px-2 py-1 text-center text-[11px] text-zinc-800 [&_.katex-display]:my-0 [&_.katex]:text-[1em]"
      // biome-ignore lint/security/noDangerouslySetInnerHtml: KaTeX-generated markup from controlled formula strings.
      dangerouslySetInnerHTML={{ __html: html }}
    />
  )
}

export const FactSpan = ({
  fact,
  verification,
  onSelect,
  selected = false,
  className,
}: FactSpanProps) => {
  const triggerRef = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState(false)
  const [cardStyle, setCardStyle] = useState<CSSProperties>({})
  const showTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const clearShowTimer = useCallback(() => {
    if (showTimerRef.current) {
      clearTimeout(showTimerRef.current)
      showTimerRef.current = null
    }
  }, [])

  const scheduleShow = useCallback(() => {
    clearShowTimer()
    showTimerRef.current = setTimeout(() => {
      showTimerRef.current = null
      setOpen(true)
    }, HOVER_SHOW_MS)
  }, [clearShowTimer])

  const hideCard = useCallback(() => {
    clearShowTimer()
    setOpen(false)
  }, [clearShowTimer])

  useEffect(() => () => clearShowTimer(), [clearShowTimer])

  useLayoutEffect(() => {
    if (!open || !triggerRef.current) {
      return
    }

    const rect = triggerRef.current.getBoundingClientRect()
    const gap = 8
    const estimatedH = 140
    const spaceBelow = window.innerHeight - rect.bottom - gap
    const placeBelow = spaceBelow >= estimatedH * 0.45 || rect.top < estimatedH
    const maxW = 'min(18rem, calc(100vw - 1.5rem))'
    const left = Math.min(Math.max(12, rect.left), window.innerWidth - 12 - 288)

    if (placeBelow) {
      setCardStyle({
        position: 'fixed',
        top: rect.bottom + gap,
        left,
        maxWidth: maxW,
        zIndex: 100,
      })
    } else {
      setCardStyle({
        position: 'fixed',
        top: rect.top - gap,
        left,
        maxWidth: maxW,
        zIndex: 100,
        transform: 'translateY(-100%)',
      })
    }
  }, [open])

  useEffect(() => {
    if (!open) {
      return
    }
    const close = () => setOpen(false)
    window.addEventListener('scroll', close, true)
    window.addEventListener('resize', close)
    return () => {
      window.removeEventListener('scroll', close, true)
      window.removeEventListener('resize', close)
    }
  }, [open])

  const hoverId = `fact-hover-${fact.id}`
  const timeStr = formatFactHoverTime(fact.query_timestamp)
  const sourceStr = sourceLabelEn(fact)
  const budgetGroups: FactHoverGroup[] = [
    {
      title: 'Value',
      rows: compactFactHoverRows([
        { label: 'Amount', value: fact.display_value },
        verification ? { label: 'Verification', value: confidenceLabel(verification) } : null,
      ]),
    },
    {
      title: 'Source',
      rows: compactFactHoverRows([
        sourceStr ? { label: 'Dataset', value: sourceStr } : null,
        timeStr ? { label: 'Captured', value: timeStr } : null,
      ]),
    },
    {
      title: 'Method',
      rows: compactFactHoverRows([
        ...factCalculationRows(fact),
        fact.field_path ? { label: 'Field', value: humanizeFactPath(fact.field_path) } : null,
        fact.tool_name ? { label: 'Tool', value: humanizeToolName(fact.tool_name) } : null,
      ]),
    },
  ].filter((group) => group.rows.length > 0)

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        data-fact-id={fact.id}
        aria-describedby={open ? hoverId : undefined}
        onClick={() => onSelect?.(fact.id)}
        onMouseEnter={scheduleShow}
        onMouseLeave={hideCard}
        className={cn(
          'inline rounded-sm text-zinc-900 tabular-nums underline underline-offset-2 transition-colors',
          verificationUnderline(verification),
          'hover:decoration-zinc-700 focus-visible:outline-none focus-visible:decoration-zinc-900',
          selected && 'decoration-zinc-900',
          className
        )}
      >
        {fact.display_value}
      </button>
      {open &&
        createPortal(
          <div
            id={hoverId}
            role="tooltip"
            style={cardStyle}
            className={cn(
              'pointer-events-none w-64 rounded-md border border-zinc-100 bg-white p-0 text-zinc-900',
              'text-left shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_24px_rgba(0,0,0,0.08)]'
            )}
          >
            <div className="flex flex-col px-3 py-2.5">
              <div className="flex items-baseline justify-between gap-3 pb-2 shadow-[inset_0_-1px_0_0_rgba(0,0,0,0.06)]">
                <span className="min-w-0 truncate text-[11px] font-medium text-zinc-900">
                  {fact.label}
                </span>
                <span className="shrink-0 text-[10px] text-zinc-400">Fact</span>
              </div>
              <div className="flex flex-col py-1.5">
                {budgetGroups.map((group) => (
                  <section key={group.title} className="py-1.5">
                    <div className="flex items-center gap-2 pb-1">
                      <p className="shrink-0 text-[10px] font-medium tracking-normal text-zinc-400">
                        {group.title}
                      </p>
                      <div className="h-px min-w-0 flex-1 bg-zinc-100" />
                    </div>
                    <dl className="flex flex-col">
                      {group.rows.map((item) => (
                        <div key={item.label} className="py-0.5">
                          {item.tone === 'formula' ? (
                            <div className="flex flex-col gap-1">
                              <dt className="text-[11px] text-zinc-400">{item.label}</dt>
                              <dd>
                                <FactFormula tex={item.value} />
                              </dd>
                            </div>
                          ) : (
                            <div className="flex items-baseline justify-between gap-3">
                              <dt className="text-[11px] text-zinc-400">{item.label}</dt>
                              <dd className="max-w-[9.5rem] text-right text-[11px] tabular-nums text-zinc-700">
                                {item.value}
                              </dd>
                            </div>
                          )}
                        </div>
                      ))}
                    </dl>
                  </section>
                ))}
              </div>
            </div>
          </div>,
          document.body
        )}
    </>
  )
}
