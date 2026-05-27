import { useAccountsForType } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { Combobox } from '@/components/ui/Combobox'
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
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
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
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import currencyCodes from '@/shared/currency-codes.json'
import { Link2, Loader2 } from 'lucide-react'
import { type FormEvent, useEffect, useMemo, useState } from 'react'
import { SubscriptionBrandMark } from './SubscriptionBrandMark'
import { useCreateSubscription, useUpdateSubscription } from './api'

const FREQUENCIES = [
  { value: 'weekly', label: 'Weekly' },
  { value: 'monthly', label: 'Monthly' },
  { value: 'quarterly', label: 'Quarterly' },
  { value: 'yearly', label: 'Yearly' },
] as const

const CURRENCIES = currencyCodes as string[]
type SubscriptionFrequency = (typeof FREQUENCIES)[number]['value']

type FieldErrors = {
  name?: string
  sourceUrl?: string
  amount?: string
  account?: string
  billingAnchorDate?: string
}

function getTodayISO(): string {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
}

function normalizeFrequency(value: string | undefined): SubscriptionFrequency {
  return FREQUENCIES.some((frequency) => frequency.value === value)
    ? (value as SubscriptionFrequency)
    : 'monthly'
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

  const [name, setName] = useState(editing?.name ?? '')
  const [sourceUrl, setSourceUrl] = useState(editing?.source_url ?? '')
  const [amount, setAmount] = useState(editing?.amount ? String(editing.amount) : '')
  const [currency, setCurrency] = useState(editing?.currency ?? 'HKD')
  const [frequency, setFrequency] = useState<SubscriptionFrequency>(
    normalizeFrequency(editing?.frequency)
  )
  const [billingAnchorDate, setBillingAnchorDate] = useState(
    editing?.billing_anchor_date ?? getTodayISO()
  )
  const [accountId, setAccountId] = useState(editing?.account_id ?? '')
  const [autoPost, setAutoPost] = useState(editing?.auto_post ?? true)
  const [active, setActive] = useState(editing?.active ?? true)
  const [serverError, setServerError] = useState<string | null>(null)
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({})

  const { data: accountsData } = useAccountsForType('expense')
  const accounts = accountsData?.source_accounts ?? []

  const effectiveAccountId = accountId || accounts[0]?.id || ''

  const accountOptions = useMemo(
    () =>
      accounts.map((account) => ({
        value: account.id,
        label: `${account.name} (${account.currency_code === 'HKD' ? 'HK$' : account.currency_code})`,
        keywords: [account.name, account.currency_code],
      })),
    [accounts]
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
      setCurrency(editing?.currency ?? 'HKD')
      setFrequency(normalizeFrequency(editing?.frequency))
      setBillingAnchorDate(editing?.billing_anchor_date ?? getTodayISO())
      setAccountId(editing?.account_id ?? '')
      setAutoPost(editing?.auto_post ?? true)
      setActive(editing?.active ?? true)
      setServerError(null)
      setFieldErrors({})
    }
  }, [open, editing])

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
    if (!billingAnchorDate) nextErrors.billingAnchorDate = 'Billing anchor date is required.'

    if (Object.keys(nextErrors).length > 0) {
      setFieldErrors(nextErrors)
      return
    }
    setFieldErrors({})

    try {
      if (isEdit && editing) {
        await updateSubscription.mutateAsync({
          id: editing.id,
          name,
          source_url: normalizedSourceUrl,
          amount: Number.parseFloat(amount),
          currency,
          frequency,
          billing_anchor_date: billingAnchorDate,
          account_id: effectiveAccountId,
          auto_post: autoPost,
          active,
        })
      } else {
        await createSubscription.mutateAsync({
          name,
          source_url: normalizedSourceUrl,
          amount: Number.parseFloat(amount),
          currency,
          frequency,
          billing_anchor_date: billingAnchorDate,
          account_id: effectiveAccountId,
          auto_post: autoPost,
          active,
        })
      }

      onSuccess?.()
      onClose()
    } catch {
      setServerError('Failed to save subscription. Please try again.')
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(isOpen) => {
        if (!isOpen) onClose()
      }}
    >
      <DialogContent className="max-h-[92vh] max-w-3xl overflow-y-auto border-0 shadow-xl sm:max-w-3xl">
        <DialogHeader className="flex flex-col gap-1.5 text-left">
          <DialogTitle>{isEdit ? 'Edit subscription' : 'Create subscription'}</DialogTitle>
          <DialogDescription>
            Configure the service identity, billing cadence, and optional automatic posting.
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="flex flex-col gap-6">
          <FieldGroup>
            {serverError ? (
              <Alert variant="destructive">
                <AlertTitle>Unable to save</AlertTitle>
                <AlertDescription>{serverError}</AlertDescription>
              </Alert>
            ) : null}

            <div className="rounded-lg border border-zinc-200/70 bg-zinc-50/70 p-3">
              <div className="grid gap-4 md:grid-cols-[72px_minmax(0,1fr)]">
                <div className="flex items-start justify-center md:pt-6">
                  <SubscriptionBrandMark
                    name={name || 'Subscription'}
                    sourceUrl={sourceUrl}
                    iconKey={previewUsesStoredIcon ? editing.icon_key : undefined}
                    iconUrl={previewUsesStoredIcon ? editing.icon_url : undefined}
                    size="lg"
                  />
                </div>
                <div className="grid gap-4">
                  <Field data-invalid={fieldErrors.name ? 'true' : undefined}>
                    <FieldLabel htmlFor="subscription-name">
                      Name <span className="text-destructive">*</span>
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
                      />
                      <FieldError>{fieldErrors.name}</FieldError>
                    </FieldContent>
                  </Field>

                  <Field data-invalid={fieldErrors.sourceUrl ? 'true' : undefined}>
                    <FieldLabel htmlFor="subscription-source-url">Link</FieldLabel>
                    <FieldContent>
                      <div className="relative">
                        <Link2
                          aria-hidden="true"
                          className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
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
                          className="pl-9"
                        />
                      </div>
                      <div className="min-h-4 text-[11px] text-muted-foreground">
                        {sourceUrl.trim()
                          ? (getUrlHost(sourceUrl) ?? 'URL will be validated before saving.')
                          : 'Any service link can provide a favicon; App Store links can resolve the app artwork.'}
                      </div>
                      <FieldError>{fieldErrors.sourceUrl}</FieldError>
                    </FieldContent>
                  </Field>
                </div>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-5 md:grid-cols-[minmax(0,140px)_1fr]">
              <Field>
                <FieldLabel htmlFor="subscription-currency">Currency</FieldLabel>
                <FieldContent>
                  <Select value={currency} onValueChange={setCurrency}>
                    <SelectTrigger id="subscription-currency" className="w-full">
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
                <FieldLabel htmlFor="subscription-amount">
                  Amount <span className="text-destructive">*</span>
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
                    className="tabular-nums"
                  />
                  <FieldError>{fieldErrors.amount}</FieldError>
                </FieldContent>
              </Field>
            </div>

            <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
              <Field>
                <FieldLabel htmlFor="subscription-frequency">Frequency</FieldLabel>
                <FieldContent>
                  <Select
                    value={frequency}
                    onValueChange={(value) => setFrequency(normalizeFrequency(value))}
                  >
                    <SelectTrigger id="subscription-frequency" className="w-full">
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

              <Field data-invalid={fieldErrors.billingAnchorDate ? 'true' : undefined}>
                <FieldLabel htmlFor="subscription-billing-anchor-date">
                  Billing anchor date <span className="text-destructive">*</span>
                </FieldLabel>
                <FieldContent>
                  <Input
                    id="subscription-billing-anchor-date"
                    type="date"
                    name="billingAnchorDate"
                    value={billingAnchorDate}
                    onChange={(event) => {
                      setBillingAnchorDate(event.target.value)
                      clearFieldError('billingAnchorDate')
                    }}
                    required
                    aria-required={true}
                    aria-invalid={fieldErrors.billingAnchorDate ? true : undefined}
                    className="tabular-nums"
                  />
                  <FieldError>{fieldErrors.billingAnchorDate}</FieldError>
                </FieldContent>
              </Field>
            </div>

            <Field data-invalid={fieldErrors.account ? 'true' : undefined}>
              <FieldLabel htmlFor="subscription-account">
                Account <span className="text-destructive">*</span>
              </FieldLabel>
              <FieldContent>
                <Combobox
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
                  triggerClassName={fieldErrors.account ? 'border-destructive' : undefined}
                />
                <FieldError>{fieldErrors.account}</FieldError>
              </FieldContent>
            </Field>

            <Separator />

            <FieldSet>
              <FieldLegend variant="label">Behavior</FieldLegend>
              <div className="flex flex-col gap-4 sm:flex-row sm:flex-wrap sm:gap-8">
                <Field orientation="horizontal" className="w-fit">
                  <Switch
                    id="subscription-auto-post"
                    checked={autoPost}
                    onCheckedChange={setAutoPost}
                  />
                  <FieldLabel
                    htmlFor="subscription-auto-post"
                    className="cursor-pointer font-normal"
                  >
                    Auto post
                  </FieldLabel>
                </Field>
                {isEdit ? (
                  <Field orientation="horizontal" className="w-fit">
                    <Switch id="subscription-active" checked={active} onCheckedChange={setActive} />
                    <FieldLabel
                      htmlFor="subscription-active"
                      className="cursor-pointer font-normal"
                    >
                      Active
                    </FieldLabel>
                  </Field>
                ) : null}
              </div>
            </FieldSet>
          </FieldGroup>

          <DialogFooter className="flex w-full flex-row justify-end gap-3 sm:space-x-0">
            <Button type="button" variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={isPending} aria-busy={isPending}>
              {isPending ? (
                <>
                  <Loader2 data-icon="inline-start" className="animate-spin" />
                  Saving…
                </>
              ) : isEdit ? (
                'Save changes'
              ) : (
                'Create subscription'
              )}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
