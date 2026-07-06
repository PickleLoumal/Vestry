import { Pencil } from 'lucide-react'

import { Button } from '@/components/ui/Button'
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

/** Thin hairline placeholder for absent values — same idiom as the budget plan table. */
const GoalEmptyValue = () => (
  <span aria-label="No value" className="inline-block h-px w-2 bg-zinc-300 align-middle" />
)

/** Restrained progress track (budget-bar weight: 3px, full rounding, zinc fill). */
const GoalProgressTrack = ({ fill, muted }: { fill: number; muted?: boolean }) => (
  <div className="h-[3px] w-full rounded-full bg-zinc-100" aria-hidden>
    <div
      className={cn('h-full rounded-full', muted ? 'bg-zinc-300' : 'bg-zinc-900/80')}
      style={{ width: `${fill}%` }}
    />
  </div>
)

/**
 * Statement-timeline node carried over to guardrail rows:
 * filled when the target is already met, outlined while pending, muted when off.
 */
const GoalMetricDot = ({ metric }: { metric: GoalMetricView }) => {
  const disabled = metric.enabled === false
  return (
    <span
      aria-hidden
      className={cn(
        'size-1.5 shrink-0 rounded-full border',
        disabled
          ? 'border-zinc-200 bg-zinc-100'
          : metric.passed === true
            ? 'border-zinc-900 bg-zinc-900'
            : 'border-zinc-300 bg-white'
      )}
    />
  )
}

/** Current ledger value with breach tone — rose is reserved for financial risk only. */
const GoalNowCell = ({ metric }: { metric: GoalMetricView }) => {
  if (metric.enabled === false) {
    return <span className="text-[11px] text-zinc-400">Off</span>
  }
  const currentText = goalMetricCurrentText(metric)
  if (!currentText) return <GoalEmptyValue />
  return (
    <span
      className={cn('tabular-nums', metric.passed === false ? 'text-rose-600' : 'text-zinc-500')}
    >
      {currentText}
    </span>
  )
}

const GoalGapCell = ({ metric }: { metric: GoalMetricView }) => {
  if (metric.enabled === false) return <GoalEmptyValue />
  const gapText = goalMetricGapText(metric)
  if (!gapText) return <GoalEmptyValue />
  return (
    <span
      className={cn('tabular-nums', metric.passed === false ? 'text-rose-600' : 'text-zinc-500')}
    >
      {gapText}
    </span>
  )
}

/**
 * Guardrails as a thin allocation-style table (mirrors the budget plan columns):
 * Guardrail | Now | Gap | Target. Form carries hierarchy; colour stays grayscale.
 */
const GoalGuardrailTable = ({ guardrails }: { guardrails: GoalMetricView[] }) => (
  <table className="w-full table-fixed border-collapse text-[12px]">
    <colgroup>
      <col className="w-auto" />
      <col className="w-[5.5rem]" />
      <col className="w-[6.5rem]" />
      <col className="w-[6rem]" />
    </colgroup>
    <thead>
      <tr className="border-b border-zinc-100 text-[11px] font-normal text-zinc-400">
        <th scope="col" className="py-1.5 pr-3 text-left align-middle font-normal">
          Guardrail
        </th>
        <th scope="col" className="px-3 py-1.5 text-right align-middle font-normal">
          Now
        </th>
        <th scope="col" className="px-3 py-1.5 text-right align-middle font-normal">
          Gap
        </th>
        <th scope="col" className="py-1.5 pl-3 text-right align-middle font-normal">
          Target
        </th>
      </tr>
    </thead>
    <tbody className="divide-y divide-zinc-100">
      {guardrails.map((metric, index) => {
        const disabled = metric.enabled === false
        return (
          <tr key={`${metric.metricId}-${metric.targetValue}-${index}`}>
            <td className="py-2 pr-3 align-middle">
              <span className="flex min-w-0 items-center gap-2">
                <GoalMetricDot metric={metric} />
                <span className={cn('truncate', disabled ? 'text-zinc-400' : 'text-zinc-900')}>
                  {goalMetricName(metric)}
                </span>
              </span>
            </td>
            <td className="px-3 py-2 text-right align-middle">
              <GoalNowCell metric={metric} />
            </td>
            <td className="px-3 py-2 text-right align-middle">
              <GoalGapCell metric={metric} />
            </td>
            <td
              className={cn(
                'py-2 pl-3 text-right align-middle tabular-nums',
                disabled ? 'text-zinc-300' : 'text-zinc-900'
              )}
            >
              {goalMetricTargetText(metric)}
            </td>
          </tr>
        )
      })}
    </tbody>
  </table>
)

/** "Now {value} · {gap}" caption under the primary track — statement-annotation voice. */
const GoalCurrentNote = ({ metric }: { metric: GoalMetricView }) => {
  const currentText = goalMetricCurrentText(metric)
  if (!currentText) return null
  const breached = metric.passed === false
  const gapText = goalMetricGapText(metric)
  return (
    <span className="text-[11px] tabular-nums text-zinc-400">
      Now{' '}
      <span className={cn('font-medium', breached ? 'text-rose-600' : 'text-zinc-600')}>
        {currentText}
      </span>
      {gapText ? (
        <span className="text-zinc-400">
          {' '}
          {'\u00b7'} {gapText}
        </span>
      ) : null}
    </span>
  )
}

/** Footer detail row — installment language: label left, value right, hairline rules. */
const GoalDetailRow = ({
  label,
  value,
  caption,
  captionTone,
}: {
  label: string
  value: string
  caption?: string | null
  captionTone?: 'default' | 'overdue'
}) => (
  <div className="flex items-baseline justify-between gap-4 py-3">
    <span className="shrink-0 text-[13px] text-zinc-500">{label}</span>
    <span className="flex min-w-0 items-baseline gap-2 text-right">
      <span className="min-w-0 truncate text-[13px] font-medium tabular-nums text-zinc-900">
        {value}
      </span>
      {caption ? (
        <span
          className={cn(
            'shrink-0 text-[11px]',
            captionTone === 'overdue' ? 'text-rose-600' : 'text-zinc-400'
          )}
        >
          {caption}
        </span>
      ) : null}
    </span>
  </div>
)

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
  const metaParts = [
    model.priority ? `${goalLabel(model.priority)} priority` : null,
    model.scopeText,
  ].filter((part): part is string => Boolean(part))

  return (
    <div className="flex flex-col gap-6 pt-1">
      {/* Hero — overline, title, quiet meta line (statement voice: one chip, dotted text) */}
      <div className="flex items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-2">
          {model.isUpdate ? (
            <span className="text-[11px] font-medium text-zinc-400">
              Updating goal{model.goalId ? ` \u00b7 ${model.goalId}` : ''}
            </span>
          ) : null}
          <h3 className="text-balance text-xl font-semibold leading-tight tracking-tight text-zinc-900">
            {model.title}
          </h3>
          {model.status || metaParts.length > 0 ? (
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              {model.status ? (
                <span
                  className={cn(
                    'rounded border px-1.5 py-0.5 text-[12px] font-normal leading-none',
                    goalStatusTone(model.status)
                  )}
                >
                  {goalLabel(model.status)}
                </span>
              ) : null}
              {metaParts.length > 0 ? (
                <span className="text-[12px] text-zinc-500">{metaParts.join(' \u00b7 ')}</span>
              ) : null}
            </div>
          ) : null}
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

      {/* Primary target — budget-plan hero number: light operator, bold value, small unit */}
      {primary ? (
        <div className="flex flex-col gap-3 border-t border-zinc-100 pt-5">
          <div className="flex items-end justify-between gap-4">
            <div className="min-w-0">
              <p className="text-[10px] font-medium text-zinc-400">Primary target</p>
              <p className="mt-1 truncate text-[15px] font-medium leading-snug text-zinc-900">
                {goalMetricName(primary)}
              </p>
            </div>
            <div className="flex shrink-0 items-baseline gap-1.5 tabular-nums">
              <span className="text-lg font-normal leading-none text-zinc-300">
                {goalOperatorSymbol(primary.operator)}
              </span>
              <span className="text-2xl font-semibold leading-none tracking-tight text-zinc-900">
                {formatGoalTargetValue(primary.targetValue)}
              </span>
              {primaryUnit ? (
                <span className="text-[0.78em] font-normal text-zinc-400">{primaryUnit}</span>
              ) : null}
            </div>
          </div>
          {primaryProgress !== null ? (
            <div className="flex flex-col gap-1.5">
              <GoalProgressTrack fill={primaryProgress} />
              <GoalCurrentNote metric={primary} />
            </div>
          ) : (
            <GoalCurrentNote metric={primary} />
          )}
        </div>
      ) : null}

      {/* Guardrails — allocation-style table, count on the right like every section header */}
      {model.guardrails.length > 0 ? (
        <div className="flex flex-col gap-2.5 border-t border-zinc-100 pt-5">
          <div className="flex items-baseline justify-between gap-2">
            <span className="text-[13px] font-medium text-zinc-900">Guardrails</span>
            <span className="text-[11px] tabular-nums text-zinc-400">
              {model.guardrails.length}
            </span>
          </div>
          <GoalGuardrailTable guardrails={model.guardrails} />
        </div>
      ) : null}

      {/* Details — installment-style hairline rows: target date, then flattened metadata */}
      {model.targetDate || model.metadataRows.length > 0 ? (
        <div className="flex flex-col divide-y divide-zinc-100 border-t border-zinc-100 pt-2">
          {model.targetDate ? (
            <GoalDetailRow
              label="Target date"
              value={model.targetDate.absolute}
              caption={model.targetDate.relative}
              captionTone={model.targetDate.overdue ? 'overdue' : 'default'}
            />
          ) : null}
          {model.metadataRows.map((row) => (
            <GoalDetailRow key={row.key} label={row.label} value={row.value} />
          ))}
        </div>
      ) : null}
    </div>
  )
}
