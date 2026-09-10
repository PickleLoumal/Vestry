import { AccountIdentityPicker } from '@/components/accounts/AccountIdentityPicker'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { CategoryPicker } from '@/components/transactions/CategoryPicker'
import { useAccountsForType } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import { Field, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Switch } from '@/components/ui/switch'
import { VestrySelection } from '@/components/ui/vestry-selection-menu'
import {
  WorkspaceFormDialog,
  workspaceAccountFormControlClassName,
  workspaceAccountFormSelectTriggerClassName,
  workspaceFormLabelClassName,
} from '@/components/ui/workspace-form-dialog'
import { useCategories } from '@/features/categories/hooks'
import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { cn } from '@/lib/utils'
import { ApiError } from '@/shared/api/fetcher'
import type { SubscriptionResponse, SubscriptionScheduleInput } from '@/shared/api/generated/model'
import currencyCodes from '@/shared/currency-codes.json'
import {
  Alert02Icon,
  Link01Icon,
  Loading03Icon,
  PauseIcon,
  PlayIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { motion } from 'framer-motion'
import { type FormEvent, useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'
import { SubscriptionBrandMark } from './SubscriptionBrandMark'
import { useCreateSubscription, useUpdateSubscription } from './api'

function todayISO(timeZone: string): string {
  return getLocalDateKey(new Date(), timeZone)
}

const FREQUENCIES = [
  { value: 'weekly', label: 'Weekly' },
  { value: 'monthly', label: 'Monthly' },
  { value: 'quarterly', label: 'Quarterly' },
  { value: 'yearly', label: 'Yearly' },
] as const

const CURRENCIES = currencyCodes as string[]
type SubscriptionFrequency = (typeof FREQUENCIES)[number]['value']
const INVALID_CONTROL_CLASS = 'border-destructive outline-2 outline-destructive/20 outline-offset-0'

type FieldErrors = {
  name?: string
  sourceUrl?: string
  currency?: string
  amount?: string
  account?: string
  subscriptionDate?: string
}

function FormFieldError({ message }: { message?: string }) {
  if (!message) return null
  return (
    <motion.p
      role="alert"
      className="text-xs text-destructive"
      initial={{ opacity: 0, y: -4 }}
      animate={{ opacity: 1, y: 0 }}
    >
      {message}
    </motion.p>
  )
}

function normalizeOptionalUrl(value: string): string | null {
  const trimmed = value.trim()
  if (!trimmed) return null

  try {
    return new URL(trimmed).toString()
  } catch {
    return null
  }
}

interface SubscriptionFormProps {
  open: boolean
  editing?: SubscriptionResponse | null
  onClose: () => void
  onSuccess?: () => void
}

export function SubscriptionForm({ open, editing, onClose, onSuccess }: SubscriptionFormProps) {
  const isEdit = Boolean(editing)
  const timezone = useProfileTimezone()
  const { currency: reportingCurrency } = useReportingCurrency()

  const [name, setName] = useState(editing?.name ?? '')
  const [sourceUrl, setSourceUrl] = useState(editing?.source_url ?? '')
  const [amount, setAmount] = useState(editing?.amount ? String(editing.amount) : '')
  const [currency, setCurrency] = useState(editing?.currency ?? reportingCurrency ?? '')
  const editingSchedule = editing?.schedule_revisions.find(
    (revision) => revision.effective_until === null
  )
  const initialDate = editing ? editingSchedule!.subscription_date : todayISO(timezone)
  const [frequency, setFrequency] = useState<SubscriptionFrequency>(
    editingSchedule?.frequency ?? 'monthly'
  )
  const [subscriptionDate, setSubscriptionDate] = useState(initialDate)
  const [accountId, setAccountId] = useState(editing?.account_id ?? '')
  const [categoryId, setCategoryId] = useState(editing?.category_id ?? '')
  const [autoPost, setAutoPost] = useState(editing?.auto_post ?? true)
  const [serverError, setServerError] = useState<string | null>(null)
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({})
  const [shake, setShake] = useState(false)
  const fieldsRef = useRef<HTMLDivElement>(null)

  const { data: accountsData } = useAccountsForType('expense')
  const accounts = accountsData?.source_accounts ?? []
  const { data: categoriesData } = useCategories()

  const effectiveAccountId = accountId || accounts[0]?.id || ''
  const expenseCategories = useMemo(
    () => (categoriesData?.items ?? []).filter((category) => category.type === 'expense'),
    [categoriesData?.items]
  )
  const selectedCategoryLabel =
    expenseCategories.find((category) => category.id === categoryId)?.full_path ?? 'No category'

  useEffect(() => {
    if (!accountId && accounts[0]?.id) {
      setAccountId(accounts[0].id)
    }
  }, [accounts, accountId])

  useEffect(() => {
    if (open) {
      setName(editing?.name ?? '')
      setSourceUrl(editing?.source_url ?? '')
      setAmount(editing?.amount ? String(editing.amount) : '')
      setCurrency(editing?.currency ?? reportingCurrency ?? '')
      const nextDate = editing ? editingSchedule!.subscription_date : todayISO(timezone)
      setFrequency(editingSchedule?.frequency ?? 'monthly')
      setSubscriptionDate(nextDate)
      setAccountId(editing?.account_id ?? '')
      setCategoryId(editing?.category_id ?? '')
      setAutoPost(editing?.auto_post ?? true)
      setServerError(null)
      setFieldErrors({})
      setShake(false)
    }
  }, [open, editing, editingSchedule, reportingCurrency, timezone])

  const createSubscription = useCreateSubscription()
  const updateSubscription = useUpdateSubscription()
  const [isChangingStatus, setIsChangingStatus] = useState(false)
  const isSaving =
    createSubscription.isPending || (updateSubscription.isPending && !isChangingStatus)
  const isPending = isSaving || isChangingStatus
  const previewUsesStoredIcon =
    editing != null && name === editing.name && sourceUrl === (editing.source_url ?? '')

  const clearFieldError = (key: keyof FieldErrors) => {
    setFieldErrors((prev) => {
      const next = { ...prev }
      delete next[key]
      return next
    })
  }

  const buildSchedule = (): SubscriptionScheduleInput => ({
    frequency,
    subscription_date: subscriptionDate,
    timezone: editingSchedule?.timezone ?? timezone,
  })

  const scheduleRuleChanged = (schedule: SubscriptionScheduleInput): boolean =>
    schedule.frequency !== editingSchedule?.frequency ||
    schedule.subscription_date !== editingSchedule?.subscription_date

  const handleSubmit = async (event: FormEvent, active?: boolean) => {
    event.preventDefault()
    if (isPending) return
    setServerError(null)

    const nextErrors: FieldErrors = {}
    const normalizedSourceUrl = sourceUrl.trim() ? normalizeOptionalUrl(sourceUrl) : null
    if (!name.trim()) nextErrors.name = 'Required'
    if (sourceUrl.trim() && !normalizedSourceUrl) {
      nextErrors.sourceUrl = 'Enter a valid URL, including https://.'
    }
    if (!currency) nextErrors.currency = 'Choose a currency'
    const numericAmount = Number.parseFloat(amount)
    if (!Number.isFinite(numericAmount) || numericAmount <= 0) {
      nextErrors.amount = 'Enter an amount greater than zero'
    }
    if (!effectiveAccountId) nextErrors.account = 'Choose an account'
    if (!subscriptionDate) nextErrors.subscriptionDate = 'Choose a date'
    if (Object.keys(nextErrors).length > 0) {
      setFieldErrors(nextErrors)
      setShake(true)
      requestAnimationFrame(() =>
        fieldsRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus({
          preventScroll: true,
        })
      )
      return
    }
    setFieldErrors({})
    if (active !== undefined) setIsChangingStatus(true)

    try {
      const schedule = buildSchedule()
      if (isEdit && editing) {
        const updated = await updateSubscription.mutateAsync({
          id: editing.id,
          expected_version: editing.version,
          as_of: todayISO(timezone),
          patch: {
            name,
            source_url: normalizedSourceUrl,
            amount: Number.parseFloat(amount),
            currency,
            account_id: effectiveAccountId,
            category_id: categoryId || null,
            auto_post: autoPost,
          },
          schedule_change: scheduleRuleChanged(schedule) ? schedule : undefined,
          active,
        })
        if (active !== undefined) {
          toast.success(
            active
              ? updated.active === false
                ? `Subscription resumes on ${schedule.subscription_date}`
                : 'Subscription resumed'
              : 'Subscription paused'
          )
        }
      } else {
        await createSubscription.mutateAsync({
          name,
          source_url: normalizedSourceUrl,
          amount: Number.parseFloat(amount),
          currency,
          as_of: todayISO(timezone),
          schedule,
          account_id: effectiveAccountId,
          category_id: categoryId || null,
          auto_post: autoPost,
        })
      }

      onSuccess?.()
      onClose()
    } catch (error) {
      const action = active === undefined ? 'save' : active ? 'resume' : 'pause'
      setServerError(
        error instanceof ApiError && error.status === 409
          ? 'Subscription changed. Close and reopen it, then try again.'
          : `Failed to ${action} subscription. Please try again.`
      )
    } finally {
      setIsChangingStatus(false)
    }
  }

  return (
    <WorkspaceFormDialog
      open={open}
      onOpenChange={(isOpen) => {
        if (!isOpen) onClose()
      }}
      title={isEdit ? 'Edit subscription' : 'Create subscription'}
      appearance="account"
      showHeader={false}
      maxWidthClassName="max-w-[640px]"
      onSubmit={handleSubmit}
      dismissDisabled={isPending}
      contentProps={{ 'aria-describedby': undefined }}
      footer={
        <>
          {editing && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={isPending}
              aria-busy={isChangingStatus}
              onClick={(event) => handleSubmit(event, !editing.active)}
            >
              <HugeiconsIcon
                icon={isChangingStatus ? Loading03Icon : editing.active ? PauseIcon : PlayIcon}
                size={14}
                strokeWidth={1.7}
                className={isChangingStatus ? 'animate-spin' : undefined}
                aria-hidden
              />
              {isChangingStatus
                ? editing.active
                  ? 'Pausing…'
                  : 'Resuming…'
                : editing.active
                  ? 'Pause subscription'
                  : 'Resume subscription'}
            </Button>
          )}
          <motion.div
            className="ml-auto flex items-center gap-2"
            animate={shake ? { x: [0, -4, 4, -4, 4, 0] } : { x: 0 }}
            transition={{ duration: 0.32, ease: 'easeInOut' }}
            onAnimationComplete={() => setShake(false)}
          >
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={isPending}
              onClick={onClose}
            >
              Cancel
            </Button>
            <Button type="submit" size="sm" disabled={isPending} aria-busy={isPending}>
              {isSaving ? (
                <>
                  <HugeiconsIcon
                    icon={Loading03Icon}
                    size={14}
                    strokeWidth={1.7}
                    className="animate-spin"
                    aria-hidden
                  />
                  Saving…
                </>
              ) : isEdit ? (
                'Save changes'
              ) : (
                'Create subscription'
              )}
            </Button>
          </motion.div>
        </>
      }
    >
      <FieldGroup ref={fieldsRef} className="gap-5 [&_[data-slot=field]]:gap-2">
        {serverError ? (
          <div role="alert">
            <VestryStatusPill
              tone="warning"
              icon={<HugeiconsIcon icon={Alert02Icon} size={12} strokeWidth={1.7} aria-hidden />}
            >
              {serverError}
            </VestryStatusPill>
          </div>
        ) : null}

        <div className="flex flex-col gap-4">
          <SubscriptionBrandMark
            name={name || 'Subscription'}
            sourceUrl={sourceUrl}
            iconSource={previewUsesStoredIcon ? editing.icon_source : undefined}
            iconUrl={previewUsesStoredIcon ? editing.icon_url : undefined}
            size="lg"
          />
          <FieldGroup className="gap-4">
            <Field data-invalid={fieldErrors.name ? 'true' : undefined}>
              <FieldLabel htmlFor="subscription-name" className={workspaceFormLabelClassName}>
                Name
              </FieldLabel>
              <Input
                id="subscription-name"
                value={name}
                onChange={(event) => {
                  setName(event.target.value)
                  clearFieldError('name')
                }}
                name="subscriptionName"
                autoComplete="off"
                placeholder="Netflix, Figma, AWS…"
                aria-required={true}
                aria-invalid={fieldErrors.name ? true : undefined}
                autoFocus
                className={cn(
                  workspaceAccountFormControlClassName,
                  fieldErrors.name ? INVALID_CONTROL_CLASS : undefined
                )}
              />
              <FormFieldError message={fieldErrors.name} />
            </Field>

            <Field data-invalid={fieldErrors.sourceUrl ? 'true' : undefined}>
              <FieldLabel htmlFor="subscription-source-url" className={workspaceFormLabelClassName}>
                Link
              </FieldLabel>
              <div className="relative">
                <HugeiconsIcon
                  icon={Link01Icon}
                  size={14}
                  strokeWidth={1.7}
                  aria-hidden
                  className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-zinc-400"
                />
                <Input
                  id="subscription-source-url"
                  value={sourceUrl}
                  onChange={(event) => {
                    setSourceUrl(event.target.value)
                    clearFieldError('sourceUrl')
                  }}
                  name="sourceUrl"
                  autoComplete="url"
                  placeholder="https://example.com"
                  aria-invalid={fieldErrors.sourceUrl ? true : undefined}
                  className={cn(
                    workspaceAccountFormControlClassName,
                    'pl-8',
                    fieldErrors.sourceUrl ? INVALID_CONTROL_CLASS : undefined
                  )}
                />
              </div>
              <FormFieldError message={fieldErrors.sourceUrl} />
            </Field>
          </FieldGroup>
        </div>

        <div className="grid grid-cols-[minmax(0,9rem)_minmax(0,1fr)] gap-4">
          <Field data-invalid={fieldErrors.currency ? 'true' : undefined}>
            <FieldLabel htmlFor="subscription-currency" className={workspaceFormLabelClassName}>
              Currency
            </FieldLabel>
            <CurrencyPicker
              id="subscription-currency"
              ariaLabel="Currency"
              variant="settings"
              contentAlign="start"
              contentClassName="!w-[var(--radix-popover-trigger-width)] min-w-0 rounded-xl"
              menuClassName="!max-h-56"
              currencyCodes={CURRENCIES}
              userCurrencyCodes={CURRENCIES}
              value={currency}
              ariaInvalid={Boolean(fieldErrors.currency)}
              onValueChange={(value) => {
                setCurrency(value)
                clearFieldError('currency')
              }}
              triggerClassName={cn(
                workspaceAccountFormSelectTriggerClassName,
                'min-w-0',
                fieldErrors.currency ? INVALID_CONTROL_CLASS : undefined
              )}
            />
            <FormFieldError message={fieldErrors.currency} />
          </Field>

          <Field data-invalid={fieldErrors.amount ? 'true' : undefined}>
            <FieldLabel htmlFor="subscription-amount" className={workspaceFormLabelClassName}>
              Amount
            </FieldLabel>
            <Input
              id="subscription-amount"
              type="text"
              inputMode="decimal"
              name="amount"
              autoComplete="off"
              value={amount}
              onChange={(event) => {
                setAmount(event.target.value.replace(/[^0-9.]/g, ''))
                clearFieldError('amount')
              }}
              placeholder="0.00"
              aria-required={true}
              aria-invalid={fieldErrors.amount ? true : undefined}
              className={cn(
                workspaceAccountFormControlClassName,
                'tabular-nums',
                fieldErrors.amount ? INVALID_CONTROL_CLASS : undefined
              )}
            />
            <FormFieldError message={fieldErrors.amount} />
          </Field>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <Field>
            <FieldLabel htmlFor="subscription-frequency" className={workspaceFormLabelClassName}>
              Frequency
            </FieldLabel>
            <VestrySelection
              id="subscription-frequency"
              ariaLabel="Frequency"
              value={frequency}
              options={[...FREQUENCIES]}
              onValueChange={(value) => setFrequency(value as SubscriptionFrequency)}
              triggerClassName={workspaceAccountFormSelectTriggerClassName}
            />
          </Field>

          <Field data-invalid={fieldErrors.subscriptionDate ? 'true' : undefined}>
            <FieldLabel htmlFor="subscription-date" className={workspaceFormLabelClassName}>
              Subscription date
            </FieldLabel>
            <Input
              id="subscription-date"
              type="date"
              name="subscriptionDate"
              value={subscriptionDate}
              onChange={(event) => {
                setSubscriptionDate(event.target.value)
                clearFieldError('subscriptionDate')
              }}
              aria-required={true}
              aria-invalid={fieldErrors.subscriptionDate ? true : undefined}
              className={cn(
                workspaceAccountFormControlClassName,
                'tabular-nums',
                fieldErrors.subscriptionDate ? INVALID_CONTROL_CLASS : undefined
              )}
            />
            <FormFieldError message={fieldErrors.subscriptionDate} />
          </Field>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <Field data-invalid={fieldErrors.account ? 'true' : undefined}>
            <FieldLabel htmlFor="subscription-account" className={workspaceFormLabelClassName}>
              Account
            </FieldLabel>
            <AccountIdentityPicker
              id="subscription-account"
              label="Account"
              value={effectiveAccountId}
              accounts={accounts}
              onValueChange={(value) => {
                setAccountId(value)
                clearFieldError('account')
              }}
              disabled={accounts.length === 0}
              ariaInvalid={Boolean(fieldErrors.account)}
              placeholder="Choose an account"
              emptyMessage="No expense accounts found."
              className={cn(
                workspaceAccountFormSelectTriggerClassName,
                fieldErrors.account ? INVALID_CONTROL_CLASS : undefined
              )}
              contentClassName="w-[var(--radix-popover-trigger-width)] min-w-0"
            />
            <FormFieldError message={fieldErrors.account} />
          </Field>

          <Field>
            <FieldLabel htmlFor="subscription-category" className={workspaceFormLabelClassName}>
              Category
            </FieldLabel>
            <CategoryPicker
              value={categoryId}
              categories={expenseCategories}
              onValueChange={setCategoryId}
              trigger={
                <Button
                  id="subscription-category"
                  type="button"
                  variant="outline"
                  // biome-ignore lint/a11y/useSemanticElements: category selection uses a button-triggered popover.
                  role="combobox"
                  aria-label="Category"
                  className={cn(
                    'w-full justify-between',
                    workspaceAccountFormSelectTriggerClassName
                  )}
                >
                  <span className="min-w-0 flex-1 truncate text-left">{selectedCategoryLabel}</span>
                  <HugeiconsIcon
                    icon={ArrowDown01Icon}
                    size={13}
                    strokeWidth={1.7}
                    className="shrink-0 text-zinc-400"
                    aria-hidden
                  />
                </Button>
              }
            />
          </Field>
        </div>

        <div className="flex items-center justify-between gap-4 py-1">
          <FieldLabel
            htmlFor="subscription-auto-post"
            className={cn(workspaceFormLabelClassName, 'cursor-pointer')}
          >
            Automatic posting
          </FieldLabel>
          <Switch id="subscription-auto-post" checked={autoPost} onCheckedChange={setAutoPost} />
        </div>
      </FieldGroup>
    </WorkspaceFormDialog>
  )
}
