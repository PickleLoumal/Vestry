import { Skeleton } from '@/components/ui/skeleton'
import { VestryCard } from '@/components/ui/VestryCard'
import { VestryIcon } from '@/components/icons/VestryIcon'
import { IconSwapPair } from '@/components/ui/icon-swap'
import {
  SUMMARY_CARD_SURFACE_CLASS,
  SUMMARY_CARD_SURFACE_STYLE,
} from '@/components/ui/summaryCardSurface'
import { cn } from '@/lib/utils'
import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { useOverviewInsights } from '@/features/automations/insights'
import { useReducedMotion } from 'motion/react'
import { useId, useLayoutEffect, useRef, useState } from 'react'
import './budget-insight.css'
import { useBudgetPanelLayout } from './BudgetOverviewPanels'

function insightLanguage(): 'en' | 'zh-Hans' | 'zh-Hant' {
  const locale = Intl.DateTimeFormat().resolvedOptions().locale
  if (!locale.startsWith('zh')) return 'en'
  return /Hant|TW|HK|MO/i.test(locale) ? 'zh-Hant' : 'zh-Hans'
}

export function BudgetInsight({ plan }: { plan: BudgetPlanResponse }) {
  const query = useOverviewInsights()
  const [expandedText, setExpandedText] = useState<string | null>(null)
  const bodyRef = useRef<HTMLParagraphElement>(null)
  const bodyId = useId()
  const reducedMotion = useReducedMotion()
  const [bodySize, setBodySize] = useState({ full: 0, collapsed: 0 })
  const panelLayout = useBudgetPanelLayout()
  const language = insightLanguage()
  const feed = query.data?.budget
  const currentMonth = plan.month === query.today.slice(0, 7)
  const insight = currentMonth ? feed?.items[0] : undefined
  const failed = query.isError || insight?.status === 'failed'
  const expanded = Boolean(insight?.text && expandedText === insight.text)
  const collapsedHeight = panelLayout?.collapsedBodyHeight ?? bodySize.collapsed
  const canExpand = bodySize.full > collapsedHeight + 1

  useLayoutEffect(() => {
    panelLayout?.reportContent({ fullHeight: bodySize.full, expanded })
  }, [panelLayout?.reportContent, bodySize.full, expanded])

  useLayoutEffect(() => {
    const body = bodyRef.current
    if (!body) return
    const measure = () => {
      const lineHeight = Number.parseFloat(getComputedStyle(body).lineHeight) || 22.75
      const next = { full: body.scrollHeight, collapsed: lineHeight * 3 }
      setBodySize((previous) =>
        previous.full === next.full && previous.collapsed === next.collapsed ? previous : next
      )
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(body)
    return () => observer.disconnect()
  }, [insight?.text])

  const bodyProps = {
    id: bodyId,
    'data-budget-insight-body': true,
    'data-fade': !expanded && canExpand,
    style: {
      height: panelLayout?.managed
        ? undefined
        : expanded || !canExpand
          ? bodySize.full
          : collapsedHeight,
      transition:
        panelLayout?.managed || reducedMotion
          ? undefined
          : 'height 320ms cubic-bezier(0.22, 1, 0.36, 1)',
    },
  }
  const body = (
    <p ref={bodyRef} className="whitespace-pre-line">
      {insight?.text}
    </p>
  )

  return (
    <VestryCard
      className={cn(
        'budget-insight-card relative -mt-4 flex min-h-28 flex-1 flex-col rounded-t-none px-5 pb-5 pt-8 text-sm leading-relaxed',
        SUMMARY_CARD_SURFACE_CLASS
      )}
      style={SUMMARY_CARD_SURFACE_STYLE}
      aria-live="polite"
    >
      {insight?.title || insight?.text ? (
        <div
          data-budget-panel-static
          className="mb-1 flex shrink-0 items-start justify-between gap-3"
        >
          {insight.title ? <h3 className="min-w-0 font-medium">{insight.title}</h3> : <span />}
          {canExpand ? (
            <button
              type="button"
              className="shrink-0 rounded-sm p-0.5 text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              aria-label={expanded ? 'Collapse budget insight' : 'Expand budget insight'}
              aria-expanded={expanded}
              aria-controls={bodyId}
              onClick={() => setExpandedText(expanded ? null : (insight?.text ?? null))}
            >
              <IconSwapPair
                state={expanded ? 'b' : 'a'}
                iconA={<VestryIcon name="ui_expand_diagonal" size={14} />}
                iconB={<VestryIcon name="ui_collapse_diagonal" size={14} />}
              />
            </button>
          ) : null}
        </div>
      ) : null}
      {insight?.text ? (
        <div
          {...bodyProps}
          className={cn(
            'budget-insight-body overflow-hidden',
            panelLayout?.managed ? 'min-h-0 flex-1' : 'shrink-0'
          )}
        >
          {body}
        </div>
      ) : null}
      {query.isPending || (currentMonth && !insight?.text && insight?.status !== 'failed') ? (
        <div aria-label="Loading budget insight" className="space-y-3">
          <Skeleton variant="shimmer" className="h-4 w-2/5" />
          <Skeleton variant="shimmer" className="h-3 w-full" />
          <Skeleton variant="shimmer" className="h-3 w-4/5" />
        </div>
      ) : null}
      {!currentMonth ? (
        <p className="text-muted-foreground">Insights follow your current monthly budget.</p>
      ) : null}
      <div data-budget-panel-static data-budget-insight-footer className="mt-auto shrink-0 pt-2">
        {insight?.generated_at ? (
          <p className="text-xs text-muted-foreground">
            {insight.stale ? 'Previous insight · ' : ''}
            Updated{' '}
            {new Intl.DateTimeFormat(language, {
              dateStyle: 'medium',
              timeStyle: 'short',
              timeZone: plan.timezone,
            }).format(new Date(insight.generated_at))}
          </p>
        ) : null}
        {failed ? (
          <div className="mt-2 flex items-baseline gap-2 text-xs text-muted-foreground">
            <p>Couldn’t update the insight.</p>
            <button
              type="button"
              className="text-foreground underline underline-offset-4"
              disabled={query.isFetching}
              onClick={() => {
                if (feed) void query.retry(feed.automation_id)
              }}
            >
              Retry
            </button>
          </div>
        ) : null}
      </div>
    </VestryCard>
  )
}
