export { AnimatedAmountInput as PaymentAmountEditor } from '@/components/common/AnimatedAmountInput'
import { Button, type ButtonProps } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import {
  ACCOUNT_BALANCE_TYPOGRAPHY,
  MoneyDisplayParts,
  moneyDisplayString,
} from '@/components/common/MoneyParts'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import {
  AnimatePresence,
  animate,
  motion,
  useMotionValue,
  useReducedMotion,
  useTransform,
} from 'motion/react'
// Source-restored Wealthsimple Credit card payment primitives.
// Original demos.js SHA-256: 52ae5bcca162d2b7586bd4d20e8cd97d0ed327bcb1dcbc1ad57a953e98e57999.
// Motion, SVG paths and button layers are preserved. Adaptations: typed props,
// native input, real currency/data, reduced motion and Vestry surface radii.
import * as React from 'react'
const FONT_FAMILY = 'var(--font-family-sans)'
const formatCurrency = (amount: number, currency: string) =>
  moneyDisplayString(amount, currency, currencyMoneyOptions(currency))
const INK = 'var(--foreground)'
const MUTED = 'var(--muted-foreground)'
const PANEL_SPRING = {
  type: 'spring',
  stiffness: 560,
  damping: 27,
  mass: 0.5,
} as const
export function PaymentBackIcon() {
  return (
    <svg
      role="presentation"
      width={'16'}
      height={'16'}
      viewBox={'0 0 18 18'}
      fill={'none'}
      aria-hidden={'true'}
    >
      <path
        d={
          'M7.71967 3.96967C8.01256 3.67678 8.48732 3.67678 8.78022 3.96967C9.07305 4.26257 9.07309 4.73734 8.78022 5.03022L5.56049 8.24994H14.2499C14.6641 8.24997 14.9999 8.58575 14.9999 8.99994C14.9999 9.41411 14.6641 9.74991 14.2499 9.74994H5.56049L8.78022 12.9697C9.07305 13.2626 9.07309 13.7373 8.78022 14.0302C8.48734 14.3231 8.01257 14.3231 7.71967 14.0302L3.21967 9.53022C2.92678 9.23732 2.92678 8.76256 3.21967 8.46967L7.71967 3.96967Z'
        }
        fill={INK}
      />
    </svg>
  )
}
export function AccountSelectorIcon() {
  return (
    <svg
      role="presentation"
      width={'16'}
      height={'16'}
      viewBox={'0 0 16 16'}
      fill={'none'}
      aria-hidden={'true'}
    >
      <path
        d={
          'M10.771 9.96292C11.1591 9.65242 11.7261 9.71543 12.0366 10.1035C12.3467 10.4916 12.2838 11.0578 11.896 11.3682L8.56197 14.0352L8.43307 14.1211C8.11907 14.2936 7.7255 14.2651 7.43795 14.0352L4.10494 11.3682C3.7169 11.0577 3.65396 10.4917 3.96432 10.1035C4.27481 9.71542 4.84083 9.65245 5.22897 9.96292L8.00045 12.1797L10.771 9.96292ZM7.56686 1.876C7.88073 1.70359 8.27443 1.7323 8.56197 1.96194L11.895 4.62893C12.2831 4.93942 12.346 5.50545 12.0356 5.89358C11.7251 6.28168 11.1591 6.3447 10.771 6.03421L7.99947 3.81741L5.22897 6.03421C4.84083 6.3446 4.27381 6.28167 3.96334 5.89358C3.6536 5.50556 3.71634 4.93929 4.10397 4.62893L7.43795 1.96194L7.56686 1.876Z'
        }
        fill={INK}
      />
    </svg>
  )
}
function PresetRadio({
  selected: e,
}: {
  selected: boolean
}) {
  return (
    <motion.div
      animate={{
        scale: e ? 1 : 0.94,
      }}
      transition={{
        type: 'spring',
        stiffness: 500,
        damping: 26,
      }}
      style={{
        display: 'flex',
      }}
    >
      <svg
        role="presentation"
        aria-hidden="true"
        width={'16'}
        height={'16'}
        viewBox={'0 0 16 16'}
        fill={'none'}
      >
        <motion.circle
          cx={'8'}
          cy={'8'}
          fill={'none'}
          initial={false}
          animate={{
            r: e ? 5.5 : 6.6,
            strokeWidth: e ? 4.5 : 1.8,
            stroke: INK,
          }}
          transition={{
            type: 'spring',
            stiffness: 500,
            damping: 24,
          }}
        />
      </svg>
    </motion.div>
  )
}
export function SharedAmountText({
  text: e,
  color: t,
  fontSize: n,
  letterSpacing: r,
  layoutId: i,
  dropPx: a = 0,
}: {
  text: string
  color: string
  fontSize: number
  letterSpacing: string
  layoutId?: string
  dropPx?: number
}) {
  return (
    <motion.div
      className={ACCOUNT_BALANCE_TYPOGRAPHY}
      layoutId={i}
      layoutDependency={0}
      transition={{
        layout: PANEL_SPRING,
      }}
      style={{
        position: 'relative',
        display: 'inline-flex',
        alignItems: 'flex-end',
        fontSize: n,
        fontWeight: 'inherit',
        color: t,
        letterSpacing: r,
        marginBottom: -a,
      }}
    >
      <AnimatePresence mode={'popLayout'} initial={false}>
        <motion.span
          initial={{
            opacity: 0,
          }}
          animate={{
            opacity: 1,
          }}
          exit={{
            opacity: 0,
          }}
          transition={{
            duration: 0.16,
            ease: 'easeOut',
          }}
          style={{
            display: 'inline-block',
            lineHeight: 1,
            whiteSpace: 'nowrap',
          }}
          key={e}
        >
          <MoneyDisplayParts value={e} />
        </motion.span>
      </AnimatePresence>
    </motion.div>
  )
}
export function PaymentPreset({
  label: e,
  sub: t,
  selected: n,
  disabled: r,
  onSelect: i,
}: {
  label: string
  sub: React.ReactNode
  selected: boolean
  disabled?: boolean
  onSelect: () => void
}) {
  const [a, o] = React.useState(false)
  return (
    <button
      type="button"
      aria-pressed={n}
      disabled={r}
      onClick={r ? void 0 : i}
      onMouseEnter={() => !r && o(true)}
      onMouseLeave={() => o(false)}
      style={{
        border: 0,
        fontFamily: FONT_FAMILY,
        textAlign: 'left',
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        padding: '11px 12px',
        margin: '0 -12px',
        borderRadius: 10,
        cursor: r ? 'default' : 'pointer',
        opacity: r ? 0.4 : 1,
        background: a && !r ? 'var(--surface-soft)' : 'transparent',
        transition: 'background 0.15s ease, opacity 0.2s ease',
      }}
    >
      <div>
        <div
          style={{
            fontSize: 'var(--vestry-type-normal-size)',
            fontWeight: 'var(--vestry-type-normal-weight)',
            lineHeight: 'var(--vestry-type-normal-line-height)',
            color: INK,
            letterSpacing: '0',
          }}
        >
          {e}
        </div>
        <div
          style={{
            fontSize: 'var(--vestry-type-small-size)',
            fontWeight: 'var(--vestry-type-small-weight)',
            lineHeight: 'var(--vestry-type-small-line-height)',
            color: 'var(--muted-foreground)',
            marginTop: 3,
          }}
        >
          {t}
        </div>
      </div>
      <div
        style={{
          width: 18,
          display: 'flex',
          justifyContent: 'center',
          flexShrink: 0,
        }}
      >
        <PresetRadio selected={n} />
      </div>
    </button>
  )
}
function PaymentCompletionCheck() {
  const reduceMotion = useReducedMotion()
  const [e, t] = React.useState(false)
  React.useEffect(() => {
    const e = setTimeout(() => t(true), reduceMotion ? 0 : 820)
    return () => clearTimeout(e)
  }, [reduceMotion])
  return (
    <div
      style={{
        width: 54,
        height: 54,
        position: 'relative',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
      }}
    >
      <div className={`ccp-check-scale${e ? ' ccp-done' : ''}`}>
        <div className={'ccp-check-wrap'}>
          <svg
            role="presentation"
            aria-hidden="true"
            className={'ccp-main-svg'}
            viewBox={'0 0 120 120'}
          >
            <circle className={'ccp-track'} cx={'60'} cy={'60'} r={'48'} />
            <circle className={'ccp-fill'} cx={'60'} cy={'60'} r={'46.25'} />
            <circle className={'ccp-complete'} cx={'60'} cy={'60'} r={'48'} />
            <circle className={'ccp-spinner'} cx={'60'} cy={'60'} r={'48'} />
          </svg>
          <svg role="presentation" className={'ccp-checkmark'} viewBox={'0 0 50 50'}>
            <path className={'ccp-check-path'} d={'M12 26 L22 36 L38 16'} />
          </svg>
          <div className={'ccp-glow'} />
          <div className={'ccp-ripple'} />
          <div className={'ccp-ripple-2'} />
        </div>
      </div>
    </div>
  )
}
export function PaymentSuccess({
  accountName,
}: {
  accountName: string
}) {
  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        textAlign: 'center',
        padding: '10px 0 2px',
      }}
    >
      <PaymentCompletionCheck />
      <div
        style={{
          fontSize: 'var(--vestry-type-display-size)',
          fontWeight: 'var(--vestry-type-display-weight)',
          color: INK,
          letterSpacing: '-0.02em',
          marginTop: 20,
        }}
      >
        {'Payment recorded'}
      </div>
      <div
        style={{
          fontSize: 'var(--vestry-type-normal-size)',
          fontWeight: 'var(--font-weight-normal)',
          color: MUTED,
          marginTop: 6,
        }}
      >{`Your ${accountName} ledger has been updated.`}</div>
    </div>
  )
}
export function AnimatedStatementBalance({
  from: e,
  to: t,
  currency,
}: {
  from: number
  to: number
  currency: string
}) {
  const reduceMotion = useReducedMotion()
  const n = useMotionValue(e)
  const r = useTransform(n, (e) => formatCurrency(e, currency))
  const i = useMotionValue(1)
  React.useEffect(() => {
    const e = animate(n, t, {
      duration: reduceMotion ? 0 : 1.25,
      delay: reduceMotion ? 0 : 1,
      ease: [0.16, 1, 0.3, 1],
      onComplete: () =>
        !reduceMotion &&
        animate(i, [1, 1.06, 1], {
          duration: 0.4,
          ease: [0.34, 1.56, 0.64, 1],
        }),
    })
    return () => e.stop()
  }, [e, t, n, i, reduceMotion])
  return (
    <motion.span
      style={{
        display: 'inline-block',
        scale: i,
        transformOrigin: 'right center',
      }}
    >
      {r}
    </motion.span>
  )
}
/** Payment-specific sizing only; the global Button owns its surface and motion. */
export function PaymentActionButton({
  label,
  variant = 'dark',
  size = 'default',
  className,
  style,
  ref,
  ...props
}: Omit<ButtonProps, 'variant' | 'size' | 'children'> & {
  label: string
  variant?: 'dark' | 'green' | 'cream' | 'primary'
  size?: 'default' | 'sm'
  ref?: React.Ref<HTMLButtonElement>
}) {
  return (
    <Button
      {...props}
      ref={ref}
      type="button"
      tone={variant}
      className={cn('vestry-payment-action rounded-full', className)}
      style={{
        flex: size === 'sm' ? 'none' : 1,
        minWidth: 0,
        height: size === 'sm' ? 28 : 40,
        borderRadius: 9999,
        padding: size === 'sm' ? '0 13px' : undefined,
        fontSize:
          size === 'sm' ? 'var(--vestry-type-small-size)' : 'var(--vestry-type-normal-size)',
        letterSpacing: '0',
        ...style,
      }}
    >
      {label}
    </Button>
  )
}
