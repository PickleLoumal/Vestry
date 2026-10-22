// Live-data adapter around the source-restored Credit card payment primitives.
import { AccountIdentityMenuContent } from '@/components/accounts/AccountIdentityPicker'
import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import type { AccountOption } from '@/components/transactions/types'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from 'react'
import {
  AccountSelectorIcon,
  PaymentSuccess,
  PaymentAmountEditor as RestoredAmountEditor,
  PaymentPreset as RestoredPreset,
  SharedAmountText,
} from './creditCardPaymentPrimitives'
import './credit-card-payment.css'
export {
  PaymentActionButton,
  AnimatedStatementBalance,
  PaymentBackIcon,
} from './creditCardPaymentPrimitives'
export const PAYMENT_PANEL_SPRING = {
  type: 'spring',
  stiffness: 560,
  damping: 27,
  mass: 0.5,
} as const

export function PaymentMoney({
  amount,
  currency,
  className,
  shared = false,
  size = 26,
  color = 'var(--foreground)',
}: {
  amount: number | string
  currency: string
  className?: string
  shared?: boolean
  size?: number
  color?: string
}) {
  if (shared)
    return (
      <SharedAmountText
        text={moneyDisplayString(amount, currency, currencyMoneyOptions(currency))}
        color={color}
        fontSize={size}
        letterSpacing="-0.02em"
        layoutId="ccp-amount"
        dropPx={1}
      />
    )
  return (
    <MoneyParts
      amount={amount}
      currency={currency}
      options={currencyMoneyOptions(currency)}
      className={className}
    />
  )
}

export function PaymentPanel({ children, stage }: { children: ReactNode; stage: string }) {
  const reduceMotion = useReducedMotion()
  const contentRef = useRef<HTMLDivElement>(null)
  const [height, setHeight] = useState<number>()
  const [mounted, setMounted] = useState(false)
  const panelKey = stage === 'overview' ? 'overview' : 'input'
  useEffect(() => setMounted(true), [])
  // biome-ignore lint/correctness/useExhaustiveDependencies: observe the new DOM node when the overview is replaced by the payment sheet.
  useLayoutEffect(() => {
    const content = contentRef.current
    if (!content) return
    const measure = () => setHeight(content.offsetHeight)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(content)
    return () => observer.disconnect()
  }, [panelKey])
  return (
    <motion.div
      initial={false}
      animate={{ height }}
      className="rounded-[14px] supports-[corner-shape:squircle]:rounded-[25.2px] supports-[corner-shape:squircle]:[corner-shape:squircle]"
      transition={{
        height: mounted && !reduceMotion ? PAYMENT_PANEL_SPRING : { duration: 0 },
      }}
      style={{
        position: 'relative',
        marginBottom: 18,
        background: 'var(--background)',
        border: '1px solid var(--border-soft)',
        boxShadow: 'var(--elevation-control)',
        overflow: 'hidden',
        flexShrink: 0,
      }}
    >
      <AnimatePresence initial={false}>
        <motion.div
          key={panelKey}
          ref={contentRef}
          initial={{ opacity: 1 }}
          animate={{ opacity: 1 }}
          exit={reduceMotion ? { opacity: 0 } : { opacity: 0, y: 10, filter: 'blur(8px)' }}
          transition={{
            duration: reduceMotion ? 0 : 0.09,
            ease: 'easeOut',
            opacity: { duration: reduceMotion ? 0 : 0.06, ease: 'easeOut' },
          }}
          style={{
            position: height === undefined ? 'relative' : 'absolute',
            top: 0,
            left: 0,
            right: 0,
            zIndex: panelKey === 'overview' ? 2 : 1,
            padding: '22px 26px 24px',
          }}
        >
          {children}
        </motion.div>
      </AnimatePresence>
    </motion.div>
  )
}

export function PaymentSheetSection({
  children,
  name,
  duration = 0.16,
}: { children: ReactNode; name: string; duration?: number }) {
  const reduceMotion = useReducedMotion()
  return (
    <div style={{ position: 'relative' }}>
      <AnimatePresence initial={false} mode="popLayout">
        <motion.div
          key={name}
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0, filter: reduceMotion ? 'none' : 'blur(4px)' }}
          transition={{
            duration: reduceMotion ? 0 : duration,
            ease: 'easeOut',
          }}
        >
          {children}
        </motion.div>
      </AnimatePresence>
    </div>
  )
}

export function PaymentAmountEditor({
  value,
  currency,
  onChange,
  disabled,
  locked = false,
  invalid = false,
}: {
  value: string
  currency: string
  onChange: (value: string) => void
  disabled: boolean
  locked?: boolean
  invalid?: boolean
}) {
  return (
    <RestoredAmountEditor
      autoFocus
      layoutId="ccp-amount"
      raw={value}
      currency={currency}
      onChange={onChange}
      onClear={() => onChange('')}
      disabled={disabled}
      locked={locked}
      invalid={invalid}
    />
  )
}
export function PaymentPreset({
  label,
  children,
  selected,
  disabled,
  onSelect,
}: {
  label: string
  children: ReactNode
  selected: boolean
  disabled?: boolean
  onSelect: () => void
}) {
  return (
    <RestoredPreset
      label={label}
      sub={children}
      selected={selected}
      disabled={disabled}
      onSelect={onSelect}
    />
  )
}
export function PaymentCompletion({ accountName }: { accountName: string }) {
  return (
    <div className="vestry-credit-payment font-sans" aria-live="polite">
      <PaymentSuccess accountName={accountName} />
    </div>
  )
}
export function PaymentTimeline({
  cycleStartDate,
  closingDate,
  dueDate,
  today,
}: {
  cycleStartDate: string
  closingDate: string
  dueDate: string
  today: string
}) {
  const start = Date.parse(cycleStartDate)
  const close = Date.parse(closingDate)
  const due = Date.parse(dueDate)
  const current = Date.parse(today)
  if (![start, close, due, current].every(Number.isFinite) || close <= start || due <= close)
    return null
  const statement = Math.max(0, Math.min(1, (current - start) / (close - start)))
  const payment = Math.max(0, Math.min(1, (current - close) / (due - close)))
  const shortDate = (date: string) =>
    new Intl.DateTimeFormat('en', {
      month: 'short',
      day: 'numeric',
      timeZone: 'UTC',
    }).format(new Date(date))
  const ticks = [
    { id: 'start', tall: true, color: 'var(--statement-ink)' },
    ...Array.from({ length: 34 }, (_, index) => ({
      id: `statement-${index}`,
      tall: false,
      color: index < Math.round(34 * statement) ? 'var(--statement-ink)' : 'color-mix(in srgb, var(--statement-ink) 26%, transparent)',
    })),
    {
      id: 'close',
      tall: true,
      color: payment > 0 ? 'var(--payment-ink)' : 'color-mix(in srgb, var(--payment-ink) 36%, transparent)',
    },
    ...Array.from({ length: 22 }, (_, index) => ({
      id: `payment-${index}`,
      tall: false,
      color: index < Math.round(22 * payment) ? 'var(--payment-ink)' : 'color-mix(in srgb, var(--payment-ink) 36%, transparent)',
    })),
    {
      id: 'due',
      tall: true,
      color: payment >= 1 ? 'var(--payment-ink)' : 'color-mix(in srgb, var(--payment-ink) 36%, transparent)',
    },
  ]
  return (
    <div
      className="relative mt-[26px] h-9"
      aria-label={`Statement ${cycleStartDate} to ${closingDate}. Payment due ${dueDate}.`}
    >
      <div className="pointer-events-none absolute -top-2 left-2 right-0 grid grid-cols-[35fr_23fr] text-[10.5px] font-medium leading-none">
        <span className="text-statement-ink">
          {shortDate(cycleStartDate)} – {shortDate(closingDate)}
        </span>
        <span className="pl-2 text-payment-ink">Payment window</span>
      </div>
      <div className="flex h-9 items-end justify-between" aria-hidden>
        {ticks.map((tick) => (
          <span
            key={tick.id}
            className="w-0.5 shrink-0 rounded-sm"
            style={{
              height: tick.tall ? 36 : 16,
              backgroundColor: tick.color,
              transition: 'background 0.35s ease',
            }}
          />
        ))}
      </div>
    </div>
  )
}

export function PaymentSummaryRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="vestry-type-normal flex items-center justify-between gap-5 py-[9px] font-sans">
      <dt className="shrink-0 font-normal text-foreground">{label}</dt>
      <dd className="min-w-0 text-right text-muted-foreground [overflow-wrap:anywhere]">{children}</dd>
    </div>
  )
}

export type PaymentFundingAccountOption = AccountOption & { current_balance: number }

export function PaymentFundingAccount({
  account,
  accounts,
  disabled,
  onSelect,
  visible,
  invalid = false,
}: {
  account?: PaymentFundingAccountOption
  accounts: PaymentFundingAccountOption[]
  disabled: boolean
  onSelect: (id: string) => void
  visible: boolean
  invalid?: boolean
}) {
  const [open, setOpen] = useState(false)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const pendingSelectionRef = useRef<string | null>(null)
  return (
    <AnimatePresence initial={false}>
      {visible && (
        <motion.div
          key="selector"
          initial={{ height: 0, opacity: 0, marginTop: 0 }}
          animate={{ height: 'auto', opacity: 1, marginTop: -6 }}
          exit={{ height: 0, opacity: 0, marginTop: 0, filter: 'blur(3px)' }}
          transition={{
            height: PAYMENT_PANEL_SPRING,
            marginTop: PAYMENT_PANEL_SPRING,
            opacity: { duration: 0.14, ease: 'easeOut' },
            filter: { duration: 0.12 },
          }}
          style={{ overflow: 'hidden', flexShrink: 0 }}
        >
          <Popover open={open} onOpenChange={setOpen}>
            <PopoverTrigger asChild>
              <button
                ref={triggerRef}
                type="button"
                disabled={disabled || accounts.length === 0}
                aria-label={`Pay from: ${account?.name ?? 'Choose an account'}`}
                aria-invalid={invalid}
                className="payment-account-trigger"
                style={{
                  display: 'flex',
                  width: 'calc(100% - 4px)',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  padding: '8px 25px',
                  margin: '0 2px',
                  borderRadius: 10,
                  border: 0,
                  boxShadow: invalid ? 'inset 0 0 0 1.5px #ef4444' : undefined,
                  cursor: 'pointer',
                  textAlign: 'left',
                  fontFamily: 'inherit',
                  transition: 'background 0.15s ease',
                }}
              >
                <span style={{ minWidth: 0 }}>
                  <span
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 6,
                      fontSize: 14,
                      fontWeight: 'var(--font-weight-medium)',
                      color: 'var(--foreground)',
                      letterSpacing: '-0.01em',
                    }}
                  >
                    {account && (
                      <AccountCardThumbnail
                        account={{ id: account.id, name: account.name, card_network: account.card_network ?? null }}
                        width={24}
                      />
                    )}
                    {account?.name ??
                      (accounts.length ? 'Choose an account' : 'No funding accounts')}
                  </span>
                  <span
                    style={{
                      display: 'block',
                      fontSize: 'var(--vestry-type-small-size)',
                      lineHeight: 'var(--vestry-type-small-line-height)',
                      fontWeight: 'var(--vestry-type-small-weight)',
                      color: 'var(--muted-foreground)',
                      marginTop: 2,
                    }}
                  >
                    {account ? (
                      <>
                        <PaymentMoney
                          amount={account.current_balance}
                          currency={account.currency_code}
                        />{' '}
                        balance
                      </>
                    ) : (
                      'Pay from'
                    )}
                  </span>
                </span>
                <span
                  style={{
                    width: 18,
                    display: 'flex',
                    justifyContent: 'center',
                    flexShrink: 0,
                  }}
                >
                  <AccountSelectorIcon />
                </span>
              </button>
            </PopoverTrigger>
            <AccountIdentityMenuContent
              value={account?.id ?? ''}
              accounts={accounts}
              searchable
              className="z-[60] w-[var(--radix-popover-trigger-width)] max-w-[calc(100vw-2rem)] [font-family:var(--font-family-sans)]"
              onSelect={(selected) => {
                if (disabled) return
                pendingSelectionRef.current = selected.id
                setOpen(false)
              }}
              onCloseAutoFocus={(event) => {
                const selectedId = pendingSelectionRef.current
                pendingSelectionRef.current = null
                if (!selectedId || disabled) return
                event.preventDefault()
                // Update the anchor/FX panel only after its menu has finished exiting.
                triggerRef.current?.focus({ preventScroll: true })
                onSelect(selectedId)
              }}
            />
          </Popover>
        </motion.div>
      )}
    </AnimatePresence>
  )
}
