import { cn } from '@/lib/utils'
import { currencyMinorUnits } from '@/shared/currencyMoney'
import { MotionConfig, motion, useReducedMotion } from 'motion/react'
import * as React from 'react'
import { AnimatedAmountCharacters, DIGIT_LAYOUT_SPRING } from './AnimatedAmountCharacters'
import { ACCOUNT_BALANCE_TYPOGRAPHY } from './MoneyParts'

// Source-restored digit, caret, separator and clear-control motion, shared by all money entry.
const INK = 'var(--foreground)'
const PANEL_SPRING = {
  type: 'spring',
  stiffness: 560,
  damping: 27,
  mass: 0.5,
} as const
function groupThousands(e: string) {
  return e.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
}
function formatPaymentInput(e: string) {
  if (e === '')
    return {
      text: '0.00',
      placeholder: true,
    }
  const t = e.indexOf('.')
  const n = t === -1 ? e : e.slice(0, t)
  const r = t === -1 ? '' : e.slice(t + 1)
  let i = groupThousands(n === '' ? '0' : n)
  if (t !== -1) {
    i += `.${r}`
  }
  return {
    text: i,
    placeholder: false,
  }
}
function ClearAmountIcon() {
  return (
    <svg
      role="presentation"
      width={16}
      height={16}
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.3}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M6 2.9H10.9C13.4 2.9 14.1 3.6 14.1 6.1V9.9C14.1 12.4 13.4 13.1 10.9 13.1H6C4.8 13.1 4.5 12.95 3.5 11.7L1.99 9.8C0.84 8.36 0.84 7.64 1.99 6.2L3.5 4.3C4.5 3.05 4.8 2.9 6 2.9Z" />
      <path d="M6.75 6.27L10.25 9.77M10.25 6.27L6.75 9.77" />
    </svg>
  )
}

function ClearAmountButton({
  disabled: e,
  onClear: t,
}: {
  disabled: boolean
  onClear: () => void
}) {
  const [n, r] = React.useState(false)
  return (
    <motion.button
      type={'button'}
      aria-label={'Clear amount'}
      onClick={t}
      disabled={e}
      onMouseEnter={() => !e && r(true)}
      onMouseLeave={() => r(false)}
      initial={false}
      animate={{
        opacity: e ? 0.25 : 1,
      }}
      whileTap={
        e
          ? void 0
          : {
              scale: 0.88,
            }
      }
      transition={{
        opacity: {
          duration: 0.2,
          ease: 'easeOut',
        },
        scale: {
          type: 'spring',
          stiffness: 500,
          damping: 30,
        },
      }}
      style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        width: 32,
        height: 32,
        padding: 0,
        border: 'none',
        borderRadius: 10,
        background: !e && n ? 'color-mix(in srgb, var(--foreground) 5%, transparent)' : 'transparent',
        transition: 'background 0.15s ease',
        color: INK,
        cursor: e ? 'default' : 'pointer',
        flexShrink: 0,
        WebkitTapHighlightColor: 'transparent',
      }}
    >
      <ClearAmountIcon />
    </motion.button>
  )
}
export function AnimatedAmountInput({
  raw: e,
  onClear: t,
  locked: n = false,
  currency,
  onChange,
  disabled = false,
  invalid = false,
  inputId,
  inputRef: forwardedInputRef,
  ariaLabel = `Payment amount in ${currency}`,
  onBlur,
  placeholder,
  step,
  required,
  readOnly = false,
  autoFocus = false,
  layoutId,
  className,
  style,
  align = 'start',
  sign,
  field = false,
}: {
  raw: string
  onClear: () => void
  locked?: boolean
  currency: string
  onChange: (value: string) => void
  disabled?: boolean
  invalid?: boolean
  inputId?: string
  inputRef?: React.Ref<HTMLInputElement>
  ariaLabel?: string
  onBlur?: () => void
  placeholder?: string
  step?: string
  required?: boolean
  readOnly?: boolean
  autoFocus?: boolean
  layoutId?: string
  className?: string
  style?: React.CSSProperties
  align?: 'start' | 'center' | 'end'
  /** Direction marker for positive transaction amounts; never changes the raw input. */
  sign?: '+' | '−'
  field?: boolean
}) {
  const inputRef = React.useRef<HTMLInputElement>(null)
  const reduceMotion = useReducedMotion()
  const [focused, setFocused] = React.useState(false)
  React.useEffect(() => {
    if (autoFocus && !n) inputRef.current?.focus()
  }, [autoFocus, n])
  const { text: r, placeholder: i } = formatPaymentInput(e)
  const o = i ? 'var(--disabled)' : INK
  const s = i ? 'var(--disabled)' : 'var(--muted-foreground)'
  const c = i || Number.parseFloat(e) === 0
  const l = (
    <motion.span
      aria-hidden={'true'}
      layout={true}
      initial={{
        opacity: 0,
      }}
      animate={{
        opacity: n || !focused ? 0 : reduceMotion ? 1 : [0, 0, 1, 1],
      }}
      transition={
        n
          ? {
              layout: DIGIT_LAYOUT_SPRING,
              opacity: {
                duration: 0.2,
                ease: 'easeOut',
              },
            }
          : {
              layout: DIGIT_LAYOUT_SPRING,
              duration: 1.1,
              repeat: 1 / 0,
              ease: 'linear',
              times: [0, 0.5, 0.5, 1],
            }
      }
      style={{
        display: 'inline-block',
        width: 2,
        height: 'calc(var(--amount-font-size, 32px) * 0.8125)',
        borderRadius: 2,
        background: INK,
        marginBottom: 2,
        marginLeft: 2,
        flexShrink: 0,
        order: i ? 1 : 3,
      }}
    />
  )
  const u: React.CSSProperties = {
    display: 'inline-block',
    fontSize: 'var(--amount-font-size, 32px)',
    fontFamily: 'inherit',
    fontWeight: 'inherit',
    letterSpacing: 'inherit',
    lineHeight: 1,
    transformOrigin: 'center bottom',
  }
  return (
    <MotionConfig reducedMotion="user">
      <div
        data-currency-amount-input={field || undefined}
        className={cn(ACCOUNT_BALANCE_TYPOGRAPHY, className)}
        style={{
          display: 'flex',
          alignItems: 'center',
          position: 'relative',
          justifyContent:
            align === 'center' ? 'center' : align === 'end' ? 'flex-end' : 'space-between',
          gap: align === 'end' ? 12 : undefined,
          height: 40,
          marginTop: 6,
          borderRadius: 8,
          outline: invalid ? '1.5px solid rgba(239, 68, 68, 0.4)' : undefined,
          outlineOffset: 4,
          ...style,
        }}
      >
        <div
          style={{
            position: 'relative',
            minWidth: 0,
            maxWidth: align === 'center' ? 'calc(100% - 64px)' : 'calc(100% - 24px)',
          }}
        >
          <motion.div
            layoutId={layoutId}
            initial={{
              color: INK,
            }}
            animate={{
              color: o,
            }}
            transition={{
              layout: PANEL_SPRING,
              color: {
                duration: 0.2,
              },
            }}
            style={{
              display: 'flex',
              alignItems: 'flex-end',
            }}
          >
            {sign ? (
              <motion.span
                data-amount-sign={sign}
                aria-hidden="true"
                initial={false}
                animate={{ color: sign === '+' ? 'var(--green-ink)' : 'var(--red-ink)' }}
                transition={{ color: { duration: reduceMotion ? 0 : 0.2 } }}
                style={{
                  ...u,
                  order: 0,
                  flexShrink: 0,
                  marginRight: 8,
                  opacity: 0.6,
                  pointerEvents: 'none',
                }}
              >
                {sign}
              </motion.span>
            ) : null}
            <div
              style={{
                display: 'flex',
                alignItems: 'flex-end',
                perspective: 320,
                order: 2,
              }}
            >
              <AnimatedAmountCharacters
                text={i ? (placeholder ?? (0).toFixed(currencyMinorUnits(currency))) : r}
                style={u}
              />
            </div>
            {l}
            <motion.span
              layout
              transition={{
                layout: DIGIT_LAYOUT_SPRING,
              }}
              style={{
                order: 4,
                fontSize: 'var(--amount-currency-size, 14px)',
                fontWeight: 'var(--font-weight-normal)',
                letterSpacing: '0',
                lineHeight: 1,
                marginLeft: 6,
                marginBottom: 2,
                color: s,
              }}
            >
              {currency}
            </motion.span>
          </motion.div>
          {!n && (
            <input
              ref={(element) => {
                inputRef.current = element
                if (typeof forwardedInputRef === 'function') forwardedInputRef(element)
                else if (forwardedInputRef) forwardedInputRef.current = element
              }}
              id={inputId}
              aria-label={ariaLabel}
              readOnly={readOnly}
              step={step}
              required={required}
              placeholder={placeholder}
              aria-invalid={invalid}
              inputMode="decimal"
              autoComplete="off"
              value={e}
              disabled={disabled}
              onChange={(event) => onChange(event.target.value)}
              onFocus={() => setFocused(true)}
              onBlur={() => {
                setFocused(false)
                onBlur?.()
              }}
              style={{
                position: 'absolute',
                inset: 0,
                width: '100%',
                height: '100%',
                opacity: 0,
                border: 0,
                padding: 0,
                outline: 'none',
                background: 'transparent',
              }}
            />
          )}
        </div>
        <motion.div
          animate={{
            opacity: +!n,
          }}
          transition={{
            duration: 0.15,
            ease: 'easeOut',
          }}
          style={{
            position: align === 'center' ? 'absolute' : undefined,
            right: align === 'center' ? 8 : undefined,
            width: 18,
            display: 'flex',
            justifyContent: 'center',
            flexShrink: 0,
            pointerEvents: n ? 'none' : 'auto',
          }}
        >
          <ClearAmountButton
            disabled={c || disabled || readOnly}
            onClear={() => {
              t()
              inputRef.current?.focus()
            }}
          />
        </motion.div>
      </div>
    </MotionConfig>
  )
}
