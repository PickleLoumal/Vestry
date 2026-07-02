import { cn } from '@/lib/utils'

export function HkdAmount({
  amount,
  className = '',
}: {
  amount: string
  className?: string
}) {
  return (
    <span
      className={cn('inline-flex items-baseline gap-1 whitespace-nowrap tabular-nums', className)}
    >
      <span>{amount}</span>
      <span className="text-[0.72em] font-normal leading-none tracking-normal opacity-70">HKD</span>
    </span>
  )
}
