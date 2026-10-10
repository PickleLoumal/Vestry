import { AnimatedAmountCharacters } from '@/components/common/AnimatedAmountCharacters'
import { MoneyParts } from '@/components/common/MoneyParts'
import type { MoneyPrivacyMode } from '@/components/common/MoneyPrivacy'
import { OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME } from '@/components/ui/OverviewKpiCard'
import { cn } from '@/lib/utils'
import type { AccountResponse } from '@/shared/api'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { ViewIcon, ViewOffIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { useEffect, useRef, useState } from 'react'

export function AccountBalancePrivacy({
  account,
  animated = false,
  typography = 'card',
}: { account: AccountResponse; animated?: boolean; typography?: 'card' | 'kpi' }) {
  const [hidden, setHidden] = useState(false)
  const [hovered, setHovered] = useState(false)
  const [focused, setFocused] = useState(false)
  const pointerActivation = useRef(false)
  const [compact, setCompact] = useState(false)
  const [touch, setTouch] = useState(false)
  const reduced = useReducedMotion()
  const active = hovered || focused || touch
  useEffect(() => {
    const query = window.matchMedia('(hover: none)')
    const update = () => setTouch(query.matches)
    update()
    query.addEventListener('change', update)
    return () => query.removeEventListener('change', update)
  }, [])
  useEffect(() => {
    if (!hidden || hovered || focused || compact) return
    const timer = window.setTimeout(() => setCompact(true), reduced ? 0 : 240)
    return () => window.clearTimeout(timer)
  }, [hidden, hovered, focused, compact, reduced])
  const mode: MoneyPrivacyMode = !hidden ? 'public' : compact ? 'private-compact' : 'private-wide'
  return (
    <div
      className="account-balance-privacy min-w-0"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => {
        setHovered(false)
        pointerActivation.current = false
      }}
      onPointerDownCapture={(event) => {
        // Motion synthesizes pointer presses with no pointerType for Enter.
        if (!event.pointerType) return
        pointerActivation.current = true
        setFocused(false)
      }}
      onPointerUpCapture={() => {
        pointerActivation.current = false
      }}
      onPointerCancelCapture={() => {
        pointerActivation.current = false
      }}
      onFocusCapture={(event) => {
        setFocused(!pointerActivation.current && event.target.matches(':focus-visible'))
      }}
      onKeyDownCapture={() => {
        pointerActivation.current = false
        setFocused(true)
      }}
      onBlurCapture={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) {
          pointerActivation.current = false
          setFocused(false)
        }
      }}
    >
      <div className="vestry-type-small opacity-80">Balance</div>
      <div className="relative mt-1 flex items-center gap-4">
        <div
          className={cn(
            'vestry-type-money',
            typography === 'kpi' ? OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME : 'leading-tight'
          )}
          style={typography === 'card' ? { fontSize: 'clamp(16px, 7cqi, 24px)' } : undefined}
        >
          {animated && !hidden ? (
            <span
              className="inline-flex items-baseline"
              aria-label={`${account.current_balance.toLocaleString('en-HK', currencyMoneyOptions(account.currency_code))} ${account.currency_code}`}
            >
              <span aria-hidden className="inline-flex items-end" style={{ perspective: 320 }}>
                <AnimatedAmountCharacters
                  text={account.current_balance.toLocaleString(
                    'en-HK',
                    currencyMoneyOptions(account.currency_code)
                  )}
                  style={{
                    display: 'inline-block',
                    fontSize: 'inherit',
                    fontFamily: 'inherit',
                    fontWeight: 'inherit',
                    letterSpacing: 'inherit',
                    lineHeight: 1,
                    transformOrigin: 'center bottom',
                  }}
                />
              </span>
              <span className="ml-1.5 text-[0.6em] font-normal">{account.currency_code}</span>
            </span>
          ) : (
            <MoneyParts
              amount={account.current_balance}
              currency={account.currency_code}
              options={currencyMoneyOptions(account.currency_code)}
              privacyMode={mode}
              className={typography === 'kpi' ? 'tabular-nums' : undefined}
              minorClassName={typography === 'kpi' ? 'opacity-50' : undefined}
            />
          )}
        </div>
        <motion.button
          type="button"
          aria-label={`${hidden ? 'Show' : 'Hide'} balance for ${account.name}`}
          aria-pressed={hidden}
          data-privacy-toggle-visible={active}
          initial={false}
          animate={{ opacity: active ? 1 : 0, scale: active || reduced ? 1 : 0.6 }}
          transition={
            reduced
              ? { duration: 0 }
              : {
                  opacity: { duration: 0.18, ease: 'easeOut' },
                  scale: { type: 'spring', stiffness: 500, damping: 28, mass: 0.4 },
                }
          }
          whileHover={{ backgroundColor: 'rgba(255,255,255,0.25)' }}
          whileTap={reduced ? undefined : { scale: 0.92 }}
          onClick={() => {
            setHidden((value) => !value)
            setCompact(false)
          }}
          className="relative flex size-7 shrink-0 items-center justify-center overflow-hidden rounded-full border border-white/20 bg-white/10 p-0 focus-visible:outline-2 focus-visible:outline-offset-2"
          style={{ pointerEvents: active ? 'auto' : 'none', boxShadow: 'none' }}
        >
          <AnimatePresence initial={false} mode="popLayout">
            <motion.span
              key={hidden ? 'show' : 'hide'}
              className="absolute flex items-center justify-center"
              initial={{ y: reduced ? 0 : 10, opacity: 0, filter: reduced ? 'none' : 'blur(3px)' }}
              animate={{ y: 0, opacity: 1, filter: 'blur(0px)' }}
              exit={{ y: reduced ? 0 : -10, opacity: 0, filter: reduced ? 'none' : 'blur(3px)' }}
              transition={
                reduced
                  ? { duration: 0 }
                  : {
                      x: { type: 'spring', stiffness: 500, damping: 28, mass: 0.35 },
                      opacity: { duration: 0.15, ease: 'easeOut' },
                      filter: { duration: 0.2, ease: 'easeOut' },
                    }
              }
            >
              <HugeiconsIcon icon={hidden ? ViewIcon : ViewOffIcon} size={16} aria-hidden />
            </motion.span>
          </AnimatePresence>
        </motion.button>
      </div>
    </div>
  )
}
