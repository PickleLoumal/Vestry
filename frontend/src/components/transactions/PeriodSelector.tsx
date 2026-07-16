import { type CompactTabOption, CompactTabs } from '@/components/ui/compact-tabs'
import { cn } from '@/lib/utils'
import { Calendar03Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

export type Period = '1d' | '5d' | '1m' | '6m' | 'ytd' | '1y' | '5y' | 'max' | 'custom'

const PERIOD_OPTIONS: readonly CompactTabOption[] = [
  { value: '1d', label: '1D' },
  { value: '5d', label: '5D' },
  { value: '1m', label: '1M' },
  { value: '6m', label: '6M' },
  { value: 'ytd', label: 'YTD' },
  { value: '1y', label: '1Y' },
  { value: '5y', label: '5Y' },
  { value: 'max', label: 'MAX' },
  {
    value: 'custom',
    label: <HugeiconsIcon icon={Calendar03Icon} size={15} strokeWidth={1.7} aria-hidden />,
    ariaLabel: 'Custom date range',
  },
]

interface PeriodSelectorProps {
  value: Period
  onChange: (period: Period) => void
  onCustomRequest: () => void
  className?: string
}

export function PeriodSelector({
  value,
  onChange,
  onCustomRequest,
  className,
}: PeriodSelectorProps) {
  return (
    <div className={cn('max-w-full overflow-x-auto pb-1', className)}>
      <CompactTabs
        value={value}
        onValueChange={(nextValue) => {
          if (nextValue === 'custom') {
            onCustomRequest()
            return
          }
          onChange(nextValue as Period)
        }}
        options={PERIOD_OPTIONS}
        ariaLabel="Transaction date range"
        className="w-max"
      />
    </div>
  )
}
