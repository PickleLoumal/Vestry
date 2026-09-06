import { MoneyParts } from '@/components/common/MoneyParts'
import { MetricCard } from '@/components/ui/MetricCard'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import type { InstallmentResponse } from '@/shared/api/generated/model'
import { HelpCircleIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { currencyMinorUnits } from './installmentPolicy'
import { bookedAmount, outstandingAmount } from './utils'

interface InstallmentCardsProps {
  installments: InstallmentResponse[]
  accountNameById: Map<string, string>
  onOpenDetails: (installment: InstallmentResponse) => void
}

/**
 * Grid of cards displaying installments.
 */
export function InstallmentCards({
  installments,
  accountNameById,
  onOpenDetails,
}: InstallmentCardsProps) {
  if (installments.length === 0) return null

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 xl:grid-cols-3">
      {installments.map((plan) => {
        const isActive = (plan.status ?? 'active') === 'active'
        const accountName = accountNameById.get(plan.account_id) ?? '—'
        const currency = plan.currency
        const fractionDigits = currencyMinorUnits(currency)

        const billedAmount = bookedAmount(plan)
        const remainingAmount = outstandingAmount(plan)
        const progress =
          plan.installments_total > 0 ? (plan.installments_paid / plan.installments_total) * 100 : 0

        return (
          <MetricCard
            key={plan.id}
            className={cn(
              'cursor-pointer overflow-visible transition-[opacity,box-shadow] hover:shadow-[0_0_0_1px_rgba(0,0,0,0.035),0_2px_4px_-2px_rgba(0,0,0,0.06),0_14px_28px_-20px_rgba(0,0,0,0.22)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-offset-2',
              !isActive && 'opacity-60'
            )}
            contentClassName="relative flex flex-col gap-4 p-5 sm:p-6"
          >
            <button
              type="button"
              aria-label={`View details for ${plan.name}`}
              aria-haspopup="dialog"
              className="absolute inset-0 z-0 rounded-[18px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-offset-2"
              onClick={() => onOpenDetails(plan)}
            />

            {/* Header */}
            <h3 className="pointer-events-none relative z-10 truncate text-base font-medium tracking-tight text-zinc-900">
              {plan.name}
            </h3>

            {/* Account Info */}
            <div className="pointer-events-none relative z-10 flex items-center gap-3 py-2">
              <div className="flex min-w-0 flex-1 items-center">
                <span className="truncate text-[14px] font-medium text-zinc-900">
                  {accountName}
                </span>
              </div>
            </div>

            {/* Progress Section */}
            <div className="pointer-events-none relative z-10 mt-2 flex flex-col gap-2.5">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5 text-[14px] font-medium text-zinc-800">
                  Progress
                  <TooltipProvider delayDuration={250}>
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <button
                          type="button"
                          aria-label="Show progress details"
                          className="pointer-events-auto text-zinc-500 outline-none hover:text-zinc-700"
                        >
                          <HugeiconsIcon
                            icon={HelpCircleIcon}
                            size={14}
                            strokeWidth={1.6}
                            aria-hidden
                          />
                        </button>
                      </TooltipTrigger>
                      <TooltipContent side="top">
                        {plan.installments_paid} periods billed out of {plan.installments_total}{' '}
                        total
                      </TooltipContent>
                    </Tooltip>
                  </TooltipProvider>
                </div>
                <span className="text-[16px] font-medium tabular-nums text-zinc-900 tracking-tight">
                  {plan.installments_paid} / {plan.installments_total}
                </span>
              </div>

              <div className="h-1.5 w-full overflow-hidden rounded-full bg-zinc-100">
                <div
                  className="h-full rounded-full transition-[width] bg-[#0f7a73]"
                  style={{ width: `${Math.min(100, Math.max(0, progress))}%` }}
                />
              </div>
            </div>

            {/* Amount Summary */}
            <div className="pointer-events-none relative z-10 mt-1 flex items-center justify-between pt-4">
              <div className="flex flex-col gap-2">
                <span className="text-[13px] font-medium text-zinc-500">Booked amount</span>
                <span className="text-[15px] font-medium tabular-nums text-zinc-900">
                  <MoneyParts
                    amount={billedAmount}
                    currency={currency}
                    options={{
                      minimumFractionDigits: fractionDigits,
                      maximumFractionDigits: fractionDigits,
                    }}
                  />
                </span>
              </div>
              <div className="flex flex-col items-end gap-2">
                <span className="text-[13px] font-medium text-zinc-500">Remaining amount</span>
                <span className="text-[15px] font-medium tabular-nums text-zinc-900">
                  <MoneyParts
                    amount={remainingAmount}
                    currency={currency}
                    options={{
                      minimumFractionDigits: fractionDigits,
                      maximumFractionDigits: fractionDigits,
                    }}
                  />
                </span>
              </div>
            </div>
          </MetricCard>
        )
      })}
    </div>
  )
}
