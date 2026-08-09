import {
  type GoalExpectedState,
  type GoalFactorCatalogItem,
  type GoalFactorRuleInput,
  type GoalFactorWindow,
  type GoalFundingMode,
  type GoalImportance,
  type GoalLifecycleState,
  useBindGoalFunding,
  useCreateGoal,
  useGoalFactorCatalog,
  usePreviewGoalFundingBinding,
  useTransitionGoalLifecycle,
} from '@/components/goals/api'
import { createGoalCommandIdempotencyKey, goalExpectedState } from '@/components/goals/goalCommand'
import { compareGoalDecimals, normalizeGoalDecimalPrecision } from '@/components/goals/goalDecimal'
import { goalCurrencyFractionDigits } from '@/components/goals/goalFundsMoney'
import { useAccountsForType } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { WorkspaceFormDialog } from '@/components/ui/workspace-form-dialog'
import currencyCodes from '@/shared/currency-codes.json'
import { Add01Icon, Delete02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type FormEvent, useMemo, useRef, useState } from 'react'

type FactorDraft = {
  key: string
  metricKey: string
  windowKind: GoalFactorWindow['kind']
  windowMonths: string
  healthyBoundary: string
  criticalBoundary: string
  healthEffect: 'required' | 'informational'
}

const CURRENCIES = new Set(currencyCodes as string[])

const today = () => new Date().toISOString().slice(0, 10)

function newFactor(metricKey = ''): FactorDraft {
  return {
    key: crypto.randomUUID(),
    metricKey,
    windowKind: 'current_position',
    windowMonths: '3',
    healthyBoundary: '',
    criticalBoundary: '',
    healthEffect: 'required',
  }
}

function factorWindow(item: GoalFactorCatalogItem | undefined, current: FactorDraft) {
  if (!item) return current.windowKind
  return item.supported_windows.includes(current.windowKind)
    ? current.windowKind
    : item.supported_windows[0]
}

function newCreateWorkflowKeys() {
  return {
    create: createGoalCommandIdempotencyKey('create'),
    binding: createGoalCommandIdempotencyKey('bind'),
    lifecycle: createGoalCommandIdempotencyKey('lifecycle'),
  }
}

export function goalFactorSetValidationError(factors: GoalFactorRuleInput[]) {
  const enabledFactors = factors.filter((factor) => factor.enabled)
  if (
    enabledFactors.length > 0 &&
    !enabledFactors.some((factor) => factor.health_effect === 'required')
  ) {
    return 'Factor-backed Goals require at least one required health factor.'
  }
  if (
    enabledFactors.length > 0 &&
    enabledFactors.filter((factor) => factor.presentation_role === 'primary').length !== 1
  ) {
    return 'Factor-backed Goals require exactly one enabled primary factor.'
  }
  const identities = new Set<string>()
  for (const [index, factor] of factors.entries()) {
    const identity = JSON.stringify([
      factor.metric_key,
      factor.scope?.type ?? 'ledger',
      factor.window.kind,
      factor.window.months ?? null,
    ])
    if (identities.has(identity)) {
      return `Factor ${index + 1} repeats the same metric, scope, and window.`
    }
    identities.add(identity)
  }
  return null
}

export function GoalCreateDialog({
  open,
  onOpenChange,
  defaultCurrency,
  onCreated,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  defaultCurrency: string
  onCreated?: (goalId: string) => void
}) {
  const createGoal = useCreateGoal()
  const bindGoalFunding = useBindGoalFunding()
  const previewGoalFunding = usePreviewGoalFundingBinding()
  const transitionGoal = useTransitionGoalLifecycle()
  const catalogQuery = useGoalFactorCatalog()
  const [title, setTitle] = useState('')
  const [purpose, setPurpose] = useState('')
  const [importance, setImportance] = useState<GoalImportance>('standard')
  const [lifecycle, setLifecycle] = useState<GoalLifecycleState>('draft')
  const [effectiveFrom, setEffectiveFrom] = useState(today())
  const [factors, setFactors] = useState<FactorDraft[]>([newFactor()])
  const [includeFunding, setIncludeFunding] = useState(false)
  const [fundingMode, setFundingMode] = useState<GoalFundingMode>('virtual')
  const [fundingAccountId, setFundingAccountId] = useState('')
  const [fundingCurrency, setFundingCurrency] = useState(defaultCurrency)
  const [fundingTarget, setFundingTarget] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [createdGoalId, setCreatedGoalId] = useState<string | null>(null)
  const [expectedState, setExpectedState] = useState<GoalExpectedState | null>(null)
  const [createAttempted, setCreateAttempted] = useState(false)
  const [fundingBound, setFundingBound] = useState(false)
  const [workflowStep, setWorkflowStep] = useState<'creating' | 'binding' | 'transitioning' | null>(
    null
  )
  const commandKeysRef = useRef<ReturnType<typeof newCreateWorkflowKeys> | null>(null)
  if (commandKeysRef.current === null) commandKeysRef.current = newCreateWorkflowKeys()
  const accountsQuery = useAccountsForType('transfer', {
    enabled: open && includeFunding && fundingMode === 'existing',
  })

  const catalog = catalogQuery.data?.factors ?? []
  const planCurrency = fundingCurrency.trim().toUpperCase()
  const accounts = useMemo(() => {
    const rows = [
      ...(accountsQuery.data?.source_accounts ?? []),
      ...(accountsQuery.data?.destination_accounts ?? []),
    ]
    return Array.from(new Map(rows.map((account) => [account.id, account])).values()).filter(
      (account) =>
        account.type === 'asset' && !account.is_system && account.currency_code === planCurrency
    )
  }, [accountsQuery.data, planCurrency])
  const workflowPending = workflowStep !== null

  const renewBindingCommand = () => {
    commandKeysRef.current = {
      ...(commandKeysRef.current ?? newCreateWorkflowKeys()),
      binding: createGoalCommandIdempotencyKey('bind', createdGoalId ?? 'new'),
    }
    previewGoalFunding.reset()
    bindGoalFunding.reset()
  }

  const updateFactor = (key: string, patch: Partial<FactorDraft>) => {
    setFactors((current) =>
      current.map((factor) => (factor.key === key ? { ...factor, ...patch } : factor))
    )
  }

  const reset = () => {
    createGoal.reset()
    previewGoalFunding.reset()
    bindGoalFunding.reset()
    transitionGoal.reset()
    setTitle('')
    setPurpose('')
    setImportance('standard')
    setLifecycle('draft')
    setEffectiveFrom(today())
    setFactors([newFactor()])
    setIncludeFunding(false)
    setFundingMode('virtual')
    setFundingAccountId('')
    setFundingCurrency(defaultCurrency)
    setFundingTarget('')
    setError(null)
    setCreatedGoalId(null)
    setExpectedState(null)
    setCreateAttempted(false)
    setFundingBound(false)
    setWorkflowStep(null)
    commandKeysRef.current = newCreateWorkflowKeys()
  }

  const close = (nextOpen: boolean) => {
    if (workflowPending) return
    if (!nextOpen) reset()
    onOpenChange(nextOpen)
  }

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setError(null)
    if (!title.trim()) {
      setError('Enter a Goal title.')
      return
    }
    if (factors.length === 0 && !includeFunding) {
      setError('Add at least one factor or a funding plan.')
      return
    }
    const normalizedFactors: GoalFactorRuleInput[] = []
    for (const [index, factor] of factors.entries()) {
      const item = catalog.find((entry) => entry.key === factor.metricKey)
      const healthy = normalizeGoalDecimalPrecision(factor.healthyBoundary, 6, 24)
      const critical = normalizeGoalDecimalPrecision(factor.criticalBoundary, 6, 24)
      if (!item || healthy === null || critical === null) {
        setError(`Complete the boundaries for factor ${index + 1}.`)
        return
      }
      const boundaryOrder = compareGoalDecimals(critical, healthy)
      if (
        (item.direction === 'at_least' && boundaryOrder !== null && boundaryOrder >= 0) ||
        (item.direction === 'at_most' && boundaryOrder !== null && boundaryOrder <= 0)
      ) {
        setError(
          item.direction === 'at_least'
            ? `${item.label}: critical must be below healthy.`
            : `${item.label}: critical must be above healthy.`
        )
        return
      }
      const kind = factorWindow(item, factor)
      const trailingMonths = Number(factor.windowMonths)
      if (
        kind === 'trailing_months' &&
        (!Number.isInteger(trailingMonths) || trailingMonths < 1 || trailingMonths > 24)
      ) {
        setError(`${item.label}: trailing months must be a whole number from 1 to 24.`)
        return
      }
      normalizedFactors.push({
        metric_key: item.key,
        scope: { type: 'ledger' as const },
        window: {
          kind,
          ...(kind === 'trailing_months' ? { months: trailingMonths } : {}),
        },
        enabled: true,
        presentation_role: index === 0 ? ('primary' as const) : ('supporting' as const),
        health_effect: factor.healthEffect,
        direction: item.direction,
        healthy_boundary: healthy,
        critical_boundary: critical,
      })
    }
    const factorSetError = goalFactorSetValidationError(normalizedFactors)
    if (factorSetError) {
      setError(factorSetError)
      return
    }
    if (includeFunding && !CURRENCIES.has(planCurrency)) {
      setError('Choose a supported three-letter funding currency.')
      return
    }
    const target = fundingTarget.trim()
      ? normalizeGoalDecimalPrecision(
          fundingTarget.replaceAll(',', '').trim(),
          goalCurrencyFractionDigits(planCurrency),
          24
        )
      : null
    if (fundingTarget.trim() && (target === null || compareGoalDecimals(target, '0') !== 1)) {
      setError('Funding target must be greater than zero.')
      return
    }
    if (
      includeFunding &&
      fundingMode === 'existing' &&
      !accounts.some((account) => account.id === fundingAccountId)
    ) {
      setError(`Choose an existing ${planCurrency} funding account.`)
      return
    }
    createGoal.reset()
    previewGoalFunding.reset()
    bindGoalFunding.reset()
    transitionGoal.reset()
    const commandKeys = commandKeysRef.current ?? newCreateWorkflowKeys()
    commandKeysRef.current = commandKeys
    try {
      let goalId = createdGoalId
      let commandExpectedState = expectedState
      if (!goalId) {
        setWorkflowStep('creating')
        setCreateAttempted(true)
        const result = await createGoal.mutateAsync({
          idempotency_key: commandKeys.create,
          definition: {
            title: title.trim(),
            purpose: purpose.trim() || undefined,
            importance,
            effective_from: effectiveFrom,
            factors: normalizedFactors,
            funding_plan: includeFunding
              ? { currency: planCurrency, target_amount: target ?? null }
              : null,
          },
        })
        goalId = result.goal.id
        commandExpectedState = goalExpectedState(result.goal)
        setCreatedGoalId(goalId)
        setExpectedState(commandExpectedState)
        onCreated?.(goalId)
      }
      let bindingComplete = fundingBound
      if (includeFunding && !bindingComplete) {
        if (!commandExpectedState) throw new Error('Created Goal state is unavailable for binding.')
        setWorkflowStep('binding')
        const actionability = await previewGoalFunding.mutateAsync({
          goal_id: goalId,
          request:
            fundingMode === 'existing'
              ? {
                  action: 'bind',
                  funding_mode: 'existing',
                  existing_account_id: fundingAccountId,
                }
              : { action: 'bind', funding_mode: 'virtual' },
        })
        if (!actionability.can_execute) {
          throw new Error(actionability.blockers[0] ?? 'This funding binding is not actionable.')
        }
        if (actionability.funding_mode === null) {
          throw new Error('Funding binding preview returned no funding mode.')
        }
        if (
          actionability.funding_mode === 'existing' &&
          actionability.selected_account_id === null
        ) {
          throw new Error('Funding binding preview returned no selected account.')
        }
        const result = await bindGoalFunding.mutateAsync({
          goal_id: goalId,
          binding:
            actionability.funding_mode === 'existing'
              ? {
                  idempotency_key: commandKeys.binding,
                  expected_state: actionability.expected_state,
                  funding_mode: 'existing',
                  existing_account_id: actionability.selected_account_id as string,
                }
              : {
                  idempotency_key: commandKeys.binding,
                  expected_state: actionability.expected_state,
                  funding_mode: 'virtual',
                },
        })
        commandExpectedState = goalExpectedState(result.goal)
        setExpectedState(commandExpectedState)
        bindingComplete = true
        setFundingBound(true)
      }
      if (lifecycle !== 'draft') {
        if (!commandExpectedState) {
          throw new Error('Created Goal state is unavailable for lifecycle transition.')
        }
        setWorkflowStep('transitioning')
        await transitionGoal.mutateAsync({
          goal_id: goalId,
          idempotency_key: commandKeys.lifecycle,
          expected_state: commandExpectedState,
          to_state: lifecycle,
          reason: 'Activated after Goal setup completed',
        })
      }
      reset()
      onOpenChange(false)
    } catch {
      // Mutation state owns the exact failed step; completed commands remain recorded for retry.
    } finally {
      setWorkflowStep(null)
    }
  }

  return (
    <WorkspaceFormDialog
      open={open}
      onOpenChange={close}
      title="Create goal"
      appearance="account"
      maxWidthClassName="max-w-[720px]"
      onSubmit={submit}
      dismissDisabled={workflowPending}
      formClassName="[&_label]:text-[13px] [&_label]:font-normal [&_input]:h-8 [&_input]:rounded-[9px] [&_[role=combobox]]:h-8 [&_[role=combobox]]:rounded-[9px]"
      footer={
        <>
          <Button type="button" variant="outline" size="sm" onClick={() => close(false)}>
            {createdGoalId ? 'Finish later' : 'Cancel'}
          </Button>
          <Button
            type="submit"
            size="sm"
            disabled={
              workflowPending ||
              (factors.length > 0 && (catalogQuery.isLoading || catalogQuery.isError)) ||
              (includeFunding &&
                fundingMode === 'existing' &&
                (accountsQuery.isLoading || accountsQuery.isError || accounts.length === 0))
            }
          >
            {workflowPending
              ? workflowStep === 'creating'
                ? 'Creating draft…'
                : workflowStep === 'binding'
                  ? 'Binding funding…'
                  : 'Updating lifecycle…'
              : createdGoalId && includeFunding && !fundingBound
                ? 'Retry funding binding'
                : createdGoalId && lifecycle !== 'draft'
                  ? 'Retry lifecycle transition'
                  : createAttempted
                    ? 'Retry goal creation'
                    : 'Create goal'}
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        <fieldset
          disabled={Boolean(createdGoalId) || createAttempted || workflowPending}
          className="contents"
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="goal-title">Title</Label>
              <Input id="goal-title" value={title} onChange={(e) => setTitle(e.target.value)} />
            </div>
            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="goal-purpose">Purpose</Label>
              <Textarea
                id="goal-purpose"
                value={purpose}
                onChange={(e) => setPurpose(e.target.value)}
                placeholder="Why this matters and what trade-offs it should guide."
              />
            </div>
            <div className="space-y-1.5">
              <Label>Importance</Label>
              <Select
                value={importance}
                onValueChange={(value) => setImportance(value as GoalImportance)}
              >
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="essential">Essential</SelectItem>
                  <SelectItem value="standard">Standard</SelectItem>
                  <SelectItem value="aspirational">Aspirational</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label>After setup</Label>
              <Select
                value={lifecycle}
                onValueChange={(value) => setLifecycle(value as GoalLifecycleState)}
              >
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="draft">Draft</SelectItem>
                  <SelectItem value="active">Active</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="goal-effective">Effective from</Label>
              <Input
                id="goal-effective"
                type="date"
                max={today()}
                value={effectiveFrom}
                onChange={(e) => setEffectiveFrom(e.target.value)}
              />
            </div>
          </div>

          <section className="space-y-3">
            <div className="flex items-end justify-between gap-4">
              <div>
                <h3 className="text-[13px] font-medium text-zinc-900">Factor rules</h3>
              </div>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => setFactors((current) => [...current, newFactor(catalog[0]?.key)])}
                disabled={factors.length >= 12}
              >
                <HugeiconsIcon icon={Add01Icon} size={14} strokeWidth={1.7} aria-hidden />
                Add factor
              </Button>
            </div>
            {catalogQuery.isLoading && factors.length > 0 ? (
              <output className="text-xs text-zinc-500">Loading factor catalog…</output>
            ) : catalogQuery.isError && factors.length > 0 ? (
              <div
                className="flex items-center justify-between gap-3 text-xs text-red-600"
                role="alert"
              >
                <span>Factor catalog could not be loaded.</span>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => catalogQuery.refetch()}
                >
                  Retry
                </Button>
              </div>
            ) : catalog.length === 0 && factors.length > 0 ? (
              <output className="text-xs text-zinc-500">No Goal factors are available.</output>
            ) : null}
            {factors.map((factor, index) => {
              const item = catalog.find((entry) => entry.key === factor.metricKey)
              const windows = item?.supported_windows ?? []
              return (
                <div
                  key={factor.key}
                  className="grid gap-3 rounded-xl border border-zinc-200 p-4 sm:grid-cols-6"
                >
                  <div className="space-y-1.5 sm:col-span-3">
                    <Label>{index === 0 ? 'Primary factor' : `Supporting factor ${index}`}</Label>
                    <Select
                      value={factor.metricKey}
                      onValueChange={(value) => {
                        const next = catalog.find((entry) => entry.key === value)
                        updateFactor(factor.key, {
                          metricKey: value,
                          windowKind: next?.supported_windows[0] ?? 'current_position',
                        })
                      }}
                    >
                      <SelectTrigger>
                        <SelectValue placeholder="Choose a ledger factor" />
                      </SelectTrigger>
                      <SelectContent>
                        {catalog.map((entry) => (
                          <SelectItem key={entry.key} value={entry.key}>
                            {entry.label}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                  <div className="space-y-1.5 sm:col-span-2">
                    <Label>Window</Label>
                    <Select
                      value={factorWindow(item, factor)}
                      onValueChange={(value) =>
                        updateFactor(factor.key, {
                          windowKind: value as GoalFactorWindow['kind'],
                        })
                      }
                    >
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {windows.map((window) => (
                          <SelectItem key={window} value={window}>
                            {window.replaceAll('_', ' ')}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                  <div className="flex items-end justify-end sm:col-span-1">
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      onClick={() =>
                        setFactors((current) => current.filter((entry) => entry.key !== factor.key))
                      }
                    >
                      <HugeiconsIcon icon={Delete02Icon} size={16} strokeWidth={1.7} aria-hidden />
                      <span className="sr-only">Remove factor</span>
                    </Button>
                  </div>
                  {factorWindow(item, factor) === 'trailing_months' ? (
                    <div className="space-y-1.5 sm:col-span-2">
                      <Label>Trailing months</Label>
                      <Input
                        type="number"
                        min="1"
                        max="24"
                        value={factor.windowMonths}
                        onChange={(e) => updateFactor(factor.key, { windowMonths: e.target.value })}
                      />
                    </div>
                  ) : null}
                  <div className="space-y-1.5 sm:col-span-2">
                    <Label>Healthy boundary</Label>
                    <Input
                      type="text"
                      inputMode="decimal"
                      value={factor.healthyBoundary}
                      onChange={(e) =>
                        updateFactor(factor.key, { healthyBoundary: e.target.value })
                      }
                    />
                  </div>
                  <div className="space-y-1.5 sm:col-span-2">
                    <Label>Critical boundary</Label>
                    <Input
                      type="text"
                      inputMode="decimal"
                      value={factor.criticalBoundary}
                      onChange={(e) =>
                        updateFactor(factor.key, { criticalBoundary: e.target.value })
                      }
                    />
                  </div>
                  <div className="space-y-1.5 sm:col-span-2">
                    <Label>Health effect</Label>
                    <Select
                      value={factor.healthEffect}
                      onValueChange={(value) =>
                        updateFactor(factor.key, {
                          healthEffect: value as FactorDraft['healthEffect'],
                        })
                      }
                    >
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="required">Required</SelectItem>
                        <SelectItem value="informational">Informational</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  {item ? (
                    <p className="self-end text-xs text-zinc-500 sm:col-span-4">
                      {item.description} · {item.direction.replace('_', ' ')}
                    </p>
                  ) : null}
                </div>
              )
            })}
          </section>
        </fieldset>

        <section className="space-y-4">
          <div className="flex items-center justify-between gap-4">
            <h3 className="text-[13px] font-medium text-zinc-900">Funding plan</h3>
            <Button
              type="button"
              size="sm"
              variant={includeFunding ? 'default' : 'outline'}
              onClick={() => {
                setIncludeFunding((value) => !value)
                renewBindingCommand()
              }}
              disabled={createAttempted || workflowPending}
            >
              {includeFunding ? 'Included' : 'Add funding'}
            </Button>
          </div>
          {includeFunding ? (
            <div className="grid gap-4 sm:grid-cols-3">
              <div className="space-y-1.5">
                <Label>Mode</Label>
                <Select
                  value={fundingMode}
                  onValueChange={(value) => {
                    setFundingMode(value as GoalFundingMode)
                    setFundingAccountId('')
                    renewBindingCommand()
                  }}
                  disabled={workflowPending || fundingBound}
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="virtual">Virtual account</SelectItem>
                    <SelectItem value="existing">Existing account</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="goal-funding-currency">Plan currency</Label>
                <Input
                  id="goal-funding-currency"
                  maxLength={3}
                  value={fundingCurrency}
                  disabled={createAttempted || workflowPending}
                  onChange={(event) => {
                    setFundingCurrency(event.target.value)
                    setFundingAccountId('')
                    renewBindingCommand()
                  }}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="goal-funding-target">Target amount</Label>
                <Input
                  id="goal-funding-target"
                  type="text"
                  inputMode="decimal"
                  value={fundingTarget}
                  disabled={createAttempted || workflowPending}
                  onChange={(event) => setFundingTarget(event.target.value)}
                />
              </div>
              {fundingMode === 'existing' ? (
                <div className="space-y-1.5 sm:col-span-2">
                  <Label>Account</Label>
                  <Select
                    value={fundingAccountId}
                    onValueChange={(value) => {
                      setFundingAccountId(value)
                      renewBindingCommand()
                    }}
                    disabled={workflowPending || fundingBound}
                  >
                    <SelectTrigger>
                      <SelectValue
                        placeholder={`Choose a ${planCurrency || 'matching'} asset account`}
                      />
                    </SelectTrigger>
                    <SelectContent>
                      {accounts.map((account) => (
                        <SelectItem key={account.id} value={account.id}>
                          {account.name} · {account.currency_code}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  {accountsQuery.isLoading ? (
                    <output className="text-xs text-zinc-500">Loading accounts…</output>
                  ) : accountsQuery.isError ? (
                    <div
                      className="flex items-center justify-between gap-3 text-xs text-red-600"
                      role="alert"
                    >
                      <span>Accounts could not be loaded.</span>
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() => accountsQuery.refetch()}
                      >
                        Retry
                      </Button>
                    </div>
                  ) : accounts.length === 0 ? (
                    <output className="text-xs text-zinc-500">
                      No {planCurrency || 'matching'} asset accounts are available.
                    </output>
                  ) : null}
                </div>
              ) : null}
            </div>
          ) : null}
        </section>

        {error ||
        createGoal.error ||
        previewGoalFunding.error ||
        bindGoalFunding.error ||
        transitionGoal.error ? (
          <p className="text-[13px] text-red-600" role="alert">
            {error ??
              (createGoal.error instanceof Error
                ? createGoal.error.message
                : previewGoalFunding.error instanceof Error
                  ? previewGoalFunding.error.message
                  : bindGoalFunding.error instanceof Error
                    ? bindGoalFunding.error.message
                    : transitionGoal.error instanceof Error
                      ? transitionGoal.error.message
                      : String(
                          createGoal.error ??
                            previewGoalFunding.error ??
                            bindGoalFunding.error ??
                            transitionGoal.error
                        ))}
          </p>
        ) : null}
      </div>
    </WorkspaceFormDialog>
  )
}
