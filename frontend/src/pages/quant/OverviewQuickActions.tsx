import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import { AccountTransactionCreateForm } from '@/components/transactions/AccountTransactionCreateForm'
import type { TransactionType } from '@/components/transactions/types'
import { MetricCard } from '@/components/ui/MetricCard'
import { VestryLightDialogContent } from '@/components/ui/VestryLightDialog'
import { Dialog } from '@/components/ui/dialog'
import { useCategories } from '@/features/categories/hooks'
import { cn } from '@/lib/utils'
import {
  ArrowDownLeft01Icon,
  ArrowLeftRightIcon,
  ArrowUpRight01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useState } from 'react'
import { useOutletContext } from 'react-router'
import { OverviewSectionTitle } from './OverviewSectionTitle'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from './overviewCardSurface'

const QUICK_ACTIONS = [
  { type: 'expense', label: 'Expense', icon: ArrowUpRight01Icon },
  { type: 'income', label: 'Income', icon: ArrowDownLeft01Icon },
  { type: 'transfer', label: 'Transfer', icon: ArrowLeftRightIcon },
] as const satisfies readonly { type: TransactionType; label: string; icon: unknown }[]

export interface OverviewQuickActionsProps {
  className?: string
}

/**
 * Overview entry point into the same create composer the Transactions page
 * uses, with the transaction type preselected per action.
 */
export function OverviewQuickActions({ className }: OverviewQuickActionsProps) {
  const [draftType, setDraftType] = useState<TransactionType | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const categoriesQuery = useCategories()
  const layoutContext = useOutletContext<AppLayoutChatOutletContext | null>()

  const closeDraft = () => {
    setIsSubmitting(false)
    setDraftType(null)
  }

  return (
    <>
      <section aria-label="Quick actions" className={className}>
        <OverviewSectionTitle id="overview-quick-actions-heading">
          Quick actions
        </OverviewSectionTitle>
        <MetricCard
          padding="md"
          aria-labelledby="overview-quick-actions-heading"
          className={OVERVIEW_OUTER_CARD_SHADOW_CLASS}
        >
          <div className="grid grid-cols-3 gap-2">
            {QUICK_ACTIONS.map((action) => (
              <button
                key={action.type}
                type="button"
                onClick={() => {
                  setIsSubmitting(false)
                  setDraftType(action.type)
                }}
                className={cn(
                  'flex min-w-0 flex-col items-center justify-center gap-2 rounded-[12px] bg-zinc-100 px-2 py-3',
                  'text-[13px] font-medium text-zinc-700 transition-colors',
                  'hover:bg-zinc-200/80 hover:text-zinc-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400'
                )}
              >
                <HugeiconsIcon
                  icon={action.icon}
                  size={16}
                  strokeWidth={1.8}
                  className="shrink-0 text-zinc-500"
                  aria-hidden
                />
                <span className="truncate">{action.label}</span>
              </button>
            ))}
          </div>
        </MetricCard>
      </section>

      <Dialog
        open={draftType !== null}
        onOpenChange={(open) => {
          if (!open) {
            if (isSubmitting) return
            setDraftType(null)
          }
        }}
      >
        <VestryLightDialogContent
          onEscapeKeyDown={(event) => {
            if (isSubmitting) event.preventDefault()
          }}
          onPointerDownOutside={(event) => {
            if (isSubmitting) event.preventDefault()
          }}
          onOpenAutoFocus={(event) => {
            event.preventDefault()
            document.getElementById('new-transaction-amount')?.focus()
          }}
          className="flex h-[480px] min-h-[480px] max-h-[calc(100vh-2rem)] flex-col overflow-visible has-[[data-transaction-type=transfer]]:h-[672px] has-[[data-transaction-type=transfer]]:min-h-[672px]"
        >
          {draftType ? (
            <AccountTransactionCreateForm
              key={draftType}
              categories={categoriesQuery.data?.items ?? []}
              initialType={draftType}
              fxRates={layoutContext?.marketData?.fx_rates}
              fxRatesLoading={layoutContext?.marketLoading ?? false}
              onCancel={closeDraft}
              onCreated={closeDraft}
              onSubmittingChange={setIsSubmitting}
            />
          ) : null}
        </VestryLightDialogContent>
      </Dialog>
    </>
  )
}
