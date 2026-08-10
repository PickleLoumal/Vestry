import { ArrowDownLeft01Icon, ArrowUpRight01Icon } from '@/components/common/sharpArrowIcons'
import { GoalFundingArchiveDialog } from '@/components/goals/GoalFundingArchiveDialog'
import type { GoalFunding, GoalFundsDirection } from '@/components/goals/api'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import { TransactionEditorDialog } from '@/components/transactions/TransactionEditorDialog'
import type { AccountOption } from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { Archive03Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMemo, useState } from 'react'
import { useOutletContext } from 'react-router'

type FundedGoalForActions = {
  id: string
  lifecycle_state: string
  definition: { title: string }
  funding: GoalFunding
}

function goalFundingAccountOption(funding: GoalFunding): AccountOption {
  return {
    id: funding.funding_account.id,
    name: funding.funding_account.name,
    type: 'asset',
    currency_code: funding.funding_account.currency_code,
    current_balance: Number(funding.current_amount),
    card_network: 'generic',
  }
}

export function GoalFundingActions({ goal }: { goal: FundedGoalForActions }) {
  const [dialog, setDialog] = useState<GoalFundsDirection | 'archive' | null>(null)
  const layoutContext = useOutletContext<AppLayoutChatOutletContext | null>()
  const fundingAccount = useMemo(() => goalFundingAccountOption(goal.funding), [goal.funding])

  if (goal.lifecycle_state === 'archived') return null

  const isContribution = dialog === 'contribution'
  const transferOpen = dialog === 'contribution' || dialog === 'release'

  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" size="sm" onClick={() => setDialog('contribution')}>
          <HugeiconsIcon icon={ArrowDownLeft01Icon} size={14} strokeWidth={1.7} aria-hidden />
          Add funds
        </Button>
        <Button type="button" size="sm" variant="outline" onClick={() => setDialog('release')}>
          <HugeiconsIcon icon={ArrowUpRight01Icon} size={14} strokeWidth={1.7} aria-hidden />
          Release funds
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          onClick={() => setDialog('archive')}
          className="text-zinc-500"
        >
          <HugeiconsIcon icon={Archive03Icon} size={14} strokeWidth={1.7} aria-hidden />
          Archive
        </Button>
      </div>

      <TransactionEditorDialog
        open={transferOpen}
        categories={[]}
        initialType="transfer"
        initialSourceAccountId={isContribution ? null : fundingAccount.id}
        initialDestinationAccountId={isContribution ? fundingAccount.id : null}
        initialDescription={
          isContribution
            ? `Add funds to ${goal.definition.title}`
            : `Release funds from ${goal.definition.title}`
        }
        additionalAccounts={[fundingAccount]}
        lockType
        lockSourceAccount={!isContribution}
        lockDestinationAccount={isContribution}
        fxRates={layoutContext?.marketData?.fx_rates}
        fxRatesLoading={layoutContext?.marketLoading ?? false}
        onOpenChange={(open) => {
          if (!open) setDialog(null)
        }}
      />

      {dialog === 'archive' ? (
        <GoalFundingArchiveDialog goal={goal} onClose={() => setDialog(null)} />
      ) : null}
    </>
  )
}
