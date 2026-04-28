import { ChevronRight, HelpCircle } from 'lucide-react'

import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import type { InstallmentResponse } from '@/shared/api/generated/model'
import { formatMoney, getCurrencySymbol } from './utils'

interface InstallmentCardsProps {
  installments: InstallmentResponse[]
  accountNameById: Map<string, string>
  onEdit?: (installment: InstallmentResponse) => void
}

/**
 * Grid of cards displaying installments.
 */
export function InstallmentCards({ installments, accountNameById, onEdit }: InstallmentCardsProps) {
  if (installments.length === 0) return null

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 xl:grid-cols-3">
      {installments.map((plan) => {
        const isActive = (plan.status ?? 'active') === 'active'
        const accountName = accountNameById.get(plan.account_id) ?? '—'
        const currency = plan.currency

        const billedAmount = plan.installments_paid * plan.installment_amount
        const remainingAmount =
          (plan.installments_total - plan.installments_paid) * plan.installment_amount
        const progress =
          plan.installments_total > 0 ? (plan.installments_paid / plan.installments_total) * 100 : 0

        return (
          <Card
            key={plan.id}
            className={cn(
              'flex flex-col gap-4 border-zinc-200 bg-white p-5 shadow-none transition-opacity hover:border-zinc-300 sm:p-6',
              !isActive && 'opacity-60'
            )}
          >
            {/* Header */}
            <div className="flex items-start justify-between gap-4">
              <div className="flex min-w-0 flex-col gap-1.5">
                <h3 className="truncate text-base font-medium tracking-tight text-zinc-900">
                  {plan.name}
                </h3>
                <p className="text-[13px] text-zinc-600">Installment plan</p>
              </div>
              {onEdit ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="h-7 px-2 text-xs shadow-none"
                  onClick={() => onEdit(plan)}
                >
                  Edit
                </Button>
              ) : null}
            </div>

            {/* Account Info */}
            <div className="flex items-center gap-3 py-2">
              <div className="flex min-w-0 flex-1 flex-col justify-center gap-1">
                <span className="truncate text-[14px] font-medium text-zinc-900">
                  {accountName}
                </span>
                <span className="truncate text-[13px] text-zinc-500">Balance installment</span>
              </div>
              <ChevronRight className="h-6 w-6 shrink-0 text-zinc-400" />
            </div>

            {/* Progress Section */}
            <div className="flex flex-col gap-2.5 mt-2">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5 text-[14px] font-medium text-zinc-800">
                  Progress
                  <TooltipProvider delayDuration={250}>
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <button
                          type="button"
                          className="text-zinc-500 hover:text-zinc-700 outline-none"
                        >
                          <HelpCircle className="h-4 w-4" />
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
            <div className="flex items-center justify-between pt-4 mt-1">
              <div className="flex flex-col gap-2">
                <span className="text-[13px] font-medium text-zinc-500">Booked amount</span>
                <span className="text-[15px] font-medium tabular-nums text-zinc-900">
                  {formatMoney(billedAmount, currency, 2).replace(
                    `${getCurrencySymbol(currency)} `,
                    ''
                  )}{' '}
                  {currency}
                </span>
              </div>
              <div className="flex flex-col items-end gap-2">
                <span className="text-[13px] font-medium text-zinc-500">Remaining amount</span>
                <span className="text-[15px] font-medium tabular-nums text-zinc-900">
                  {formatMoney(remainingAmount, currency, 2).replace(
                    `${getCurrencySymbol(currency)} `,
                    ''
                  )}{' '}
                  {currency}
                </span>
              </div>
            </div>
          </Card>
        )
      })}
    </div>
  )
}
