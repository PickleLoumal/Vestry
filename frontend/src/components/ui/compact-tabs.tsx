import { cn } from '@/lib/utils'
import type { ReactNode } from 'react'
import { Tabs, TabsList, TabsTrigger } from './tabs'

export interface CompactTabOption {
  value: string
  label: ReactNode
  ariaLabel?: string
}

interface CompactTabsProps {
  value: string
  onValueChange: (value: string) => void
  options: readonly CompactTabOption[]
  ariaLabel: string
  className?: string
  animated?: boolean
}

export function CompactTabs({
  value,
  onValueChange,
  options,
  ariaLabel,
  className,
  animated = true,
}: CompactTabsProps) {
  return (
    <Tabs value={value} onValueChange={onValueChange} className={cn('w-full sm:w-auto', className)}>
      <TabsList
        aria-label={ariaLabel}
        className="inline-flex h-8 overflow-hidden rounded-[10px] border-0 bg-[#F7F7F7] p-0.5 shadow-[0_1px_2px_rgba(0,0,0,0.018),0_3px_8px_rgba(0,0,0,0.018)]"
      >
        {options.map((option) => (
          <TabsTrigger
            key={option.value}
            value={option.value}
            aria-label={option.ariaLabel}
            className={cn(
              'min-h-7 min-w-16 rounded-[8px] px-2.5 text-[11px] font-normal text-zinc-500 data-[state=active]:bg-white data-[state=active]:text-zinc-900 data-[state=active]:shadow-[0_1px_2px_rgba(0,0,0,0.03),0_5px_12px_rgba(0,0,0,0.03)]',
              animated
                ? 'transition-[background-color,color,box-shadow] duration-200 ease-[cubic-bezier(0.2,0,0,1)]'
                : 'transition-none'
            )}
          >
            {option.label}
          </TabsTrigger>
        ))}
      </TabsList>
    </Tabs>
  )
}
