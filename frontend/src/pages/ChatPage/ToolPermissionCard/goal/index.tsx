import { CalendarClock, Pencil } from 'lucide-react'

import { Button } from '@/components/ui/Button'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import type { ProposalItemView } from '../../proposals/types'
import { renderDraftInput } from '../shared/controls'
import { initialDraftValueForField } from '../shared/drafts'
import type { DraftValue, ProposalFieldConfig } from '../shared/types'
import {
  type GoalMetricView,
  buildGoalCardModel,
  formatGoalTargetValue,
  goalLabel,
  goalMetricCurrentText,
  goalMetricGapText,
  goalMetricName,
  goalMetricProgressPercent,
  goalMetricTargetText,
  goalMetricUnitLabel,
  goalOperatorSymbol,
  goalStatusTone,
} from './helpers'

/** Restrained 0–100 comparison bar — only rendered for percentage metrics. */
const PercentTrack = ({ fill, muted }: { fill: number; muted?: boolean }) => (
  <div className="h-1 w-full overflow-hidden rounded-full bg-zinc-100" aria-hidden>
    <div
      className={cn('h-full rounded-full', muted ? 'bg-zinc-300' : 'bg-zinc-900/80')}
      style={{ width: `${fill}%` }}
    />
  </div>
)

/** Small "Now {value} · {gap}" annotation — current ledger value + distance to target at proposal time. */
const CurrentValueNote = ({ metric }: { metric: GoalMetricView }) => {
  const currentText = goalMetricCurrentText(metric)
  if (!currentText) return null
  const breached = metric.passed === false
  const gapText = goalMetricGapText(metric)
  return (
    <span className="text-[11px] tabular-nums text-zinc-400">
      Now{' '}
      <span className={cn('font-medium', breached ? 'text-rose-500' : 'text-zinc-600')}>
        {currentText}
      </span>
      {gapText ? <span className="text-zinc-400"> {'\u00b7'} {gapText}</span> : null}
    </span>
  )
}

const GuardrailRow = ({ metric }: { metric: GoalMetricView }) => {
  const disabled = metric.enabled === false
  const progress = goalMetricProgressPercent(metric)
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center justify-between gap-3">
        <span className="flex min-w-0 items-center">
          <span
            className={cn(
              'min-w-0 truncate text-[13px] leading-snug',
              disabled ? 'text-zinc-400' : 'text-zinc-900'
            )}
          >
            {goalMetricName(metric)}
          </span>
        </span>
        <span
          className={cn(
            'shrink-0 text-[13px] tabular-nums',
            disabled ? 'text-zinc-400' : 'text-zinc-900'
          )}
        >
          {goalMetricTargetText(metric)}
        </span>
      </div>
      {progress !== null ? <PercentTrack fill={progress} muted={disabled} /> : null}
      {!disabled ? <CurrentValueNote metric={metric} /> : null}
    </div>
  )
}

export const renderGoalCard = (
  item: ProposalItemView,
  isEditing: boolean,
  editableFields: readonly ProposalFieldConfig[],
  draftValues: Record<string, DraftValue>,
  setDraftValues: React.Dispatch<React.SetStateAction<Record<string, DraftValue>>>,
  startEdit: (item: ProposalItemView) => void,
  cancelEdit: () => void,
  saveEdit: (item: ProposalItemView) => Promise<void>,
  savingEdit: boolean,
  canEdit: boolean
) => {
  const model = buildGoalCardModel(item)
  const editable = editableFields.length > 0
  const primary = model.primaryMetric

  if (isEditing) {
    return (
      <div className="flex flex-col gap-6 pt-1">
        <div className="flex flex-col gap-1.5">
          <span className="text-[11px] font-medium text-zinc-400">
            {model.isUpdate ? 'Edit goal update' : 'Edit goal'}
          </span>
          <h3 className="text-xl font-semibold tracking-tight text-zinc-900">{model.title}</h3>
        </div>

        <div className="grid grid-cols-1 gap-x-8 gap-y-5 sm:grid-cols-2">
          {editableFields.map((field) => {
            const wide = field.kind === 'json'
            const draftValue = draftValues[field.key] ?? initialDraftValueForField(item, field)
            return (
              <div key={field.key} className={cn('flex flex-col gap-2', wide && 'sm:col-span-2')}>
                <span className="text-[13px] font-medium text-zinc-700">{field.label}</span>
                {renderDraftInput(
                  field,
                  draftValue,
                  (next) => setDraftValues((current) => ({ ...current, [field.key]: next })),
                  savingEdit
                )}
              </div>
            )
          })}
        </div>

        <div className="mt-1 flex flex-wrap items-center justify-end gap-1.5 border-t border-zinc-100 pt-5">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 gap-1.5 px-1.5 text-[12px] font-normal text-zinc-500 hover:text-zinc-800"
            disabled={savingEdit}
            onClick={cancelEdit}
          >
            Cancel
          </Button>
          <Button
            type="button"
            variant="default"
            size="sm"
            className="h-7 gap-1 rounded-md px-2.5 text-[12px] font-medium"
            disabled={savingEdit}
            aria-busy={savingEdit}
            onClick={() => void saveEdit(item)}
          >
            {savingEdit ? 'Saving\u2026' : 'Save changes'}
          </Button>
        </div>
      </div>
    )
  }

  const primaryProgress = primary ? goalMetricProgressPercent(primary) : null
  const primaryUnit = primary ? goalMetricUnitLabel(primary) : null

  return (
    <div className="flex flex-col gap-7 pt-1">
      {/* Hero — title, lifecycle · priority · scope */}
      <div className="flex items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-2.5">
          {model.isUpdate ? (
            <span className="text-[11px] font-medium text-zinc-400">
              Updating goal{model.goalId ? ` \u00b7 ${model.goalId}` : ''}
            </span>
          ) : null}
          <h3 className="text-balance text-xl font-semibold leading-tight tracking-tight text-zinc-900">
            {model.title}
          </h3>
          <div className="flex flex-wrap items-center gap-1.5">
            {model.status ? (
              <span
                className={cn(
                  'rounded-md border px-2 py-0.5 text-[11px] font-normal',
                  goalStatusTone(model.status)
                )}
              >
                {goalLabel(model.status)}
              </span>
            ) : null}
            {model.priority ? (
              <Badge
                variant="muted"
                size="sm"
                className="rounded-md px-2 py-0.5 text-[11px] font-normal"
              >
                {goalLabel(model.priority)}
              </Badge>
            ) : null}
            {model.scopeText ? (
              <Badge
                variant="outline"
                size="sm"
                className="rounded-md border-zinc-200 px-2 py-0.5 text-[11px] font-normal text-zinc-500"
              >
                {model.scopeText}
              </Badge>
            ) : null}
          </div>
        </div>
        {item.status === 'pending' && canEdit && editable ? (
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            className="size-6 shrink-0 rounded-md text-muted-foreground hover:text-foreground [&_svg]:size-3"
            aria-label="Edit goal"
            onClick={() => startEdit(item)}
          >
            <Pencil />
          </Button>
        ) : null}
      </div>

      {/* Primary target — flat, no nested card; thin rule sets it apart */}
      {primary ? (
        <div className="flex flex-col gap-3 border-t border-zinc-100 pt-6">
          <div className="flex items-end justify-between gap-4">
            <div className="min-w-0">
              <p className="text-[11px] font-medium text-zinc-400">Primary target</p>
              <p className="mt-1.5 truncate text-[15px] font-medium leading-snug text-zinc-900">
                {goalMetricName(primary)}
              </p>
            </div>
            <div className="flex shrink-0 items-baseline gap-1.5">
              <span className="text-lg font-normal leading-none tabular-nums text-zinc-300">
                {goalOperatorSymbol(primary.operator)}
              </span>
              <span className="text-[28px] font-semibold leading-none tracking-tight tabular-nums text-zinc-900">
                {formatGoalTargetValue(primary.targetValue)}
              </span>
              {primaryUnit ? (
                <span className="text-sm font-normal text-zinc-400">{primaryUnit}</span>
              ) : null}
            </div>
          </div>
          {primaryProgress !== null ? (
            <div className="flex flex-col gap-1.5">
              <PercentTrack fill={primaryProgress} />
              <CurrentValueNote metric={primary} />
            </div>
          ) : (
            <CurrentValueNote metric={primary} />
          )}
        </div>
      ) : null}

      {/* Guardrails — full list, target + restrained percent bar, no raw ids */}
      {model.guardrails.length > 0 ? (
        <div className="flex flex-col gap-4 border-t border-zinc-100 pt-6">
          <div className="flex items-baseline justify-between gap-2">
            <span className="text-[13px] font-medium text-zinc-900">Guardrails</span>
            <span className="text-[11px] tabular-nums text-zinc-400">
              {model.guardrails.length}
            </span>
          </div>
          <div className="flex flex-col gap-4">
            {model.guardrails.map((metric, index) => (
              <GuardrailRow
                key={`${metric.metricId}-${metric.targetValue}-${index}`}
                metric={metric}
              />
            ))}
          </div>
        </div>
      ) : null}

      {/* Target date — calendar affordance + relative countdown */}
      {model.targetDate ? (
        <div className="flex items-center justify-between gap-4 border-t border-zinc-100 pt-6">
          <span className="flex items-center gap-2 text-[13px] text-zinc-500">
            <CalendarClock className="size-3.5 text-zinc-400" aria-hidden />
            Target date
          </span>
          <span className="flex items-baseline gap-2">
            <span className="text-[13px] font-medium tabular-nums text-zinc-900">
              {model.targetDate.absolute}
            </span>
            {model.targetDate.relative ? (
              <span
                className={cn(
                  'text-[11px]',
                  model.targetDate.overdue ? 'text-rose-500' : 'text-zinc-400'
                )}
              >
                {model.targetDate.relative}
              </span>
            ) : null}
          </span>
        </div>
      ) : null}

      {/* Metadata — flattened key/value chips so nothing stays hidden as raw JSON */}
      {model.metadataRows.length > 0 ? (
        <div className="flex flex-col gap-3 border-t border-zinc-100 pt-6">
          <span className="text-[11px] font-medium text-zinc-400">Metadata</span>
          <div className="flex flex-wrap gap-1.5">
            {model.metadataRows.map((row) => (
              <Badge
                key={row.key}
                variant="muted"
                size="sm"
                className="rounded-md px-2 py-0.5 text-[11px] font-normal"
              >
                <span className="text-zinc-400">{row.label}</span>
                <span className="ml-1.5 text-zinc-700">{row.value}</span>
              </Badge>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  )
}
