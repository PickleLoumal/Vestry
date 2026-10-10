import { cn } from '@/lib/utils'
import { useState } from 'react'
import canadaFlag from './currency-assets/flag-ca.svg'
import unitedStatesFlag from './currency-assets/flag-us.svg'

const CURRENCY_FLAG_REGIONS = new Map([
  ['ANG', 'cw'],
  ['BOV', 'bo'],
  ['CHE', 'ch'],
  ['CHF', 'ch'],
  ['CHW', 'ch'],
  ['CLF', 'cl'],
  ['CNH', 'cn'],
  ['CNY', 'cn'],
  ['COU', 'co'],
  ['EUR', 'eu'],
  ['GBP', 'gb'],
  ['HKD', 'hk'],
  ['JPY', 'jp'],
  ['MXV', 'mx'],
  ['SHP', 'sh'],
  ['USD', 'us'],
  ['UYI', 'uy'],
  ['UYW', 'uy'],
  ['VES', 've'],
  ['XCD', 'ag'],
])

export function getCurrencyFlagRegion(code: string): string | null {
  const normalizedCode = code.trim().toUpperCase()
  const mapped = CURRENCY_FLAG_REGIONS.get(normalizedCode)
  if (mapped) return mapped
  if (/^[A-Z]{3}$/.test(normalizedCode)) return normalizedCode.slice(0, 2).toLowerCase()
  return null
}

export function CurrencyFlag({
  code,
  variant = 'default',
  appearance = 'default',
  className,
}: {
  code: string
  variant?: 'default' | 'small'
  appearance?: 'default' | 'picker'
  className?: string
}) {
  const normalizedCode = code.trim().toUpperCase()
  const flagRegion = getCurrencyFlagRegion(normalizedCode)
  const [failedRegion, setFailedRegion] = useState<string | null>(null)
  const showFlag = flagRegion && failedRegion !== flagRegion
  const picker = appearance === 'picker'
  const sourceFlag = picker
    ? normalizedCode === 'USD' ? unitedStatesFlag : normalizedCode === 'CAD' ? canadaFlag : null
    : null

  return (
    <span
      aria-hidden="true"
      data-currency-flag
      data-currency-flag-variant={variant}
      data-currency-flag-appearance={appearance}
      className={cn(
        'inline-flex shrink-0 items-center justify-center overflow-hidden rounded-full bg-muted font-semibold text-muted-foreground ring-1 ring-black/[0.06]',
        variant === 'small'
          ? 'size-3.5 text-[6px] shadow-[inset_0_1px_1px_rgba(255,255,255,0.8),0_1px_2px_rgba(24,24,27,0.08)]'
          : 'size-8 text-[10px] shadow-[inset_0_1px_2px_rgba(255,255,255,0.85),0_1px_4px_rgba(24,24,27,0.08)]',
        picker && 'relative overflow-visible shadow-none ring-0',
        className
      )}
    >
      {showFlag ? (
        <img
          src={sourceFlag ?? `https://flagcdn.com/w80/${flagRegion}.png`}
          srcSet={sourceFlag ? undefined : `https://flagcdn.com/w80/${flagRegion}.png 1x, https://flagcdn.com/w160/${flagRegion}.png 2x`}
          alt=""
          loading="lazy"
          draggable={false}
          className="size-full rounded-full object-cover"
          onError={() => setFailedRegion(flagRegion)}
        />
      ) : (
        normalizedCode.slice(0, 2)
      )}
      {picker ? (
        <>
          <span
            className="pointer-events-none absolute inset-0 rounded-full"
            style={{ background: 'rgba(0, 0, 0, 0.01)', boxShadow: '0px 1px 4px rgba(0, 0, 0, 0.08), inset 0px 0px 3px rgba(0, 0, 0, 0.4)' }}
          />
          <span
            className="pointer-events-none absolute rounded-full"
            style={{ width: '66.667%', height: '55.556%', left: '16.667%', top: '2.778%', background: 'linear-gradient(180deg, #FFFFFF 0%, rgba(255, 255, 255, 0) 100%)' }}
          />
        </>
      ) : null}
    </span>
  )
}
