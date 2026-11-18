import { InstallmentProgressRing } from '@/components/installments/InstallmentProgressRing'

export function statementPaymentProgress(amount: number | null, statementAmount: number | null) {
  const percent =
    amount != null && statementAmount != null && statementAmount > 0
      ? (amount / statementAmount) * 100
      : null
  const label =
    percent == null ? '—' : `${percent.toLocaleString('en-HK', { maximumFractionDigits: 1 })}%`
  return { amount, percent, label }
}

export function StatementPaymentProgress({
  progress,
  className,
  size = 14,
  radius = 5.5,
  indicatorClassName,
}: {
  progress: ReturnType<typeof statementPaymentProgress>
  className?: string
  size?: number
  radius?: number
  indicatorClassName?: string
}) {
  return (
    <span
      className={className}
      aria-label="Payment as percentage of statement amount"
      title="Cycle payments / statement amount"
    >
      <InstallmentProgressRing
        current={progress.percent ?? 0}
        total={100}
        size={size}
        radius={radius}
        indicatorClassName={indicatorClassName}
      />
      {progress.label}
    </span>
  )
}
