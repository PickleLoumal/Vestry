import { ArrowDownLeft01Icon } from '@/components/common/sharpArrowIcons'
import { GoalFundingArchiveDialog } from '@/components/goals/GoalFundingArchiveDialog'
import {
  type GoalFunding,
  type GoalFundsDirection,
  useMoveGoalFunds,
  usePreviewGoalFunds,
} from '@/components/goals/api'
import { createGoalCommandIdempotencyKey } from '@/components/goals/goalCommand'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import { TransactionEditorDialog } from '@/components/transactions/TransactionEditorDialog'
import type {
  AccountOption,
  TransactionCreateRequest,
  TransactionCreateResponse,
} from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
  VestrySelectionMenuSeparator,
} from '@/components/ui/vestry-selection-menu'
import { MoreHorizontalIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMemo, useRef, useState } from 'react'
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

export function GoalFundingActions({
  goal,
  onChangeBinding,
  onRemoveBinding,
}: {
  goal: FundedGoalForActions
  onChangeBinding?: () => void
  onRemoveBinding?: () => void
}) {
  const [dialog, setDialog] = useState<GoalFundsDirection | 'archive' | null>(null)
  const [menuOpen, setMenuOpen] = useState(false)
  const commandKeyRef = useRef<string | null>(null)
  const layoutContext = useOutletContext<AppLayoutChatOutletContext | null>()
  const fundingAccount = useMemo(() => goalFundingAccountOption(goal.funding), [goal.funding])

  const isContribution = dialog === 'contribution'
  const transferOpen = dialog === 'contribution' || dialog === 'release'
  const transferDirection: GoalFundsDirection = isContribution ? 'contribution' : 'release'
  const previewFunds = usePreviewGoalFunds(goal.id, transferDirection)
  const moveFunds = useMoveGoalFunds(goal.id, transferDirection)

  if (goal.lifecycle_state === 'archived') return null
  const openTransfer = (direction: GoalFundsDirection) => {
    commandKeyRef.current = createGoalCommandIdempotencyKey(direction, goal.id)
    setDialog(direction)
  }
  const createGoalTransfer = async (
    request: TransactionCreateRequest
  ): Promise<TransactionCreateResponse> => {
    const counterpartyAccountId = isContribution
      ? request.source_account_id
      : request.destination_account_id
    if (!counterpartyAccountId) throw new Error('Choose a transfer account.')
    const quote = await previewFunds.mutateAsync({
      account_id: counterpartyAccountId,
      amount: String(request.amount),
      ...(request.settled_amount != null ? { settled_amount: String(request.settled_amount) } : {}),
    })
    commandKeyRef.current ??= createGoalCommandIdempotencyKey(transferDirection, goal.id)
    const result = await moveFunds.mutateAsync({
      write_payload: quote.write_payload,
      idempotency_key: commandKeyRef.current,
    })
    commandKeyRef.current = null
    return { success: result.success, message: result.message }
  }
  const runSecondaryAction = (action: () => void) => {
    setMenuOpen(false)
    action()
  }

  return (
    <>
      <div className="flex flex-wrap items-center gap-1.5">
        <Button type="button" size="sm" onClick={() => openTransfer('contribution')}>
          <HugeiconsIcon icon={ArrowDownLeft01Icon} size={14} strokeWidth={1.7} aria-hidden />
          Add funds
        </Button>
        <Popover open={menuOpen} onOpenChange={setMenuOpen}>
          <PopoverTrigger asChild>
            <Button
              type="button"
              size="icon-sm"
              variant="ghost"
              className="text-zinc-400 hover:text-zinc-900"
              aria-label="More funding actions"
            >
              <HugeiconsIcon icon={MoreHorizontalIcon} size={14} strokeWidth={1.7} aria-hidden />
            </Button>
          </PopoverTrigger>
          <VestrySelectionMenuContent align="start" sideOffset={6} className="w-40 pt-1 pb-1">
            <VestrySelectionMenuOption
              label="Release funds"
              selected={false}
              showCheck={false}
              onSelect={() => runSecondaryAction(() => openTransfer('release'))}
            />
            {onChangeBinding || onRemoveBinding ? (
              <>
                <VestrySelectionMenuSeparator className="my-1.5" />
                {onChangeBinding ? (
                  <VestrySelectionMenuOption
                    label="Change binding"
                    selected={false}
                    showCheck={false}
                    onSelect={() => runSecondaryAction(onChangeBinding)}
                  />
                ) : null}
                {onRemoveBinding ? (
                  <VestrySelectionMenuOption
                    label="Remove binding"
                    selected={false}
                    showCheck={false}
                    onSelect={() => runSecondaryAction(onRemoveBinding)}
                  />
                ) : null}
              </>
            ) : null}
            <VestrySelectionMenuSeparator className="my-1.5" />
            <VestrySelectionMenuOption
              label="Archive"
              selected={false}
              showCheck={false}
              className="text-red-600 hover:bg-red-50 hover:text-red-700"
              onSelect={() => runSecondaryAction(() => setDialog('archive'))}
            />
          </VestrySelectionMenuContent>
        </Popover>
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
        createRequest={createGoalTransfer}
        onOpenChange={(open) => {
          if (!open) {
            commandKeyRef.current = null
            setDialog(null)
          }
        }}
      />

      {dialog === 'archive' ? (
        <GoalFundingArchiveDialog goal={goal} onClose={() => setDialog(null)} />
      ) : null}
    </>
  )
}
