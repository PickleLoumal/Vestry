import {
  type CSSProperties,
  useCallback,
  useEffect,
  useLayoutEffect,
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
  const metaLine = [timeStr, sourceStr].filter(Boolean).join(' · ')
  const metaEntries: [string, string][] = []
  if (fact.field_path) metaEntries.push(['path', fact.field_path])
  if (fact.api_endpoint) metaEntries.push(['endpoint', fact.api_endpoint])
  if (fact.calculation_method) metaEntries.push(['calc', fact.calculation_method])
  if (fact.tool_name) metaEntries.push(['tool', fact.tool_name])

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
              'pointer-events-none rounded-sm border border-zinc-200 bg-white px-2.5 py-2',
              'text-left max-w-[16rem]'
            )}
          >
            <div className="flex items-center gap-1.5">
              <div className="text-[11px] font-medium text-zinc-500 select-none">{fact.label}</div>
              {verification && (
                <span
                  className={cn(
                    'text-[10px] font-medium tabular-nums',
                    verification.confidence >= 0.9
                      ? 'text-emerald-600'
                      : verification.confidence >= 0.7
                        ? 'text-amber-600'
                        : 'text-red-500'
                  )}
                >
                  {confidenceLabel(verification)}
                </span>
              )}
            </div>
            <div className="mt-0.5 text-[13px] text-zinc-900 tabular-nums">
              {fact.display_value}
            </div>
            {metaEntries.length > 0 && (
              <div className="mt-1.5 space-y-0.5">
                {metaEntries.map(([k, v]) => (
                  <div key={k} className="flex gap-2 text-[11px] leading-tight">
                    <span className="shrink-0 text-zinc-400">{k}</span>
                    <span className="text-zinc-600 font-mono text-[10px] break-all">{v}</span>
                  </div>
                ))}
              </div>
            )}
            {metaLine ? (
              <div className="mt-1.5 text-[11px] text-zinc-400 tabular-nums">{metaLine}</div>
            ) : null}
          </div>,
          document.body
        )}
    </>
  )
}
