import { ArrowDown02Icon, ArrowUp02Icon } from '@/components/common/sharpArrowIcons'
import { GoalFundingArchiveDialog } from '@/components/goals/GoalFundingArchiveDialog'
import {
  type Goal,
  type GoalFunding,
  type GoalFundsDirection,
  useMoveGoalFunds,
  usePreviewGoalFunds,
  useSetGoalFundingBalanceInclusion,
} from '@/components/goals/api'
import { createGoalCommandIdempotencyKey, goalExpectedState } from '@/components/goals/goalCommand'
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
import {
  Archive02Icon,
  Link02Icon,
  MoreHorizontalIcon,
  Unlink02Icon,
  Wallet01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ReactElement, useMemo, useRef, useState } from 'react'
import { useOutletContext } from 'react-router'

type FundedGoalForActions = Pick<Goal, 'id' | 'lifecycle_state'> & {
  definition: Pick<Goal['definition'], 'id' | 'title'>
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

function fundingActionErrorMessage(error: unknown): string | null {
  if (!error) return null
  return error instanceof Error ? error.message : String(error)
}

export function GoalFundingManagementMenu({
  goal,
  trigger,
  onChangeBinding,
  onRemoveBinding,
}: {
  goal: FundedGoalForActions
  trigger: ReactElement
  onChangeBinding?: () => void
  onRemoveBinding?: () => void
}) {
  const [menuOpen, setMenuOpen] = useState(false)
  const [archiveOpen, setArchiveOpen] = useState(false)
  const balanceInclusion = useSetGoalFundingBalanceInclusion(goal.id)
  const runSecondaryAction = (action: () => void) => {
    setMenuOpen(false)
    action()
  }
  const toggleBalanceInclusion = () => {
    setMenuOpen(false)
    balanceInclusion.mutate({
      include_account_balance: !goal.funding.include_account_balance,
      expected_state: goalExpectedState(goal),
      idempotency_key: createGoalCommandIdempotencyKey('balance-inclusion', goal.id),
    })
  }

  return (
    <>
      <Popover open={menuOpen} onOpenChange={setMenuOpen}>
        <PopoverTrigger asChild>{trigger}</PopoverTrigger>
        <VestrySelectionMenuContent
          align="start"
          sideOffset={6}
          className="w-64 max-w-[calc(100vw-2rem)] py-1.5"
          aria-label="Funding account actions"
        >
          {goal.funding.funding_mode === 'existing' ? (
            <>
              <VestrySelectionMenuOption
                label="Include account balance"
                icon={<HugeiconsIcon icon={Wallet01Icon} size={16} strokeWidth={1.7} aria-hidden />}
                selected={goal.funding.include_account_balance}
                disabled={balanceInclusion.isPending}
                onSelect={toggleBalanceInclusion}
              />
              <VestrySelectionMenuSeparator className="my-1" />
            </>
          ) : null}
          {onChangeBinding || onRemoveBinding ? (
            <>
              {onChangeBinding ? (
                <VestrySelectionMenuOption
                  label="Change account"
                  icon={<HugeiconsIcon icon={Link02Icon} size={16} strokeWidth={1.7} aria-hidden />}
                  selected={false}
                  showCheck={false}
                  onSelect={() => runSecondaryAction(onChangeBinding)}
                />
              ) : null}
              {onRemoveBinding ? (
                <VestrySelectionMenuOption
                  label="Unlink account"
                  icon={
                    <HugeiconsIcon icon={Unlink02Icon} size={16} strokeWidth={1.7} aria-hidden />
                  }
                  selected={false}
                  showCheck={false}
                  onSelect={() => runSecondaryAction(onRemoveBinding)}
                />
              ) : null}
              <VestrySelectionMenuSeparator className="my-1" />
            </>
          ) : null}
          <VestrySelectionMenuOption
            label="Archive goal"
            icon={<HugeiconsIcon icon={Archive02Icon} size={16} strokeWidth={1.7} aria-hidden />}
            selected={false}
            showCheck={false}
            className="text-red-ink hover:bg-red-soft hover:text-red-ink"
            onSelect={() => runSecondaryAction(() => setArchiveOpen(true))}
          />
        </VestrySelectionMenuContent>
      </Popover>

      {fundingActionErrorMessage(balanceInclusion.error) ? (
        <p className="w-full text-xs text-red-ink" role="alert">
          {fundingActionErrorMessage(balanceInclusion.error)}
        </p>
      ) : null}

      {archiveOpen ? (
        <GoalFundingArchiveDialog goal={goal} onClose={() => setArchiveOpen(false)} />
      ) : null}
    </>
  )
}

export function GoalFundingActions({
  goal,
  onChangeBinding,
  onRemoveBinding,
  showManagementMenu = true,
}: {
  goal: FundedGoalForActions
  onChangeBinding?: () => void
  onRemoveBinding?: () => void
  showManagementMenu?: boolean
}) {
  const [dialog, setDialog] = useState<GoalFundsDirection | null>(null)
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
  return (
    <>
      <div className="flex flex-wrap items-center gap-1">
        <Button
          type="button"
          size="sm"
          variant="default"
          className="vestry-type-small"
          onClick={() => openTransfer('contribution')}
        >
          <HugeiconsIcon
            icon={ArrowDown02Icon}
            size={16}
            strokeWidth={1.7}
            data-icon="inline-start"
            aria-hidden
          />
          Deposit
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className="vestry-type-small"
          onClick={() => openTransfer('release')}
        >
          <HugeiconsIcon
            icon={ArrowUp02Icon}
            size={16}
            strokeWidth={1.7}
            data-icon="inline-start"
            aria-hidden
          />
          Withdraw
        </Button>
        {showManagementMenu ? (
          <GoalFundingManagementMenu
            goal={goal}
            onChangeBinding={onChangeBinding}
            onRemoveBinding={onRemoveBinding}
            trigger={
              <Button type="button" size="sm" variant="ghost" aria-label="More funding actions">
                <HugeiconsIcon
                  icon={MoreHorizontalIcon}
                  size={16}
                  strokeWidth={1.7}
                  data-icon="inline-start"
                  aria-hidden
                />
                Manage
              </Button>
            }
          />
        ) : null}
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
    </>
  )
}
