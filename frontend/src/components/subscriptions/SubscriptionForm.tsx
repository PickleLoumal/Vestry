import { useAccountsForType } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { DialogClose } from '@/components/ui/dialog'
import {
  Field,
  FieldContent,
  FieldError,
  FieldGroup,
  FieldLabel,
  FieldLegend,
  FieldSet,
} from '@/components/ui/field'
import { Separator } from '@/components/ui/separator'
import { Switch } from '@/components/ui/switch'
import { VestrySearchableSelection } from '@/components/ui/vestry-selection-menu'
import {
  WorkspaceFormDialog,
  workspaceFormControlClassName,
  workspaceFormHelperClassName,
  workspaceFormLabelClassName,
} from '@/components/ui/workspace-form-dialog'
import { useCategories } from '@/features/categories/hooks'
import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { cn } from '@/lib/utils'
import type {
  SubscriptionCreateRequestSchedule,
  SubscriptionResponse,
} from '@/shared/api/generated/model'
import currencyCodes from '@/shared/currency-codes.json'
import { Link01Icon, Loading03Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type FormEvent, useEffect, useMemo, useState } from 'react'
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
const NO_CATEGORY_VALUE = '__none__'
type SubscriptionFrequency = (typeof FREQUENCIES)[number]['value']

type FieldErrors = {
  name?: string
  sourceUrl?: string
  amount?: string
  account?: string
  effectiveFrom?: string
  schedule?: string
}

function normalizeFrequency(value: string | undefined): SubscriptionFrequency {
  return FREQUENCIES.some((frequency) => frequency.value === value)
    ? (value as SubscriptionFrequency)
    : 'monthly'
}

function localDateParts(dateKey: string): { day: number; month: number; weekday: number } {
  const [year, month, day] = dateKey.split('-').map(Number)
  const local = new Date(year, (month ?? 1) - 1, day ?? 1)
  return { day: day ?? 1, month: month ?? 1, weekday: (local.getDay() + 6) % 7 }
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

function getUrlHost(value: string): string | null {
  try {
    return new URL(value).hostname.replace(/^www\./, '')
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
  const initialDate = todayISO(timezone)
  const initialDateParts = localDateParts(initialDate)
  const [frequency, setFrequency] = useState<SubscriptionFrequency>(
    normalizeFrequency(editing?.schedule.frequency)
  )
  const [effectiveFrom, setEffectiveFrom] = useState(initialDate)
  const [dayMode, setDayMode] = useState<'day_of_month' | 'end_of_month'>(
    editing?.schedule.day_mode ?? 'day_of_month'
  )
  const [dayOfMonth, setDayOfMonth] = useState(
    editing?.schedule.day_of_month ?? initialDateParts.day
  )
  const [weekday, setWeekday] = useState(editing?.schedule.weekday ?? initialDateParts.weekday)
  const [monthOfYear, setMonthOfYear] = useState(
    editing?.schedule.month_of_year ?? initialDateParts.month
  )
  const [quarterPhaseMonth, setQuarterPhaseMonth] = useState(
    editing?.schedule.quarter_phase_month ?? ((initialDateParts.month - 1) % 3) + 1
  )
  const [accountId, setAccountId] = useState(editing?.account_id ?? '')
  const [categoryId, setCategoryId] = useState(editing?.category_id ?? '')
  const [autoPost, setAutoPost] = useState(editing?.auto_post ?? true)
  const [serverError, setServerError] = useState<string | null>(null)
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({})

  const { data: accountsData } = useAccountsForType('expense')
  const accounts = accountsData?.source_accounts ?? []
  const { data: categoriesData } = useCategories()

  const effectiveAccountId = accountId || accounts[0]?.id || ''

  const accountOptions = useMemo(
    () =>
      accounts.map((account) => ({
        value: account.id,
        label: `${account.name} (${account.currency_code})`,
        keywords: [account.name, account.currency_code],
      })),
    [accounts]
  )
  const categoryOptions = useMemo(
    () => [
      { value: NO_CATEGORY_VALUE, label: 'No category' },
      ...(categoriesData?.items ?? [])
        .filter((category) => category.type === 'expense' && category.is_leaf)
        .map((category) => ({
          value: category.id,
          label: category.full_path || category.name,
          keywords: [category.name, category.full_path],
        })),
    ],
    [categoriesData?.items]
  )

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
      const nextDate = todayISO(timezone)
      const nextParts = localDateParts(nextDate)
      setFrequency(normalizeFrequency(editing?.schedule.frequency))
      setEffectiveFrom(nextDate)
      setDayMode(editing?.schedule.day_mode ?? 'day_of_month')
      setDayOfMonth(editing?.schedule.day_of_month ?? nextParts.day)
      setWeekday(editing?.schedule.weekday ?? nextParts.weekday)
      setMonthOfYear(editing?.schedule.month_of_year ?? nextParts.month)
      setQuarterPhaseMonth(editing?.schedule.quarter_phase_month ?? ((nextParts.month - 1) % 3) + 1)
      setAccountId(editing?.account_id ?? '')
      setCategoryId(editing?.category_id ?? '')
      setAutoPost(editing?.auto_post ?? true)
      setServerError(null)
      setFieldErrors({})
    }
  }, [open, editing, reportingCurrency, timezone])

  const createSubscription = useCreateSubscription()
  const updateSubscription = useUpdateSubscription()
  const isPending = createSubscription.isPending || updateSubscription.isPending
  const previewUsesStoredIcon =
    editing != null && name === editing.name && sourceUrl === (editing.source_url ?? '')

  const clearFieldError = (key: keyof FieldErrors) => {
    setFieldErrors((prev) => {
      const next = { ...prev }
      delete next[key]
      return next
    })
  }

  const buildSchedule = (): SubscriptionCreateRequestSchedule => {
    const base = { effective_from: effectiveFrom, timezone }
    if (frequency === 'weekly') return { ...base, frequency, weekday }
    const dayRule =
      dayMode === 'end_of_month'
        ? { day_mode: dayMode }
        : { day_mode: dayMode, day_of_month: dayOfMonth }
    if (frequency === 'quarterly') {
      return { ...base, ...dayRule, frequency, quarter_phase_month: quarterPhaseMonth }
    }
    if (frequency === 'yearly') {
      return { ...base, ...dayRule, frequency, month_of_year: monthOfYear }
    }
    return { ...base, ...dayRule, frequency }
  }

  const scheduleRuleChanged = (schedule: SubscriptionCreateRequestSchedule): boolean => {
    if (!editing || schedule.frequency !== editing.schedule.frequency) return true
    return (
      ('weekday' in schedule ? schedule.weekday : undefined) !== editing.schedule.weekday ||
      ('day_mode' in schedule ? schedule.day_mode : undefined) !== editing.schedule.day_mode ||
      ('day_of_month' in schedule ? schedule.day_of_month : undefined) !==
        editing.schedule.day_of_month ||
      ('month_of_year' in schedule ? schedule.month_of_year : undefined) !==
        editing.schedule.month_of_year ||
      ('quarter_phase_month' in schedule ? schedule.quarter_phase_month : undefined) !==
        editing.schedule.quarter_phase_month
    )
  }

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    setServerError(null)

    const nextErrors: FieldErrors = {}
    const normalizedSourceUrl = sourceUrl.trim() ? normalizeOptionalUrl(sourceUrl) : null
    if (!name.trim()) nextErrors.name = 'Name is required.'
    if (sourceUrl.trim() && !normalizedSourceUrl) {
      nextErrors.sourceUrl = 'Enter a valid URL, including https://.'
    }
    if (!amount.trim()) nextErrors.amount = 'Amount is required.'
    if (!effectiveAccountId) nextErrors.account = 'Select an expense account.'
    if (!effectiveFrom) nextErrors.effectiveFrom = 'Effective date is required.'
    if (dayMode === 'day_of_month' && (dayOfMonth < 1 || dayOfMonth > 31)) {
      nextErrors.schedule = 'Billing day must be between 1 and 31.'
    }

    if (Object.keys(nextErrors).length > 0) {
      setFieldErrors(nextErrors)
      return
    }
    setFieldErrors({})

    try {
      const schedule = buildSchedule()
      if (isEdit && editing) {
        await updateSubscription.mutateAsync({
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
        })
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
    } catch {
      setServerError('Failed to save subscription. Please try again.')
    }
  }

  return (
    <WorkspaceFormDialog
      open={open}
      onOpenChange={(isOpen) => {
        if (!isOpen) onClose()
      }}
      title={isEdit ? 'Edit subscription' : 'Create subscription'}
      description="Configure the service identity, billing cadence, and optional automatic posting."
      maxWidthClassName="max-w-[640px]"
      onSubmit={handleSubmit}
      dismissDisabled={isPending}
      footer={
        <>
          <DialogClose asChild>
            <Button type="button" variant="ghost" disabled={isPending}>
              Cancel
            </Button>
          </DialogClose>
          <Button type="submit" disabled={isPending} aria-busy={isPending}>
            {isPending ? (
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
        </>
      }
    >
      <FieldGroup className="gap-5">
        {serverError ? (
          <Alert variant="destructive">
            <AlertTitle>Unable to save</AlertTitle>
            <AlertDescription>{serverError}</AlertDescription>
          </Alert>
        ) : null}

        <div className="rounded-xl bg-zinc-50/80 p-4 ring-1 ring-zinc-200/70">
          <div className="grid gap-4 md:grid-cols-[56px_minmax(0,1fr)]">
            <div className="flex items-start justify-center md:pt-6">
              <SubscriptionBrandMark
                name={name || 'Subscription'}
                sourceUrl={sourceUrl}
                iconSource={previewUsesStoredIcon ? editing.icon_source : undefined}
                iconUrl={previewUsesStoredIcon ? editing.icon_url : undefined}
                size="lg"
              />
            </div>
            <div className="grid gap-4">
              <Field data-invalid={fieldErrors.name ? 'true' : undefined}>
                <FieldLabel htmlFor="subscription-name" className={workspaceFormLabelClassName}>
                  Name <span className="text-red-500">*</span>
                </FieldLabel>
                <FieldContent>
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
                    required
                    aria-required={true}
                    aria-invalid={fieldErrors.name ? true : undefined}
                    autoFocus
                    className={workspaceFormControlClassName}
                  />
                  <FieldError>{fieldErrors.name}</FieldError>
                </FieldContent>
              </Field>

              <Field data-invalid={fieldErrors.sourceUrl ? 'true' : undefined}>
                <FieldLabel
                  htmlFor="subscription-source-url"
                  className={workspaceFormLabelClassName}
                >
                  Link
                </FieldLabel>
                <FieldContent>
                  <div className="relative">
                    <HugeiconsIcon
                      icon={Link01Icon}
                      size={14}
                      strokeWidth={1.7}
                      aria-hidden
                      className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-zinc-400"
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
                      placeholder="https://example.com or https://apps.apple.com/…"
                      aria-invalid={fieldErrors.sourceUrl ? true : undefined}
                      className={cn(workspaceFormControlClassName, 'pl-9')}
                    />
                  </div>
                  <div className={cn('min-h-4', workspaceFormHelperClassName)}>
                    {sourceUrl.trim()
                      ? (getUrlHost(sourceUrl) ?? 'URL will be validated before saving.')
                      : 'Known services use curated app icons; service links fill in unknown brands.'}
                  </div>
                  <FieldError>{fieldErrors.sourceUrl}</FieldError>
                </FieldContent>
              </Field>
            </div>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-[minmax(0,140px)_1fr]">
          <Field>
            <FieldLabel htmlFor="subscription-currency" className={workspaceFormLabelClassName}>
              Currency
            </FieldLabel>
            <FieldContent>
              <Select value={currency} onValueChange={setCurrency}>
                <SelectTrigger
                  id="subscription-currency"
                  className={cn('w-full', workspaceFormControlClassName)}
                >
                  <SelectValue placeholder="Currency" />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    {CURRENCIES.map((item) => (
                      <SelectItem key={item} value={item}>
                        {item}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </FieldContent>
          </Field>

          <Field data-invalid={fieldErrors.amount ? 'true' : undefined}>
            <FieldLabel htmlFor="subscription-amount" className={workspaceFormLabelClassName}>
              Amount <span className="text-red-500">*</span>
            </FieldLabel>
            <FieldContent>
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
                required
                aria-required={true}
                aria-invalid={fieldErrors.amount ? true : undefined}
                className={cn(workspaceFormControlClassName, 'tabular-nums')}
              />
              <FieldError>{fieldErrors.amount}</FieldError>
            </FieldContent>
          </Field>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <Field>
            <FieldLabel htmlFor="subscription-frequency" className={workspaceFormLabelClassName}>
              Frequency
            </FieldLabel>
            <FieldContent>
              <Select
                value={frequency}
                onValueChange={(value) => setFrequency(normalizeFrequency(value))}
              >
                <SelectTrigger
                  id="subscription-frequency"
                  className={cn('w-full', workspaceFormControlClassName)}
                >
                  <SelectValue placeholder="Select frequency" />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    {FREQUENCIES.map((item) => (
                      <SelectItem key={item.value} value={item.value}>
                        {item.label}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </FieldContent>
          </Field>

          <Field data-invalid={fieldErrors.effectiveFrom ? 'true' : undefined}>
            <FieldLabel
              htmlFor="subscription-effective-from"
              className={workspaceFormLabelClassName}
            >
              Rule effective from <span className="text-red-500">*</span>
            </FieldLabel>
            <FieldContent>
              <Input
                id="subscription-effective-from"
                type="date"
                name="effectiveFrom"
                value={effectiveFrom}
                min={isEdit ? todayISO(timezone) : undefined}
                onChange={(event) => {
                  setEffectiveFrom(event.target.value)
                  clearFieldError('effectiveFrom')
                }}
                required
                aria-required={true}
                aria-invalid={fieldErrors.effectiveFrom ? true : undefined}
                className={cn(workspaceFormControlClassName, 'tabular-nums')}
              />
              <FieldError>{fieldErrors.effectiveFrom}</FieldError>
            </FieldContent>
          </Field>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {frequency === 'weekly' ? (
            <Field>
              <FieldLabel htmlFor="subscription-weekday" className={workspaceFormLabelClassName}>
                Billing weekday
              </FieldLabel>
              <FieldContent>
                <Select
                  value={String(weekday)}
                  onValueChange={(value) => setWeekday(Number(value))}
                >
                  <SelectTrigger
                    id="subscription-weekday"
                    className={workspaceFormControlClassName}
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {[
                      'Monday',
                      'Tuesday',
                      'Wednesday',
                      'Thursday',
                      'Friday',
                      'Saturday',
                      'Sunday',
                    ].map((label, index) => (
                      <SelectItem key={label} value={String(index)}>
                        {label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </FieldContent>
            </Field>
          ) : (
            <>
              <Field>
                <FieldLabel htmlFor="subscription-day-mode" className={workspaceFormLabelClassName}>
                  Billing day rule
                </FieldLabel>
                <FieldContent>
                  <Select
                    value={dayMode}
                    onValueChange={(value) => setDayMode(value as 'day_of_month' | 'end_of_month')}
                  >
                    <SelectTrigger
                      id="subscription-day-mode"
                      className={workspaceFormControlClassName}
                    >
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="day_of_month">Specific day</SelectItem>
                      <SelectItem value="end_of_month">End of month</SelectItem>
                    </SelectContent>
                  </Select>
                </FieldContent>
              </Field>
              {dayMode === 'day_of_month' ? (
                <Field data-invalid={fieldErrors.schedule ? 'true' : undefined}>
                  <FieldLabel
                    htmlFor="subscription-day-of-month"
                    className={workspaceFormLabelClassName}
                  >
                    Day of month
                  </FieldLabel>
                  <FieldContent>
                    <Input
                      id="subscription-day-of-month"
                      type="number"
                      min={1}
                      max={31}
                      value={dayOfMonth}
                      onChange={(event) => {
                        setDayOfMonth(Number(event.target.value))
                        clearFieldError('schedule')
                      }}
                      className={cn(workspaceFormControlClassName, 'tabular-nums')}
                    />
                    <FieldError>{fieldErrors.schedule}</FieldError>
                  </FieldContent>
                </Field>
              ) : null}
            </>
          )}

          {frequency === 'quarterly' ? (
            <Field>
              <FieldLabel
                htmlFor="subscription-quarter-phase"
                className={workspaceFormLabelClassName}
              >
                Month in quarter
              </FieldLabel>
              <FieldContent>
                <Select
                  value={String(quarterPhaseMonth)}
                  onValueChange={(value) => setQuarterPhaseMonth(Number(value))}
                >
                  <SelectTrigger
                    id="subscription-quarter-phase"
                    className={workspaceFormControlClassName}
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="1">First month</SelectItem>
                    <SelectItem value="2">Second month</SelectItem>
                    <SelectItem value="3">Third month</SelectItem>
                  </SelectContent>
                </Select>
              </FieldContent>
            </Field>
          ) : null}

          {frequency === 'yearly' ? (
            <Field>
              <FieldLabel
                htmlFor="subscription-month-of-year"
                className={workspaceFormLabelClassName}
              >
                Billing month
              </FieldLabel>
              <FieldContent>
                <Select
                  value={String(monthOfYear)}
                  onValueChange={(value) => setMonthOfYear(Number(value))}
                >
                  <SelectTrigger
                    id="subscription-month-of-year"
                    className={workspaceFormControlClassName}
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {Array.from({ length: 12 }, (_, index) => (
                      <SelectItem key={index + 1} value={String(index + 1)}>
                        {new Intl.DateTimeFormat('en', { month: 'long' }).format(
                          new Date(2026, index, 1)
                        )}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </FieldContent>
            </Field>
          ) : null}
        </div>

        <Field data-invalid={fieldErrors.account ? 'true' : undefined}>
          <FieldLabel htmlFor="subscription-account" className={workspaceFormLabelClassName}>
            Account <span className="text-red-500">*</span>
          </FieldLabel>
          <FieldContent>
            <VestrySearchableSelection
              id="subscription-account"
              value={effectiveAccountId || undefined}
              onValueChange={(value) => {
                setAccountId(value)
                clearFieldError('account')
              }}
              options={accountOptions}
              disabled={accountOptions.length === 0}
              placeholder="Select account"
              searchPlaceholder="Search accounts"
              emptyText="No account found"
              triggerClassName={cn(
                workspaceFormControlClassName,
                fieldErrors.account ? 'border-destructive' : undefined
              )}
            />
            <FieldError>{fieldErrors.account}</FieldError>
          </FieldContent>
        </Field>

        <Field>
          <FieldLabel htmlFor="subscription-category" className={workspaceFormLabelClassName}>
            Category
          </FieldLabel>
          <FieldContent>
            <VestrySearchableSelection
              id="subscription-category"
              value={categoryId || NO_CATEGORY_VALUE}
              onValueChange={(value) => setCategoryId(value === NO_CATEGORY_VALUE ? '' : value)}
              options={categoryOptions}
              placeholder="Select category"
              searchPlaceholder="Search categories"
              emptyText="No expense category found"
              triggerClassName={workspaceFormControlClassName}
            />
          </FieldContent>
        </Field>

        <Separator className="bg-zinc-100" />

        <FieldSet>
          <FieldLegend variant="label" className={workspaceFormLabelClassName}>
            Behavior
          </FieldLegend>
          <div className="flex flex-col gap-4 sm:flex-row sm:flex-wrap sm:gap-8">
            <Field orientation="horizontal" className="w-fit">
              <Switch
                id="subscription-auto-post"
                checked={autoPost}
                onCheckedChange={setAutoPost}
              />
              <FieldLabel
                htmlFor="subscription-auto-post"
                className={cn(workspaceFormLabelClassName, 'cursor-pointer')}
              >
                Auto post
              </FieldLabel>
            </Field>
          </div>
        </FieldSet>
      </FieldGroup>
    </WorkspaceFormDialog>
  )
}
