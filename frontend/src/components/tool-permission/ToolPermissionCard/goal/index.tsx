import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import { PencilEdit02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type React from 'react'
import type { ProposalItemView } from '../../proposals/types'
import { renderDraftInput } from '../shared/controls'
import { initialDraftValueForField } from '../shared/drafts'
import type { DraftValue, ProposalFieldConfig } from '../shared/types'
import {
  type GoalCardModel,
  type GoalFundingPlanProposalView,
  buildGoalCardModel,
  formatGoalValue,
  goalLabel,
} from './helpers'

const healthTone: Record<string, string> = {
  healthy: 'bg-emerald-50 text-emerald-700',
  at_risk: 'bg-amber-50 text-amber-700',
  critical: 'bg-rose-50 text-rose-700',
  unknown: 'bg-zinc-100 text-zinc-600',
}

type DefinitionModel = Extract<GoalCardModel, { mode: 'definition' }>
type LifecycleModel = Extract<GoalCardModel, { mode: 'lifecycle' }>
type BindingModel = Extract<GoalCardModel, { mode: 'binding' }>
type FundsModel = Extract<GoalCardModel, { mode: 'funds' }>
type ArchiveModel = Extract<GoalCardModel, { mode: 'archive' }>

function GoalBadge({ value }: { value: string }) {
  return (
    <span
      className={cn(
        'rounded-full px-2 py-1 text-[11px] font-medium',
        healthTone[value] ?? 'bg-zinc-100 text-zinc-600'
      )}
    >
      {goalLabel(value)}
    </span>
  )
}

function FundingPlanSummary({ plan }: { plan: GoalFundingPlanProposalView }) {
  return (
    <div className="rounded-xl bg-zinc-50 px-4 py-3">
      <div className="flex items-center justify-between gap-4">
        <div>
          <p className="text-[11px] font-medium text-zinc-400">Funding plan</p>
          <p className="mt-1 text-sm font-medium text-zinc-900">{plan.currency}</p>
        </div>
        <p className="text-right text-sm tabular-nums text-zinc-900">
          {plan.targetAmount === null
            ? 'Open-ended'
            : formatGoalValue(plan.targetAmount, plan.currency)}
        </p>
      </div>
      <p className="mt-2 text-xs text-zinc-500">
        Account binding and funding transfers are reviewed as separate commands.
      </p>
    </div>
  )
}

function DefinitionCard({ model }: { model: DefinitionModel }) {
  return (
    <div className="space-y-5">
      <div>
        <p className="text-[11px] font-medium text-zinc-400">
          {model.action === 'create' ? 'New Goal definition' : 'Definition revision'}
          {model.goalId ? ` · ${model.goalId}` : ''}
        </p>
        <h3 className="mt-1.5 text-xl font-semibold tracking-tight text-zinc-900">{model.title}</h3>
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-zinc-500">
          {model.importance ? <span className="capitalize">{model.importance}</span> : null}
          {model.effectiveFrom ? <span>Effective {model.effectiveFrom}</span> : null}
          {model.previewHealth ? <GoalBadge value={model.previewHealth} /> : null}
          {model.previewCompleteness ? (
            <span className="capitalize">{model.previewCompleteness} data</span>
          ) : null}
        </div>
        {model.purpose ? (
          <p className="mt-3 text-sm leading-6 text-zinc-600">{model.purpose}</p>
        ) : null}
      </div>

      {model.factors.length > 0 ? (
        <div className="overflow-hidden rounded-xl border border-zinc-200">
          <table className="w-full text-left text-xs">
            <thead className="bg-zinc-50 text-zinc-500">
              <tr>
                <th className="px-3 py-2 font-medium">Factor</th>
                <th className="px-3 py-2 text-right font-medium">Actual</th>
                <th className="px-3 py-2 text-right font-medium">Healthy</th>
                <th className="px-3 py-2 text-right font-medium">Critical</th>
                <th className="px-3 py-2 text-right font-medium">Health</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {model.factors.map((factor) => (
                <tr key={factor.key}>
                  <td className="px-3 py-3">
                    <div className="flex items-center gap-2">
                      <p className="font-medium text-zinc-900">{factor.label}</p>
                      {!factor.enabled ? (
                        <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-[10px] font-medium text-zinc-500">
                          Disabled
                        </span>
                      ) : null}
                    </div>
                    <p className="mt-0.5 capitalize text-zinc-400">
                      {factor.role} · {factor.effect} · {factor.window}
                    </p>
                  </td>
                  <td className="px-3 py-3 text-right tabular-nums text-zinc-700">
                    {factor.enabled
                      ? formatGoalValue(factor.currentValue, factor.unit)
                      : 'Not assessed'}
                  </td>
                  <td className="px-3 py-3 text-right tabular-nums text-zinc-700">
                    {factor.direction === 'at_least' ? '≥ ' : '≤ '}
                    {formatGoalValue(factor.healthyBoundary, factor.unit)}
                  </td>
                  <td className="px-3 py-3 text-right tabular-nums text-zinc-700">
                    {factor.direction === 'at_least' ? '< ' : '> '}
                    {formatGoalValue(factor.criticalBoundary, factor.unit)}
                  </td>
                  <td className="px-3 py-3 text-right">
                    {factor.enabled ? (
                      <GoalBadge value={factor.health} />
                    ) : (
                      <span className="text-zinc-500">Disabled</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : model.fundingPlan ? (
        <p className="rounded-xl bg-zinc-50 px-3 py-2 text-xs text-zinc-500">
          Funding-only Goal. No factor health applies.
        </p>
      ) : null}

      {model.fundingPlan ? <FundingPlanSummary plan={model.fundingPlan} /> : null}
    </div>
  )
}

function LifecycleCard({ model }: { model: LifecycleModel }) {
  return (
    <div>
      <p className="text-[11px] font-medium text-zinc-400">Goal lifecycle transition</p>
      <h3 className="mt-1.5 text-xl font-semibold tracking-tight text-zinc-900">{model.title}</h3>
      <div className="mt-5 flex items-center gap-3 rounded-xl bg-zinc-50 px-4 py-4 text-sm">
        <span className="capitalize text-zinc-500">{goalLabel(model.fromState)}</span>
        <HugeiconsIcon
          icon={ArrowRight01Icon}
          size={14}
          strokeWidth={1.7}
          className="text-zinc-300"
          aria-hidden
        />
        <span className="font-medium capitalize text-zinc-950">
          {goalLabel(model.lifecycleState)}
        </span>
      </div>
      {model.reason ? <p className="mt-3 text-sm leading-6 text-zinc-600">{model.reason}</p> : null}
    </div>
  )
}

function BindingCard({ model }: { model: BindingModel }) {
  const selectedAccount =
    model.action === 'unbind'
      ? 'No funding account'
      : (model.selectedAccountName ??
        model.selectedAccountId ??
        (model.fundingMode === 'virtual' ? 'New virtual Goal account' : 'Account unavailable'))
  return (
    <div className="space-y-5">
      <div>
        <p className="text-[11px] font-medium text-zinc-400">
          Goal funding binding · {model.action}
          {model.goalId ? ` · ${model.goalId}` : ''}
        </p>
        <h3 className="mt-1.5 text-xl font-semibold tracking-tight text-zinc-900">{model.title}</h3>
        <p className="mt-2 text-xs text-zinc-500">
          {[
            model.expectedLifecycleState && goalLabel(model.expectedLifecycleState),
            model.expectedDefinitionRevisionId &&
              `Definition ${model.expectedDefinitionRevisionId}`,
            model.expectedFundingBindingRevision !== null &&
              `Expected binding ${model.expectedFundingBindingRevision}`,
          ]
            .filter(Boolean)
            .join(' · ')}
        </p>
      </div>
      <div className="grid gap-4 rounded-xl border border-zinc-200 px-4 py-4 sm:grid-cols-2">
        <div>
          <p className="text-[11px] font-medium text-zinc-400">Current funding state</p>
          <p className="mt-1 text-sm font-medium text-zinc-900">
            {model.currentBindingRevision === null
              ? 'Unbound'
              : `Binding revision ${model.currentBindingRevision}`}
          </p>
          <p className="mt-1 text-xs text-zinc-500">
            Plan currency {model.planCurrency ?? 'unavailable'}
          </p>
          <p className="mt-2 text-sm tabular-nums text-zinc-700">
            Balance {formatGoalValue(model.currentFundingAmount, model.planCurrency)}
          </p>
        </div>
        <div className="sm:text-right">
          <p className="text-[11px] font-medium text-zinc-400">Selected binding</p>
          <p className="mt-1 text-sm font-medium text-zinc-900">{selectedAccount}</p>
          {model.selectedAccountId && model.selectedAccountId !== model.selectedAccountName ? (
            <p className="mt-1 break-all text-[11px] text-zinc-400">{model.selectedAccountId}</p>
          ) : null}
          <p className="mt-1 text-xs capitalize text-zinc-500">
            {[model.fundingMode && goalLabel(model.fundingMode), model.selectedAccountCurrency]
              .filter(Boolean)
              .join(' · ') || 'Binding will be removed'}
          </p>
        </div>
      </div>
      {model.blockers.length > 0 ? (
        <div
          role="alert"
          className="space-y-1 rounded-xl bg-rose-50 px-4 py-3 text-xs text-rose-700"
        >
          {model.blockers.map((blocker) => (
            <p key={blocker}>{blocker}</p>
          ))}
        </div>
      ) : !model.canExecute ? (
        <p role="alert" className="text-xs text-rose-700">
          This binding command cannot execute against the frozen Goal state.
        </p>
      ) : null}
      {model.reason ? <p className="text-sm leading-6 text-zinc-600">{model.reason}</p> : null}
    </div>
  )
}

function AccountIdentity({ label, name, id }: { label: string; name: string; id: string | null }) {
  return (
    <div>
      <p className="text-[11px] text-zinc-400">{label}</p>
      <p className="mt-1 text-sm font-medium text-zinc-900">{name}</p>
      {id ? <p className="mt-1 break-all text-[11px] text-zinc-400">{id}</p> : null}
    </div>
  )
}

function FundsCard({ model }: { model: FundsModel }) {
  const { funds } = model
  const destinationAmount =
    funds.settledAmount ??
    (funds.sourceCurrency === funds.destinationCurrency ? funds.amount : null)
  const fundingCurrency =
    funds.direction === 'contribution' ? funds.destinationCurrency : funds.sourceCurrency
  return (
    <div>
      <p className="text-[11px] font-medium text-zinc-400">
        Goal funding · {funds.direction}
        {model.goalId ? ` · ${model.goalId}` : ''}
      </p>
      <h3 className="mt-1.5 text-xl font-semibold tracking-tight text-zinc-900">{funds.title}</h3>
      <p className="mt-2 text-xs text-zinc-500">
        {[
          funds.lifecycleState && goalLabel(funds.lifecycleState),
          funds.definitionRevisionId && `Definition ${funds.definitionRevisionId}`,
          funds.bindingRevision !== null && `Binding revision ${funds.bindingRevision}`,
        ]
          .filter(Boolean)
          .join(' · ')}
      </p>
      {funds.fundingAccountId || funds.fundingAmount !== null ? (
        <div className="mt-4 flex flex-wrap items-baseline justify-between gap-3 rounded-xl border border-zinc-200 px-4 py-3 text-xs">
          <span className="break-all text-zinc-500">
            Funding account {funds.fundingAccountId ?? '—'}
          </span>
          <span className="font-medium tabular-nums text-zinc-900">
            Balance {formatGoalValue(funds.fundingAmount, fundingCurrency)}
          </span>
        </div>
      ) : null}
      <div className="mt-5 grid gap-3 rounded-xl bg-zinc-50 px-4 py-4 sm:grid-cols-[1fr_auto_1fr] sm:items-center">
        <div>
          <AccountIdentity label="From" name={funds.source} id={funds.sourceId} />
          <p className="mt-2 text-sm tabular-nums text-zinc-600">
            {formatGoalValue(funds.amount, funds.sourceCurrency)}
          </p>
          {funds.sourceAvailableBalance !== null ? (
            <p className="mt-1 text-[11px] text-zinc-400">
              Available {formatGoalValue(funds.sourceAvailableBalance, funds.sourceCurrency)}
            </p>
          ) : null}
        </div>
        <HugeiconsIcon
          icon={ArrowRight01Icon}
          size={14}
          strokeWidth={1.7}
          className="hidden text-zinc-300 sm:block"
          aria-hidden
        />
        <div className="sm:text-right">
          <AccountIdentity label="To" name={funds.destination} id={funds.destinationId} />
          <p className="mt-2 text-sm tabular-nums text-zinc-600">
            {formatGoalValue(destinationAmount, funds.destinationCurrency)}
          </p>
        </div>
      </div>
      {funds.isCrossCurrency ? (
        <div className="mt-3 rounded-xl border border-zinc-200 px-4 py-3 text-xs text-zinc-500">
          <p className="font-medium text-zinc-700">Frozen system quote</p>
          <p className="mt-1">
            {funds.systemFxRate !== null
              ? `1 ${funds.sourceCurrency ?? ''} = ${funds.systemFxRate} ${funds.destinationCurrency ?? ''}`
              : 'Rate unavailable'}
            {funds.systemSettledAmount !== null
              ? ` · ${formatGoalValue(funds.systemSettledAmount, funds.destinationCurrency)}`
              : ''}
          </p>
          <p className="mt-1">
            {[funds.quoteDate, funds.rateSource, funds.settlementSource]
              .filter(Boolean)
              .join(' · ')}
          </p>
          {funds.requiresSettlementConfirmation ? (
            <p className="mt-2 font-medium text-amber-700">Settlement confirmation required</p>
          ) : null}
        </div>
      ) : null}
      {funds.executedRate !== null || funds.feeAmount !== null ? (
        <p className="mt-3 text-xs text-zinc-500">
          {funds.executedRate !== null
            ? `Approved FX rate 1 ${funds.sourceCurrency ?? ''} = ${funds.executedRate} ${funds.destinationCurrency ?? ''}`
            : ''}
          {funds.executedRate !== null && funds.feeAmount !== null ? ' · ' : ''}
          {funds.feeAmount !== null
            ? `Fee ${formatGoalValue(funds.feeAmount, funds.feeCurrency ?? funds.sourceCurrency)}`
            : ''}
        </p>
      ) : null}
    </div>
  )
}

function ArchiveCard({ model }: { model: ArchiveModel }) {
  return (
    <div className="space-y-5">
      <div>
        <p className="text-[11px] font-medium text-zinc-400">
          Goal archive{model.goalId ? ` · ${model.goalId}` : ''}
        </p>
        <h3 className="mt-1.5 text-xl font-semibold tracking-tight text-zinc-900">{model.title}</h3>
        <p className="mt-2 text-xs text-zinc-500">
          {[
            model.lifecycleState && goalLabel(model.lifecycleState),
            model.definitionRevisionId && `Definition ${model.definitionRevisionId}`,
            model.bindingRevision !== null && `Binding revision ${model.bindingRevision}`,
            model.quoteDate,
          ]
            .filter(Boolean)
            .join(' · ')}
        </p>
      </div>
      <div className="rounded-xl border border-zinc-200 px-4 py-3 text-xs">
        <div className="flex flex-wrap items-baseline justify-between gap-3">
          <div>
            <p className="text-[11px] font-medium text-zinc-400">Funding binding</p>
            <p className="mt-1 capitalize text-zinc-700">{goalLabel(model.fundingMode)}</p>
          </div>
          <p className="font-medium tabular-nums text-zinc-900">
            {formatGoalValue(model.currentAmount, model.currency)}
          </p>
        </div>
        {model.fundingAccountId ? (
          <p className="mt-2 break-all text-[11px] text-zinc-400">{model.fundingAccountId}</p>
        ) : null}
      </div>
      {model.blockers.length > 0 ? (
        <div role="alert" className="rounded-xl bg-rose-50 px-4 py-3 text-xs text-rose-700">
          {model.blockers.map((blocker) => (
            <p key={blocker}>{blocker}</p>
          ))}
        </div>
      ) : null}
      <div className="space-y-3">
        <p className="text-[11px] font-medium text-zinc-400">Return legs</p>
        {model.returnLegs.length === 0 ? (
          <p className="rounded-xl bg-zinc-50 px-4 py-3 text-xs text-zinc-500">
            No funds need to be returned.
          </p>
        ) : (
          model.returnLegs.map((leg) => (
            <div key={leg.sourceId} className="rounded-xl border border-zinc-200 px-4 py-4">
              <div className="grid gap-3 sm:grid-cols-[1fr_auto_1fr] sm:items-center">
                <div>
                  <AccountIdentity
                    label="Funding source"
                    name={leg.originalAccountName}
                    id={leg.originalAccountId}
                  />
                  <p className="mt-2 text-sm tabular-nums text-zinc-600">
                    {formatGoalValue(leg.sourceAmount, leg.sourceCurrency)}
                  </p>
                  <p className="mt-1 break-all text-[11px] text-zinc-400">{leg.sourceId}</p>
                </div>
                <HugeiconsIcon
                  icon={ArrowRight01Icon}
                  size={14}
                  strokeWidth={1.7}
                  className="hidden text-zinc-300 sm:block"
                  aria-hidden
                />
                <div className="sm:text-right">
                  <AccountIdentity
                    label="To"
                    name={
                      leg.destinationAccountName ??
                      (leg.requiresReplacement ? 'Replacement required' : 'Destination unavailable')
                    }
                    id={leg.destinationAccountId}
                  />
                  <p className="mt-2 text-sm tabular-nums text-zinc-600">
                    {formatGoalValue(
                      leg.settledAmount ?? leg.estimatedSettledAmount,
                      leg.destinationCurrency
                    )}
                  </p>
                </div>
              </div>
              {leg.isCrossCurrency ? (
                <div className="mt-3 border-t border-zinc-100 pt-3 text-xs text-zinc-500">
                  <p>
                    System quote 1 {leg.sourceCurrency ?? ''} = {leg.systemFxRate ?? '—'}{' '}
                    {leg.destinationCurrency ?? ''}
                    {leg.estimatedSettledAmount !== null
                      ? ` · ${formatGoalValue(leg.estimatedSettledAmount, leg.destinationCurrency)}`
                      : ''}
                  </p>
                  {leg.executedRate !== null || leg.settledAmount !== null ? (
                    <p className="mt-1">
                      Approved settlement{' '}
                      {formatGoalValue(leg.settledAmount, leg.destinationCurrency)}
                      {leg.executedRate !== null ? ` · FX rate ${leg.executedRate}` : ''}
                      {leg.settlementSource ? ` · ${leg.settlementSource}` : ''}
                    </p>
                  ) : null}
                  {leg.requiresSettlementConfirmation ? (
                    <p className="mt-2 font-medium text-amber-700">
                      Settlement confirmation required
                    </p>
                  ) : null}
                </div>
              ) : null}
            </div>
          ))
        )}
      </div>
      {!model.canArchive && model.blockers.length === 0 ? (
        <p role="alert" className="text-xs text-rose-700">
          This Goal cannot be archived with the current funding state.
        </p>
      ) : null}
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
  if (isEditing) {
    return (
      <div className="space-y-5">
        <div>
          <p className="text-[11px] font-medium text-zinc-400">Edit proposal</p>
          <h3 className="mt-1.5 text-lg font-semibold text-zinc-900">
            {item.current_revision.summary}
          </h3>
        </div>
        <div className="grid gap-4">
          {editableFields.map((field) => {
            const value = draftValues[field.key] ?? initialDraftValueForField(item, field)
            return (
              <div key={field.key} className="space-y-1.5">
                <span className="text-xs font-medium text-zinc-600">{field.label}</span>
                {renderDraftInput(
                  field,
                  value,
                  (next) => setDraftValues((current) => ({ ...current, [field.key]: next })),
                  savingEdit
                )}
              </div>
            )
          })}
        </div>
        <div className="flex justify-end gap-2 border-t border-zinc-100 pt-4">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={cancelEdit}
            disabled={savingEdit}
          >
            Cancel
          </Button>
          <Button type="button" size="sm" onClick={() => void saveEdit(item)} disabled={savingEdit}>
            {savingEdit ? 'Saving…' : 'Save changes'}
          </Button>
        </div>
      </div>
    )
  }

  const model = buildGoalCardModel(item)
  return (
    <div className="relative">
      {model.mode === 'definition' ? <DefinitionCard model={model} /> : null}
      {model.mode === 'lifecycle' ? <LifecycleCard model={model} /> : null}
      {model.mode === 'binding' ? <BindingCard model={model} /> : null}
      {model.mode === 'funds' ? <FundsCard model={model} /> : null}
      {model.mode === 'archive' ? <ArchiveCard model={model} /> : null}
      {model.mode === 'unsupported' ? (
        <div role="alert" className="text-sm text-zinc-600">
          <p className="font-medium text-zinc-900">{model.title}</p>
          <p className="mt-1">Unsupported Goal command: {model.actionType}</p>
        </div>
      ) : null}
      {item.status === 'pending' && canEdit && editableFields.length > 0 ? (
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          className="absolute right-0 top-0 size-7 text-zinc-500"
          aria-label="Edit Goal proposal"
          onClick={() => startEdit(item)}
        >
          <HugeiconsIcon icon={PencilEdit02Icon} size={13} strokeWidth={1.7} aria-hidden />
        </Button>
      ) : null}
    </div>
  )
}
