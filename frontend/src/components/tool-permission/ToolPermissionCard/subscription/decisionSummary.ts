import type { AccountOption } from '@/components/transactions/types'
import type { ProposalItemView } from '../../proposals/types'
import { asRecord } from '../shared/formatters'
import { buildSubscriptionDisplayModel, subscriptionResultingRaw } from './displayModel'
import { subscriptionActionLabel } from './index'

function actionLabel(item: ProposalItemView): string {
  if (item.action_type === 'update_subscription') {
    const details = item.current_revision.details
    const payload = item.current_revision.payload
    const requested = asRecord(payload.patch).active ?? payload.active
    const active = requested ?? asRecord(details.after).active
    const before = asRecord(details.before).active ?? asRecord(details.current_subscription).active
    const changed = typeof before === 'boolean' ? active !== before : typeof requested === 'boolean'
    if (changed && active === false) return 'Pause'
    if (changed && active === true) return 'Resume'
  }
  return subscriptionActionLabel(item.action_type)
}

export function subscriptionDecisionSummary(items: ProposalItemView[], accounts: AccountOption[]) {
  const pending = items.filter((item) => item.status === 'pending')
  const subjects = pending.map(
    (item) => `${actionLabel(item)} ${buildSubscriptionDisplayModel(item).name}`
  )
  if (pending.length !== 1) {
    return {
      message: `Apply ${pending.length} subscription changes`,
      detail: subjects.join(' · '),
      count: pending.length,
    }
  }
  const item = pending[0]
  const { hero } = buildSubscriptionDisplayModel(item)
  const amount = hero.after
    ? `${hero.before ? `${hero.before} → ` : ''}${hero.after}${hero.cadence}`
    : null
  const accountId = subscriptionResultingRaw(item, 'account_id')
  const account = accounts.find((candidate) => candidate.id === accountId)
  const details = item.current_revision.details
  const displaySources = [asRecord(details.after), asRecord(details.current_subscription), details]
  const savedAccountName = displaySources.find(
    (source) => typeof source.account_display === 'string'
  )?.account_display
  const accountName = account
    ? `${account.name}${account.card_last4 ? ` ···· ${account.card_last4}` : ''}`
    : typeof savedAccountName === 'string'
      ? savedAccountName
      : null
  return {
    message: subjects[0],
    detail: [amount, accountName].filter(Boolean).join(' · '),
    count: 1,
  }
}
