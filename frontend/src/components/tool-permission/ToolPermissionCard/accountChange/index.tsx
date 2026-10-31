import { AccountCardInteractive } from '@/components/accounts/AccountCardInteractive'
import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { AccountConfirmationSummary } from '@/components/accounts/AccountConfirmationSummary'
import { VestryAccountPill } from '@/components/accounts/VestryAccountPill'
import { VestryCard } from '@/components/ui/VestryCard'
import { normalizeOpeningBalanceForAccountType } from '@/pages/AccountsPage/accountSemantics'
import type { AccountCreateRequest, AccountResponse } from '@/shared/api'
import { useState } from 'react'
import type { ProposalItemView } from '../../proposals/types'
import { ProposalStatusPill } from '../shared/ProposalStatusPill'
import { proposalStatusLabel } from '../shared/statusLabels'

function fieldRows(fields: Record<string, unknown>, prefix = ''): [string, string][] {
  return Object.entries(fields).flatMap(([key, value]) => {
    const label = `${prefix}${key.replaceAll('_', ' ')}`
    if (value !== null && typeof value === 'object' && !Array.isArray(value)) {
      return fieldRows(value as Record<string, unknown>, `${label} · `)
    }
    return [
      [
        label,
        value === null
          ? 'Clear'
          : typeof value === 'boolean'
            ? value
              ? 'Yes'
              : 'No'
            : String(value),
      ],
    ]
  })
}

export function AccountChangeProposal({
  item,
  status: proposalStatus = item.status,
}: { item: ProposalItemView; status?: string }) {
  const [cardExpanded, setCardExpanded] = useState(false)
  const { action, fields } = item.current_revision.payload
  const name = String(item.current_revision.details.account_name ?? '')
  const savedAccount = item.execution_result?.account as AccountResponse | undefined
  const id = String(
    savedAccount?.id || item.current_revision.payload.account_id || `proposal-${item.item_id}`
  )
  const network = (item.current_revision.details.card_network ??
    'generic') as AccountResponse['card_network']
  const last4 = item.current_revision.details.card_last4 as string | null
  const status =
    proposalStatus === 'pending' ? null : (
      <div className="flex justify-end">
        {proposalStatus === 'approved' || proposalStatus === 'rejected' ? (
          <ProposalStatusPill status={proposalStatus} />
        ) : (
          <output className="vestry-type-small text-muted-foreground">
            {proposalStatusLabel(proposalStatus)}
          </output>
        )}
      </div>
    )
  if (action === 'create') {
    const account = fields as AccountCreateRequest
    return (
      <section aria-label="Account change details" className="w-full [container-type:inline-size]">
        <div className="grid grid-cols-1 items-start gap-6 py-4 @[42rem]:grid-cols-[22rem_minmax(0,1fr)] @[42rem]:gap-8">
          <div className="vestry-type-normal w-full max-w-[22rem]">
            <AccountCardInteractive
              artworkOnly
              account={{
                id,
                name: account.name,
                type: account.account_type ?? 'asset',
                currency_code: account.currency_code,
                current_balance:
                  savedAccount?.current_balance ??
                  normalizeOpeningBalanceForAccountType(
                    account.account_type ?? 'asset',
                    Number(account.opening_balance ?? 0)
                  ),
                is_liquid:
                  (account.account_type ?? 'asset') === 'asset' && (account.is_liquid ?? true),
                include_net_worth: account.include_net_worth ?? true,
                card_network: account.card_network ?? 'generic',
                card_last4: account.card_last4?.padEnd(4, '•') ?? '••••',
              }}
              expanded={cardExpanded}
              onExpandedChange={setCardExpanded}
            />
          </div>
          <div className="flex min-w-0 flex-col gap-4">
            {status}
            <AccountConfirmationSummary account={account} />
          </div>
        </div>
      </section>
    )
  }
  const actionLabel = action === 'update' ? 'Update account' : 'Delete account'
  return (
    <VestryCard>
      <section aria-label="Account change details" className="flex flex-col gap-4">
        <div className="flex items-center justify-between gap-4">
          <VestryAccountPill
            variant="account"
            size="sm"
            accountName={name}
            network={network}
            cardLast4={last4}
            leading={
              <AccountCardThumbnail account={{ id, name, card_network: network }} width={24} />
            }
          />
          <div className="flex shrink-0 items-center gap-3">
            <span className="text-sm text-muted-foreground">{actionLabel}</span>
            {status}
          </div>
        </div>
        {action === 'delete' ? (
          <p className="text-sm text-muted-foreground">
            Delete this account. Accounts with financial history or active dependencies cannot be
            deleted.
          </p>
        ) : (
          <dl className="flex flex-col gap-2">
            {fieldRows((fields ?? {}) as Record<string, unknown>).map(([label, value]) => (
              <div key={label} className="flex justify-between gap-4 text-sm">
                <dt className="capitalize text-muted-foreground">{label}</dt>
                <dd className="text-right tabular-nums">{value}</dd>
              </div>
            ))}
          </dl>
        )}
      </section>
    </VestryCard>
  )
}
