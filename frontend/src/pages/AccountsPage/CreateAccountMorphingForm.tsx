import { AccountCardArtPicker, AccountCardDesignControl } from '@/components/accounts/AccountCardArtPicker'
import { AccountCardColorPicker } from '@/components/accounts/AccountCardColorPicker'
import { AccountCardInteractive } from '@/components/accounts/AccountCardInteractive'
import { AccountLabelWithLast4 } from '@/components/accounts/AccountLabelWithLast4'
import { AccountNetworkMark } from '@/components/accounts/AccountNetworkMark'
import { AccountVestrySelectionOption } from '@/components/accounts/AccountVestrySelectionOption'
import { type AccountCardColor, useAccountCardColor } from '@/components/accounts/accountCardColor'
import {
  ACCOUNT_DEBT_CLASS_OPTIONS,
  ACCOUNT_LIQUIDITY_CLASS_OPTIONS,
  type AccountDebtClass,
  type AccountLiquidityClass,
} from '@/components/accounts/accountClassification'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { ArrowDown01Icon, ArrowLeft01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import { ElasticSwitch } from '@/components/ui/elastic-switch'
import { Label } from '@/components/ui/label'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySearchableSelection,
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import {
  workspaceAccountFormControlClassName,
  workspaceAccountFormSelectTriggerClassName,
  workspaceFormLabelClassName,
} from '@/components/ui/workspace-form-dialog'
import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { cn } from '@/lib/utils'
import type { AccountCreateRequest, AccountResponse } from '@/shared/api'
import currencyCodes from '@/shared/currency-codes.json'
import {
  currencyAmountInputToWire,
  currencyInputStep,
  currencyMinorUnits,
  formatCurrencyAmountForWire,
} from '@/shared/currencyMoney'
import { CheckmarkCircle02Icon, LockIcon, WalletCardsIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { MotionConfig, motion, useReducedMotion } from 'framer-motion'
import {
  type FormEvent,
  type ReactNode,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'

import { normalizeOpeningBalanceForAccountType } from './accountSemantics'

const EASE = [0.22, 1, 0.36, 1] as const
const EASE_ICON = [0.2, 0, 0, 1] as const
const CURRENCIES = currencyCodes as string[]

export type CreateAccountKind = 'asset' | 'liability' | 'credit_card'
export type CreateAccountCardNetwork =
  | 'generic'
  | 'visa'
  | 'mastercard'
  | 'amex'
  | 'unionpay'
  | 'jcb'

const ACCOUNT_KIND_OPTIONS = [
  { value: 'asset', label: 'Assets' },
  { value: 'liability', label: 'Liability' },
  { value: 'credit_card', label: 'Credit card' },
] as const

const CARD_NETWORK_OPTIONS = [
  { value: 'generic', label: 'Default' },
  { value: 'visa', label: 'Visa' },
  { value: 'mastercard', label: 'Mastercard' },
  { value: 'amex', label: 'Amex' },
  { value: 'unionpay', label: 'UnionPay' },
  { value: 'jcb', label: 'JCB' },
] as const

const AUTOPAY_MODE_OPTIONS = [
  { value: 'off', label: 'Off' },
  { value: 'minimum_due', label: 'Minimum due' },
  { value: 'statement_balance', label: 'Statement balance' },
  { value: 'full_balance', label: 'Full balance' },
] as const

const MINIMUM_PAYMENT_RULE_OPTIONS = [
  { value: 'issuer_default', label: 'Full statement balance fallback' },
  { value: 'fixed_amount', label: 'Fixed amount' },
] as const

type MinimumPaymentRule = 'issuer_default' | 'fixed_amount'
type CreditCardProfilePayload = NonNullable<AccountCreateRequest['credit_card']> & {
  default_funding_account_id?: string
}
type SeedStatementPayload = {
  statement_balance: number
  closing_date: string
  due_date: string
  minimum_due: number
}

export interface CreateAccountMorphingSubmitData {
  name: string
  accountType: CreateAccountKind
  currencyCode: string
  openingBalance?: number
  openingBalanceAsOf?: string
  includeNetWorth?: boolean
  liquidityClass?: AccountLiquidityClass | null
  debtClass?: AccountDebtClass | null
  notes?: string
  cardNetwork: CreateAccountCardNetwork
  cardLast4?: string | null
  cardColor?: AccountCardColor
  cardArtId?: string | null
  creditCard?: CreditCardProfilePayload
  seedStatement?: SeedStatementPayload
}

interface CreateAccountMorphingFormProps {
  accounts: AccountResponse[]
  existingAccountId?: string
  onSubmit: (data: CreateAccountMorphingSubmitData) => void | Promise<void>
  initialData?: Partial<CreateAccountMorphingSubmitData>
  onCancel?: () => void
}

export interface CreateAccountMorphingFormSurfaceProps extends CreateAccountMorphingFormProps {
  reservedAccountNames?: string[]
  reportingCurrency: string | null
  timezone: string
  onSubmitAndAddAnother?: (data: CreateAccountMorphingSubmitData) => void | Promise<void>
  onSkip?: () => void | Promise<void>
  navigationVariant?: 'dialog' | 'onboarding'
}

const MORPH_INPUT = cn(workspaceAccountFormControlClassName, 'w-full')
const MORPH_SELECT_TRIGGER = cn(workspaceAccountFormSelectTriggerClassName, 'w-full')

function parseOptionalNumber(value: string): number | undefined {
  if (!value.trim()) return undefined
  const parsed = Number.parseFloat(value)
  return Number.isFinite(parsed) ? parsed : undefined
}

function parseMoney(value: string, currency: string): number | undefined {
  if (!value.trim()) return undefined
  const wire = currencyAmountInputToWire(value, currency)
  return wire === null ? undefined : Number(wire)
}

function formatGroupedAmountInput(rawValue: string): string {
  const normalized = rawValue.replaceAll(',', '').replace(/[^\d.-]/g, '')
  if (!normalized) return ''

  const negative = normalized.startsWith('-')
  const unsigned = normalized.replaceAll('-', '')
  const [rawInteger = '', ...fractionParts] = unsigned.split('.')
  const integer = rawInteger.replace(/^0+(?=\d)/, '') || '0'
  const groupedInteger = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  const sign = negative ? '-' : ''
  if (!unsigned.includes('.')) return `${sign}${groupedInteger}`
  return `${sign}${groupedInteger}.${fractionParts.join('')}`
}

function formatInitialCurrencyAmount(amount: number | string, currency: string): string {
  return typeof amount === 'number' ? formatCurrencyAmountForWire(amount, currency) : amount
}

function moneyPrecisionMessage(field: string, currency: string): string {
  return `${field} must use at most ${currencyMinorUnits(currency)} decimal places for ${currency}.`
}

function StepField({
  label,
  htmlFor,
  error,
  children,
  className,
}: {
  label: string
  htmlFor?: string
  error?: string | null
  children: ReactNode
  className?: string
}) {
  return (
    <div className={cn('flex flex-col gap-1.5', className)}>
      <Label htmlFor={htmlFor} className={workspaceFormLabelClassName}>
        {label}
      </Label>
      {children}
      {error ? (
        <motion.p
          role="alert"
          className="text-xs text-destructive"
          initial={{ opacity: 0, y: -4 }}
          animate={{ opacity: 1, y: 0 }}
        >
          {error}
        </motion.p>
      ) : null}
    </div>
  )
}

function SummaryRow({
  label,
  children,
  emphasized = false,
}: {
  label: string
  children: ReactNode
  emphasized?: boolean
}) {
  return (
    <div
      className={cn(
        'flex justify-between gap-4 py-[0.4375rem] text-[0.8125rem] [&+&]:border-t',
        emphasized && 'font-semibold'
      )}
    >
      <dt className={emphasized ? 'text-foreground' : 'text-muted-foreground'}>{label}</dt>
      <dd className="min-w-0 text-right font-medium text-foreground">{children}</dd>
    </div>
  )
}

function StepChild({
  i,
  cascade,
  className,
  children,
}: {
  i: number
  cascade: { animate: boolean; dir: number; reduced: boolean | null }
  className?: string
  children: ReactNode
}) {
  if (!cascade.animate || cascade.reduced) {
    return <div className={className}>{children}</div>
  }

  return (
    <motion.div
      className={className}
      initial={{ opacity: 0, x: cascade.dir * 16, filter: 'blur(3px)' }}
      animate={{ opacity: 1, x: 0, filter: 'blur(0px)' }}
      transition={{ duration: 0.38, ease: EASE, delay: i * 0.04 }}
    >
      {children}
    </motion.div>
  )
}

export function CreateAccountMorphingForm(props: CreateAccountMorphingFormProps) {
  const { currency: reportingCurrency } = useReportingCurrency()
  const timezone = useProfileTimezone()
  return (
    <CreateAccountMorphingFormSurface
      {...props}
      reportingCurrency={reportingCurrency}
      timezone={timezone}
    />
  )
}

// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: This is the existing three-step Add account form state machine, exposed without its dialog shell for onboarding reuse.
export function CreateAccountMorphingFormSurface({
  accounts,
  existingAccountId,
  reservedAccountNames = [],
  onSubmit,
  reportingCurrency,
  timezone,
  initialData,
  onCancel,
  onSubmitAndAddAnother,
  onSkip,
  navigationVariant = 'dialog',
}: CreateAccountMorphingFormSurfaceProps) {
  const reducedMotion = useReducedMotion()
  const [step, setStep] = useState(0)
  const [leaving, setLeaving] = useState<{ step: number; dir: number } | null>(null)
  const [direction, setDirection] = useState(1)
  const [animate, setAnimate] = useState(false)
  const [bodyHeight, setBodyHeight] = useState<number | null>(null)
  const [maxStep, setMaxStep] = useState(0)
  const [status, setStatus] = useState<'idle' | 'processing'>('idle')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [shake, setShake] = useState(false)

  const [cardColor, setCardColor] = useState<AccountCardColor>(initialData?.cardColor ?? 'blue')
  const [cardArtId, setCardArtId] = useState<string | null>(initialData?.cardArtId ?? null)
  const [cardExpanded, setCardExpanded] = useState(false)
  const previewId = useId()
  const [savedCardColor, setSavedCardColor] = useAccountCardColor(existingAccountId ?? previewId)
  const [name, setName] = useState(initialData?.name ?? '')
  const [accountKind, setAccountKind] = useState<CreateAccountKind>(
    initialData?.accountType ?? 'asset'
  )
  const [currencyCode, setCurrencyCode] = useState(
    initialData?.currencyCode ?? reportingCurrency ?? ''
  )
  const [liquidityClass, setLiquidityClass] = useState<AccountLiquidityClass>(
    initialData?.liquidityClass ?? 'unclassified'
  )
  const [debtClass, setDebtClass] = useState<AccountDebtClass>(
    initialData?.debtClass ?? 'unclassified'
  )
  const [cardNetwork, setCardNetwork] = useState<CreateAccountCardNetwork>(
    initialData?.cardNetwork ?? 'generic'
  )
  const [cardLast4, setCardLast4] = useState(initialData?.cardLast4 ?? '')
  const [openingBalance, setOpeningBalance] = useState(
    initialData?.openingBalance === undefined
      ? ''
      : initialData.accountType === 'credit_card'
        ? formatCurrencyAmountForWire(initialData.openingBalance, currencyCode)
        : formatGroupedAmountInput(String(initialData.openingBalance))
  )
  const [notes, setNotes] = useState(initialData?.notes ?? '')
  const [creditLimit, setCreditLimit] = useState(
    initialData?.creditCard?.credit_limit == null
      ? ''
      : formatInitialCurrencyAmount(initialData.creditCard.credit_limit, currencyCode)
  )
  const [statementDay, setStatementDay] = useState(
    initialData?.creditCard?.statement_day == null
      ? ''
      : String(initialData.creditCard.statement_day)
  )
  const [paymentDueDay, setPaymentDueDay] = useState(
    initialData?.creditCard?.payment_due_day == null
      ? ''
      : String(initialData.creditCard.payment_due_day)
  )
  const [autopayMode, setAutopayMode] = useState<
    'off' | 'minimum_due' | 'statement_balance' | 'full_balance'
  >(initialData?.creditCard?.autopay_mode ?? 'off')
  const [minimumPaymentRule, setMinimumPaymentRule] = useState<MinimumPaymentRule>(
    initialData?.creditCard?.minimum_payment_rule ?? 'issuer_default'
  )
  const [minimumPaymentFixedAmount, setMinimumPaymentFixedAmount] = useState(
    initialData?.creditCard?.minimum_payment_fixed_amount == null
      ? ''
      : formatInitialCurrencyAmount(
          initialData.creditCard.minimum_payment_fixed_amount,
          currencyCode
        )
  )
  const [defaultFundingAccountId, setDefaultFundingAccountId] = useState(
    initialData?.creditCard?.default_funding_account_id ?? 'none'
  )

  const [typeMenuOpen, setTypeMenuOpen] = useState(false)
  const [brandMenuOpen, setBrandMenuOpen] = useState(false)
  const [minimumRuleOpen, setMinimumRuleOpen] = useState(false)
  const [fundingMenuOpen, setFundingMenuOpen] = useState(false)

  const formRef = useRef<HTMLFormElement>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const cardNumberInputRef = useRef<HTMLInputElement>(null)
  const [createMore, setCreateMore] = useState(false)
  const createMoreId = useId()
  const leaveTimerRef = useRef<number>(0)
  const bodyFirstRef = useRef(true)
  const accountNameId = useId()
  const cardNumberId = useId()
  const balanceId = useId()
  const notesId = useId()

  const isCreditCard = accountKind === 'credit_card'
  const cascade = { animate, dir: direction, reduced: reducedMotion }
  const selectedBrand =
    CARD_NETWORK_OPTIONS.find((option) => option.value === cardNetwork) ?? CARD_NETWORK_OPTIONS[0]
  const moneyStep = currencyInputStep(currencyCode)
  const fundingAccounts = accounts.filter((candidate) => candidate.type === 'asset')
  const selectedFundingAccount = fundingAccounts.find(
    (candidate) => candidate.id === defaultFundingAccountId
  )
  const userCurrencyCodes = useMemo(() => {
    const codes = new Set<string>()
    for (const value of [reportingCurrency, ...accounts.map((item) => item.currency_code)]) {
      const code = value?.trim().toUpperCase()
      if (code && CURRENCIES.includes(code)) codes.add(code)
    }
    return [...codes]
  }, [accounts, reportingCurrency])

  useEffect(() => {
    if (!currencyCode && reportingCurrency) setCurrencyCode(reportingCurrency)
  }, [currencyCode, reportingCurrency])

  useLayoutEffect(() => {
    const panel = panelRef.current
    if (!panel) return undefined

    const measure = () => setBodyHeight(panel.offsetHeight)
    measure()
    requestAnimationFrame(() => {
      bodyFirstRef.current = false
    })

    const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null
    observer?.observe(panel)
    return () => observer?.disconnect()
  }, [step])

  useEffect(() => {
    if (step !== 0) return undefined
    const frame = requestAnimationFrame(() => {
      const input = cardNumberInputRef.current
      if (!input) return
      input.focus({ preventScroll: true })
      input.setSelectionRange(input.value.length, input.value.length)
    })
    return () => cancelAnimationFrame(frame)
  }, [step])

  useEffect(
    () => () => {
      window.clearTimeout(leaveTimerRef.current)
    },
    []
  )

  const clearError = (key: string) => {
    if (!errors[key]) return
    setErrors((current) => {
      const next = { ...current }
      delete next[key]
      return next
    })
  }

  const navigate = (next: number) => {
    if (next === step || status !== 'idle') return
    const nextDirection = next > step ? 1 : -1

    if (!reducedMotion) {
      setLeaving({ step, dir: nextDirection })
      window.clearTimeout(leaveTimerRef.current)
      leaveTimerRef.current = window.setTimeout(() => setLeaving(null), 240)
      setAnimate(true)
    } else {
      setLeaving(null)
      setAnimate(false)
    }

    setDirection(nextDirection)
    setStep(next)
    setMaxStep((current) => Math.max(current, next))
    requestAnimationFrame(() =>
      panelRef.current?.querySelector<HTMLElement>('input')?.focus({
        preventScroll: true,
      })
    )
  }

  const validateStep = (current: number) => {
    const nextErrors: Record<string, string> = {}
    if (current === 0) {
      if (cardLast4.length !== 4) nextErrors.cardLast4 = 'Enter the last 4 digits'
      if (!currencyCode) nextErrors.currency = 'Choose a currency'
    }
    if (current === 1) {
      if (!name.trim()) nextErrors.name = 'Required'
      else if (
        reservedAccountNames.some(
          (existing) => existing.trim().toLowerCase() === name.trim().toLowerCase()
        )
      ) {
        nextErrors.name = 'An account with this name already exists. Choose a different name.'
      }
      if (
        openingBalance.trim() &&
        currencyAmountInputToWire(openingBalance, currencyCode) === null
      ) {
        nextErrors.openingBalance = moneyPrecisionMessage(
          isCreditCard ? 'Current amount owed' : 'Opening balance',
          currencyCode
        )
      }
      if (isCreditCard) {
        if (creditLimit.trim() && currencyAmountInputToWire(creditLimit, currencyCode) === null) {
          nextErrors.creditLimit = moneyPrecisionMessage('Credit limit', currencyCode)
        }
        if (
          minimumPaymentRule === 'fixed_amount' &&
          minimumPaymentFixedAmount.trim() &&
          currencyAmountInputToWire(minimumPaymentFixedAmount, currencyCode) === null
        ) {
          nextErrors.fixedMinimum = moneyPrecisionMessage(
            'Fixed minimum payment amount',
            currencyCode
          )
        }
        if (
          minimumPaymentRule === 'fixed_amount' &&
          (parseMoney(minimumPaymentFixedAmount, currencyCode) ?? 0) <= 0
        ) {
          nextErrors.fixedMinimum = 'Fixed minimum payment amount must be greater than zero.'
        }
      }
    }
    return nextErrors
  }

  const advanceFromStep = (current: number) => {
    const nextErrors = validateStep(current)
    if (Object.keys(nextErrors).length > 0) {
      setErrors((prev) => ({ ...prev, ...nextErrors }))
      setShake(true)
      requestAnimationFrame(() =>
        panelRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus({
          preventScroll: true,
        })
      )
      return false
    }
    navigate(current + 1)
    return true
  }

  const handlePrimary = () => {
    if (status !== 'idle') return
    if (step === 2) {
      formRef.current?.requestSubmit()
      return
    }
    advanceFromStep(step)
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (status !== 'idle') return
    // Enter in step fields submits the <form>; advance instead of silently no-op.
    if (step < 2) {
      advanceFromStep(step)
      return
    }
    const parsedOpeningBalance = parseMoney(openingBalance, currencyCode) ?? 0
    const parsedCreditLimit = parseMoney(creditLimit, currencyCode)
    const parsedFixedMinimum = parseMoney(minimumPaymentFixedAmount, currencyCode)

    setStatus('processing')
    try {
      const account = {
        name: name.trim(),
        accountType: accountKind,
        currencyCode,
        openingBalance: normalizeOpeningBalanceForAccountType(accountKind, parsedOpeningBalance),
        openingBalanceAsOf: getLocalDateKey(new Date(), timezone),
        includeNetWorth: initialData?.includeNetWorth ?? true,
        liquidityClass: accountKind === 'asset' ? liquidityClass : null,
        debtClass: accountKind === 'liability' ? debtClass : null,
        notes: notes.trim() || undefined,
        cardNetwork,
        cardLast4: cardLast4 || null,
        // Existing account appearance is saved by the shared controls immediately.
        ...(!existingAccountId ? { cardColor, cardArtId } : {}),
        creditCard: isCreditCard
          ? {
              credit_limit: parsedCreditLimit,
              statement_day: parseOptionalNumber(statementDay),
              payment_due_day: parseOptionalNumber(paymentDueDay),
              autopay_mode: autopayMode,
              minimum_payment_rule: minimumPaymentRule,
              minimum_payment_fixed_amount: parsedFixedMinimum,
              default_funding_account_id:
                defaultFundingAccountId === 'none' ? undefined : defaultFundingAccountId,
            }
          : undefined,
      }
      if (createMore && onSubmitAndAddAnother) {
        await onSubmitAndAddAnother(account)
      } else {
        await onSubmit(account)
      }
    } finally {
      setStatus('idle')
    }
  }

  const renderBrandSelector = () => {
    return (
      <Popover open={brandMenuOpen} onOpenChange={setBrandMenuOpen}>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            aria-label="Card brand"
            aria-expanded={brandMenuOpen}
            className={cn(MORPH_SELECT_TRIGGER, 'min-w-0 justify-start gap-2 px-2')}
          >
            <AccountNetworkMark account={{ card_network: cardNetwork }} iconSize={14} />
            <span className="min-w-0 flex-1 truncate text-left">{selectedBrand.label}</span>
            <HugeiconsIcon
              icon={ArrowDown01Icon}
              size={12}
              strokeWidth={1.7}
              className="shrink-0 text-black/35"
              aria-hidden
            />
          </Button>
        </PopoverTrigger>
        <VestrySelectionMenuContent align="start" sideOffset={6} className="pt-1 pb-1">
          {CARD_NETWORK_OPTIONS.map((option) => (
            <VestrySelectionMenuOption
              key={option.value}
              icon={
                <AccountNetworkMark account={{ card_network: option.value }} muted iconSize={14} />
              }
              label={option.label}
              className="[&>span:first-child]:size-6"
              selected={cardNetwork === option.value}
              onSelect={() => {
                setCardNetwork(option.value)
                setBrandMenuOpen(false)
              }}
            />
          ))}
        </VestrySelectionMenuContent>
      </Popover>
    )
  }

  const renderStep = (current: number, ghost = false) => {
    const id = (base: string) => (ghost ? `${base}-ghost` : base)

    if (current === 0) {
      return (
        <>
          <StepChild i={0} cascade={cascade}>
            <StepField label="Card number" htmlFor={id(cardNumberId)} error={errors.cardLast4}>
              <div className="relative">
                <label
                  htmlFor={id(cardNumberId)}
                  className={cn(
                    MORPH_INPUT,
                    'flex cursor-text items-center pr-10 font-medium tabular-nums tracking-[0.04em]',
                    errors.cardLast4 &&
                      'border-destructive outline-2 outline-destructive/20 outline-offset-0'
                  )}
                >
                  <span aria-hidden="true" className="shrink-0">
                    •••• •••• ••••
                  </span>
                  <input
                    ref={ghost ? undefined : cardNumberInputRef}
                    id={id(cardNumberId)}
                    aria-label="Card number"
                    className="ml-[0.75ch] w-[5ch] shrink-0 bg-transparent p-0 font-medium text-foreground tabular-nums outline-none placeholder:text-zinc-400"
                    value={cardLast4}
                    placeholder="1234"
                    maxLength={4}
                    onChange={(event) => {
                      setCardLast4(event.target.value.replace(/\D/g, '').slice(0, 4))
                      clearError('cardLast4')
                    }}
                    onFocus={(event) => {
                      const input = event.currentTarget
                      requestAnimationFrame(() =>
                        input.setSelectionRange(input.value.length, input.value.length)
                      )
                    }}
                    inputMode="numeric"
                    pattern="[0-9]*"
                    autoComplete="cc-number"
                    spellCheck={false}
                    aria-invalid={errors.cardLast4 ? 'true' : undefined}
                  />
                </label>
                <motion.span
                  className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-emerald-600"
                  animate={
                    cardLast4.length === 4
                      ? { opacity: 1, scale: 1, filter: 'blur(0px)' }
                      : { opacity: 0, scale: 0.25, filter: 'blur(4px)' }
                  }
                  transition={{ duration: 0.25, ease: EASE_ICON }}
                >
                  <HugeiconsIcon
                    icon={CheckmarkCircle02Icon}
                    size={16}
                    strokeWidth={2.2}
                    aria-hidden
                  />
                </motion.span>
              </div>
            </StepField>
          </StepChild>

          <StepChild i={1} cascade={cascade} className="grid grid-cols-2 gap-3">
            <StepField label="Type">
              <Popover open={typeMenuOpen} onOpenChange={setTypeMenuOpen}>
                <PopoverTrigger asChild>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    aria-label="Type"
                    aria-expanded={typeMenuOpen}
                    className={MORPH_SELECT_TRIGGER}
                  >
                    <span className="min-w-0 flex-1 truncate text-left">
                      {ACCOUNT_KIND_OPTIONS.find((option) => option.value === accountKind)?.label ??
                        'Select type'}
                    </span>
                    <HugeiconsIcon icon={ArrowDown01Icon} size={13} aria-hidden />
                  </Button>
                </PopoverTrigger>
                <VestrySelectionMenuContent
                  align="start"
                  sideOffset={6}
                  className="w-[var(--radix-popover-trigger-width)] py-1"
                >
                  {ACCOUNT_KIND_OPTIONS.map((option) => (
                    <VestrySelectionMenuOption
                      key={option.value}
                      label={option.label}
                      selected={option.value === accountKind}
                      onSelect={() => {
                        setAccountKind(option.value)
                        setTypeMenuOpen(false)
                      }}
                    />
                  ))}
                </VestrySelectionMenuContent>
              </Popover>
            </StepField>
            <StepField label="Currency" error={errors.currency}>
              <CurrencyPicker
                id={id('currency-select')}
                ariaLabel="Currency"
                variant="settings"
                contentAlign="start"
                contentClassName="!w-[var(--radix-popover-trigger-width)] min-w-0 rounded-xl"
                menuClassName="!max-h-56"
                currencyCodes={CURRENCIES}
                userCurrencyCodes={userCurrencyCodes}
                value={currencyCode}
                onValueChange={(value) => {
                  setCurrencyCode(value)
                  clearError('currency')
                }}
                triggerClassName={cn(MORPH_SELECT_TRIGGER, 'min-w-0')}
              />
            </StepField>
            {accountKind === 'asset' ? (
              <StepField label="Liquidity" className="col-span-2">
                <VestrySearchableSelection
                  id={id('liquidity-class-select')}
                  ariaLabel="Liquidity classification"
                  value={liquidityClass}
                  onValueChange={(value) => setLiquidityClass(value as AccountLiquidityClass)}
                  options={[...ACCOUNT_LIQUIDITY_CLASS_OPTIONS]}
                  placeholder="Classify liquidity"
                  searchPlaceholder="Search liquidity class"
                  emptyText="No liquidity class found"
                  triggerClassName={MORPH_SELECT_TRIGGER}
                />
              </StepField>
            ) : null}
            {accountKind === 'liability' ? (
              <StepField label="Debt type" className="col-span-2">
                <VestrySearchableSelection
                  id={id('debt-class-select')}
                  ariaLabel="Debt classification"
                  value={debtClass}
                  onValueChange={(value) => setDebtClass(value as AccountDebtClass)}
                  options={[...ACCOUNT_DEBT_CLASS_OPTIONS]}
                  placeholder="Classify debt"
                  searchPlaceholder="Search debt class"
                  emptyText="No debt class found"
                  triggerClassName={MORPH_SELECT_TRIGGER}
                />
              </StepField>
            ) : null}
          </StepChild>
        </>
      )
    }

    if (current === 1) {
      return (
        <>
          <StepChild i={0} cascade={cascade} className="grid grid-cols-[minmax(0,1fr)_9rem] gap-3">
            <StepField label="Account name" htmlFor={id(accountNameId)} error={errors.name}>
              <input
                id={id(accountNameId)}
                className={MORPH_INPUT}
                value={name}
                onChange={(event) => {
                  setName(event.target.value)
                  clearError('name')
                }}
                placeholder="e.g. HSBC Mastercard"
                autoComplete="off"
                aria-invalid={errors.name ? 'true' : undefined}
              />
            </StepField>
            <StepField label="Card brand">{renderBrandSelector()}</StepField>
          </StepChild>

          {!isCreditCard ? (
            <StepChild i={1} cascade={cascade}>
              <StepField label="Balance" htmlFor={id(balanceId)} error={errors.openingBalance}>
                <div className="relative">
                  <span
                    aria-hidden
                    className="pointer-events-none absolute inset-y-0 right-2.5 flex items-center text-[11px] font-medium tracking-[-0.01em] text-zinc-400"
                  >
                    {currencyCode}
                  </span>
                  <input
                    id={id(balanceId)}
                    className={cn(MORPH_INPUT, 'pr-14 tabular-nums')}
                    type="text"
                    inputMode="decimal"
                    step={moneyStep}
                    value={openingBalance}
                    onChange={(event) => {
                      setOpeningBalance(formatGroupedAmountInput(event.target.value))
                      clearError('openingBalance')
                    }}
                    placeholder={formatCurrencyAmountForWire(0, currencyCode)}
                    aria-invalid={errors.openingBalance ? 'true' : undefined}
                  />
                </div>
              </StepField>
            </StepChild>
          ) : null}

          {isCreditCard ? (
            <StepChild i={1} cascade={cascade} className="flex flex-col gap-3.5">
              <div className="grid grid-cols-2 gap-3">
                <StepField
                  label="Current owed"
                  htmlFor={id(balanceId)}
                  error={errors.openingBalance}
                >
                  <input
                    id={id(balanceId)}
                    className={cn(MORPH_INPUT, 'tabular-nums')}
                    type="number"
                    inputMode="decimal"
                    step={moneyStep}
                    value={openingBalance}
                    onChange={(event) => {
                      setOpeningBalance(event.target.value)
                      clearError('openingBalance')
                    }}
                    placeholder={`e.g. ${formatCurrencyAmountForWire(0, currencyCode)}`}
                    aria-invalid={errors.openingBalance ? 'true' : undefined}
                  />
                </StepField>
                <StepField label="Credit limit" error={errors.creditLimit}>
                  <input
                    aria-label="Credit limit"
                    className={cn(MORPH_INPUT, 'tabular-nums')}
                    type="number"
                    min="0"
                    step={moneyStep}
                    value={creditLimit}
                    onChange={(event) => {
                      setCreditLimit(event.target.value)
                      clearError('creditLimit')
                    }}
                    placeholder="e.g. 50000"
                    aria-invalid={errors.creditLimit ? 'true' : undefined}
                  />
                </StepField>
                <StepField label="Statement day">
                  <input
                    aria-label="Statement day"
                    className={cn(MORPH_INPUT, 'tabular-nums')}
                    type="number"
                    min={1}
                    max={31}
                    value={statementDay}
                    onChange={(event) => setStatementDay(event.target.value)}
                    placeholder="1–31"
                  />
                </StepField>
                <StepField label="Payment due day">
                  <input
                    aria-label="Payment due day"
                    className={cn(MORPH_INPUT, 'tabular-nums')}
                    type="number"
                    min={1}
                    max={31}
                    value={paymentDueDay}
                    onChange={(event) => setPaymentDueDay(event.target.value)}
                    placeholder="1–31"
                  />
                </StepField>
                <StepField
                  label="Autopay"
                  className={navigationVariant === 'onboarding' ? 'col-span-2' : undefined}
                >
                  <VestrySearchableSelection
                    id={id('credit-card-autopay-mode')}
                    ariaLabel="Autopay"
                    value={autopayMode}
                    onValueChange={(value) =>
                      setAutopayMode(
                        value as 'off' | 'minimum_due' | 'statement_balance' | 'full_balance'
                      )
                    }
                    options={[...AUTOPAY_MODE_OPTIONS]}
                    placeholder="Autopay mode"
                    searchPlaceholder="Search autopay"
                    emptyText="No autopay mode found"
                    triggerClassName={MORPH_SELECT_TRIGGER}
                  />
                </StepField>
                {navigationVariant !== 'onboarding' ? (
                  <StepField label="Funding account">
                    <Popover open={fundingMenuOpen} onOpenChange={setFundingMenuOpen}>
                      <PopoverTrigger asChild>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          aria-label="Funding account"
                          className={MORPH_SELECT_TRIGGER}
                        >
                          <HugeiconsIcon
                            icon={WalletCardsIcon}
                            size={15}
                            className="text-zinc-400"
                            aria-hidden
                          />
                          <span className="min-w-0 flex-1 truncate text-left">
                            {selectedFundingAccount?.name ?? 'No default'}
                          </span>
                          <HugeiconsIcon icon={ArrowDown01Icon} size={13} aria-hidden />
                        </Button>
                      </PopoverTrigger>
                      <VestrySelectionMenuContent
                        align="start"
                        sideOffset={6}
                        className="w-[var(--radix-popover-trigger-width)] py-1"
                      >
                        <VestrySelectionMenuOption
                          label="No default"
                          selected={defaultFundingAccountId === 'none'}
                          onSelect={() => {
                            setDefaultFundingAccountId('none')
                            setFundingMenuOpen(false)
                          }}
                        />
                        {fundingAccounts.map((candidate) => (
                          <AccountVestrySelectionOption
                            key={candidate.id}
                            account={candidate}
                            selected={candidate.id === defaultFundingAccountId}
                            value={candidate.currency_code}
                            onSelect={() => {
                              setDefaultFundingAccountId(candidate.id)
                              setFundingMenuOpen(false)
                            }}
                          />
                        ))}
                      </VestrySelectionMenuContent>
                    </Popover>
                  </StepField>
                ) : null}
                <StepField label="Minimum payment rule" className="col-span-2">
                  <Popover open={minimumRuleOpen} onOpenChange={setMinimumRuleOpen}>
                    <PopoverTrigger asChild>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        aria-label="Minimum payment rule"
                        className={MORPH_SELECT_TRIGGER}
                      >
                        <span className="min-w-0 flex-1 truncate text-left">
                          {MINIMUM_PAYMENT_RULE_OPTIONS.find(
                            (option) => option.value === minimumPaymentRule
                          )?.label ?? 'Select rule'}
                        </span>
                        <HugeiconsIcon icon={ArrowDown01Icon} size={13} aria-hidden />
                      </Button>
                    </PopoverTrigger>
                    <VestrySelectionMenuContent
                      align="start"
                      sideOffset={6}
                      className="w-[var(--radix-popover-trigger-width)] py-1"
                    >
                      {MINIMUM_PAYMENT_RULE_OPTIONS.map((option) => (
                        <VestrySelectionMenuOption
                          key={option.value}
                          label={option.label}
                          selected={option.value === minimumPaymentRule}
                          onSelect={() => {
                            setMinimumPaymentRule(option.value)
                            setMinimumRuleOpen(false)
                          }}
                        />
                      ))}
                    </VestrySelectionMenuContent>
                  </Popover>
                </StepField>
              </div>

              {minimumPaymentRule === 'fixed_amount' ? (
                <StepField label="Fixed minimum payment amount" error={errors.fixedMinimum}>
                  <input
                    aria-label="Fixed minimum payment amount"
                    className={cn(MORPH_INPUT, 'tabular-nums')}
                    type="number"
                    min={moneyStep}
                    step={moneyStep}
                    value={minimumPaymentFixedAmount}
                    onChange={(event) => {
                      setMinimumPaymentFixedAmount(event.target.value)
                      clearError('fixedMinimum')
                    }}
                    aria-invalid={errors.fixedMinimum ? 'true' : undefined}
                  />
                </StepField>
              ) : null}
            </StepChild>
          ) : null}

          <StepChild i={2} cascade={cascade} className="flex flex-col gap-3.5">
            <StepField label="Notes" htmlFor={id(notesId)}>
              <textarea
                id={id(notesId)}
                className={cn(MORPH_INPUT, 'h-auto min-h-16 resize-none py-2')}
                value={notes}
                onChange={(event) => setNotes(event.target.value)}
                placeholder="Optional account details, numbers, or purpose..."
                rows={2}
              />
            </StepField>
          </StepChild>
        </>
      )
    }

    return (
      <>
        <StepChild i={0} cascade={cascade}>
          <dl className="flex flex-col">
            <SummaryRow label="Account">{name.trim()}</SummaryRow>
            <SummaryRow label="Type">
              {ACCOUNT_KIND_OPTIONS.find((option) => option.value === accountKind)?.label}
            </SummaryRow>
            {accountKind === 'asset' ? (
              <SummaryRow label="Liquidity">
                {
                  ACCOUNT_LIQUIDITY_CLASS_OPTIONS.find((option) => option.value === liquidityClass)
                    ?.label
                }
              </SummaryRow>
            ) : null}
            {accountKind === 'liability' ? (
              <SummaryRow label="Debt type">
                {ACCOUNT_DEBT_CLASS_OPTIONS.find((option) => option.value === debtClass)?.label}
              </SummaryRow>
            ) : null}
            <SummaryRow label="Card">
              <AccountLabelWithLast4 last4={cardLast4}>
                <span>
                  {CARD_NETWORK_OPTIONS.find((option) => option.value === cardNetwork)?.label}
                </span>
              </AccountLabelWithLast4>
            </SummaryRow>
            <SummaryRow label="Currency">{currencyCode}</SummaryRow>
            <SummaryRow label={isCreditCard ? 'Current owed' : 'Balance'} emphasized>
              <span className="tabular-nums">
                {openingBalance || '0'} {currencyCode}
              </span>
            </SummaryRow>
          </dl>
        </StepChild>
        {!onSubmitAndAddAnother ? (
          <StepChild i={1} cascade={cascade}>
            <p className="text-xs text-muted-foreground/70">
              {initialData
                ? 'Your account changes will be saved to the ledger.'
                : 'The account will be added to your ledger when you save.'}
            </p>
          </StepChild>
        ) : null}
      </>
    )
  }

  const tabs = ['Card', 'Details', 'Confirm']

  return (
    <MotionConfig reducedMotion="user">
      <form
        ref={formRef}
        onSubmit={handleSubmit}
        className="max-h-[calc(100dvh-2rem)] min-h-0 overflow-y-auto overscroll-contain p-4 scroll-pb-4 scrollbar-hide"
      >
        <div className="mx-auto w-full max-w-[22rem]">
          <div className="relative">
            <div className="mb-4">
              <AccountCardInteractive
                account={{
                  id: existingAccountId ?? previewId,
                  name: name.trim() || 'Your account',
                  type: accountKind,
                  currency_code: currencyCode || 'XXX',
                  current_balance: normalizeOpeningBalanceForAccountType(
                    accountKind,
                    parseMoney(openingBalance, currencyCode || 'XXX') ?? 0
                  ),
                  include_net_worth: initialData?.includeNetWorth ?? true,
                  card_network: cardNetwork,
                  card_last4: cardLast4.padEnd(4, '•'),
                }}
                expanded={cardExpanded}
                onExpandedChange={setCardExpanded}
                color={existingAccountId ? undefined : cardColor}
                artId={existingAccountId ? undefined : cardArtId}
                artworkOnly={Boolean(existingAccountId)}
                animateBalance
              />
              <AccountCardColorPicker
                value={existingAccountId ? savedCardColor : cardColor}
                onChange={existingAccountId ? setSavedCardColor : setCardColor}
              />
              <div className="flex justify-center">
                {existingAccountId ? (
                  <AccountCardDesignControl accountId={existingAccountId} />
                ) : (
                  <AccountCardArtPicker value={cardArtId} onChange={setCardArtId} />
                )}
              </div>
            </div>

            <nav
              className="relative mb-4 grid grid-cols-3 rounded-full bg-muted p-1"
              aria-label="Account setup steps"
            >
              <motion.span
                className="absolute top-1 bottom-1 left-1 w-[calc((100%-0.5rem)/3)] rounded-full bg-background shadow-[0_0_0_1px_rgba(0,0,0,0.06),0_1px_2px_-1px_rgba(0,0,0,0.06),0_2px_4px_0_rgba(0,0,0,0.04)]"
                animate={{ x: `${step * 100}%` }}
                transition={{ duration: reducedMotion ? 0 : 0.38, ease: EASE }}
                aria-hidden
              />
              {tabs.map((label, index) => (
                <Button
                  key={label}
                  type="button"
                  variant="ghost"
                  size="sm"
                  className={cn(
                    'relative z-[1] h-8 rounded-full text-xs font-medium transition-colors focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring',
                    step === index ? 'text-foreground' : 'text-muted-foreground'
                  )}
                  aria-current={step === index ? 'step' : undefined}
                  disabled={index === step || index > maxStep || status !== 'idle'}
                  onClick={() => navigate(index)}
                >
                  {label}
                </Button>
              ))}
            </nav>

            <motion.div
              className="relative overflow-hidden"
              animate={{ height: bodyHeight ?? 'auto' }}
              transition={
                reducedMotion || bodyFirstRef.current
                  ? { duration: 0 }
                  : { duration: 0.38, ease: EASE }
              }
            >
              {leaving ? (
                <motion.div
                  className="pointer-events-none absolute top-0 right-0 left-0 flex flex-col gap-3.5 p-0.5"
                  initial={{ opacity: 1, x: 0 }}
                  animate={{
                    opacity: 0,
                    x: leaving.dir * -12,
                    filter: 'blur(2px)',
                  }}
                  transition={{ duration: 0.18, ease: 'easeIn' }}
                  aria-hidden="true"
                  inert
                >
                  {renderStep(leaving.step, true)}
                </motion.div>
              ) : null}
              <div key={step} ref={panelRef} className="flex flex-col gap-3.5 p-0.5">
                {renderStep(step)}
              </div>
            </motion.div>

            <div
              className={cn(
                'mt-4 flex items-center gap-2',
                navigationVariant === 'onboarding' ? 'justify-between' : 'justify-end'
              )}
            >
              {step > 0 ? (
                <Button
                  type="button"
                  variant={navigationVariant === 'onboarding' ? 'ghost' : 'outline'}
                  size={navigationVariant === 'onboarding' ? 'default' : 'sm'}
                  className={navigationVariant === 'onboarding' ? '-ml-2' : undefined}
                  disabled={status !== 'idle'}
                  onClick={() => navigate(step - 1)}
                >
                  {navigationVariant === 'onboarding' ? (
                    <HugeiconsIcon icon={ArrowLeft01Icon} size={15} strokeWidth={1.7} aria-hidden />
                  ) : null}
                  Back
                </Button>
              ) : onCancel ? (
                <Button
                  type="button"
                  variant={navigationVariant === 'onboarding' ? 'ghost' : 'outline'}
                  size={navigationVariant === 'onboarding' ? 'default' : 'sm'}
                  className={navigationVariant === 'onboarding' ? '-ml-2' : undefined}
                  onClick={onCancel}
                >
                  {navigationVariant === 'onboarding' ? (
                    <HugeiconsIcon icon={ArrowLeft01Icon} size={15} strokeWidth={1.7} aria-hidden />
                  ) : null}
                  Back
                </Button>
              ) : null}
              <motion.div
                className="ml-auto flex items-center gap-2"
                animate={shake ? { x: [0, -4, 4, -4, 4, 0] } : { x: 0 }}
                transition={{ duration: 0.32, ease: 'easeInOut' }}
                onAnimationComplete={() => setShake(false)}
              >
                {onSkip ? (
                  <Button
                    type="button"
                    variant="ghost"
                    disabled={status !== 'idle'}
                    onClick={async () => {
                      if (status !== 'idle') return
                      setStatus('processing')
                      try {
                        await onSkip()
                      } finally {
                        setStatus('idle')
                      }
                    }}
                  >
                    Skip
                  </Button>
                ) : null}
                {step === 2 && onSubmitAndAddAnother ? (
                  <div className="mr-2 flex items-center gap-2">
                    <span className="inline-block h-[15.84px] w-[28.8px] shrink-0 [&>button]:origin-top-left [&>button]:scale-[0.72]">
                      <ElasticSwitch
                        id={createMoreId}
                        ariaLabel="Create more"
                        checked={createMore}
                        disabled={status !== 'idle'}
                        onChange={setCreateMore}
                      />
                    </span>
                    <Label
                      htmlFor={createMoreId}
                      className="cursor-pointer whitespace-nowrap font-normal text-[13px] text-muted-foreground"
                    >
                      Create more
                    </Label>
                  </div>
                ) : null}
                <Button
                  type="button"
                  size={navigationVariant === 'onboarding' ? 'default' : 'sm'}
                  disabled={status !== 'idle'}
                  aria-busy={status === 'processing'}
                  onClick={handlePrimary}
                >
                  {step === 2 ? (
                    <>
                      {!onSubmitAndAddAnother ? (
                        <HugeiconsIcon icon={LockIcon} data-icon="inline-start" aria-hidden />
                      ) : null}
                      {status === 'processing'
                        ? 'Saving…'
                        : onSubmitAndAddAnother
                          ? 'Continue'
                          : 'Save account'}
                    </>
                  ) : (
                    'Continue'
                  )}
                </Button>
              </motion.div>
            </div>
          </div>
          <output className="sr-only" aria-live="polite">
            {status === 'processing' ? 'Saving account' : `Step ${step + 1} of 3: ${tabs[step]}`}
          </output>
        </div>
      </form>
    </MotionConfig>
  )
}
