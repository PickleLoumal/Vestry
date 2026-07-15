import { cn } from '@/lib/utils'
import { useState } from 'react'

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
  className,
}: {
  code: string
  variant?: 'default' | 'small'
  className?: string
}) {
  const normalizedCode = code.trim().toUpperCase()
  const flagRegion = getCurrencyFlagRegion(normalizedCode)
  const [failedRegion, setFailedRegion] = useState<string | null>(null)
  const showFlag = flagRegion && failedRegion !== flagRegion

  return (
    <span
      aria-hidden="true"
      data-currency-flag
      data-currency-flag-variant={variant}
      className={cn(
        'inline-flex shrink-0 items-center justify-center overflow-hidden rounded-full bg-zinc-100 font-semibold text-zinc-500 ring-1 ring-black/[0.06]',
        variant === 'small'
          ? 'size-3.5 text-[6px] shadow-[inset_0_1px_1px_rgba(255,255,255,0.8),0_1px_2px_rgba(24,24,27,0.08)]'
          : 'size-8 text-[10px] shadow-[inset_0_1px_2px_rgba(255,255,255,0.85),0_1px_4px_rgba(24,24,27,0.08)]',
        className
      )}
    >
      {showFlag ? (
        <img
          src={`https://flagcdn.com/w80/${flagRegion}.png`}
          srcSet={`https://flagcdn.com/w80/${flagRegion}.png 1x, https://flagcdn.com/w160/${flagRegion}.png 2x`}
          alt=""
          loading="lazy"
          className="size-full object-cover"
          onError={() => setFailedRegion(flagRegion)}
        />
      ) : (
        normalizedCode.slice(0, 2)
      )}
    </span>
  )
}
