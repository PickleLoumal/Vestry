import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { AccountValueDash } from '@/components/accounts/AccountValueDash'
import { MoneyParts } from '@/components/common/MoneyParts'
import { HoldingsPieIcon } from '@/components/ui/HoldingsPieIcon'
import { HoldingsTable } from '@/components/ui/holdings-table'
import type { AccountResponse, InstallmentResponse } from '@/shared/api/generated/model'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { RepeatIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import {
  FREQUENCY_LABEL,
  bookedAmount,
  daysUntil,
  getFrequency,
  getProgressPercent,
  outstandingAmount,
} from './utils'

export function InstallmentsTable({
  installments,
  accountNameById,
  accounts = [],
  onOpenDetails,
}: {
  installments: InstallmentResponse[]
  accountNameById: Map<string, string>
  accounts?: Pick<AccountResponse, 'id' | 'name' | 'card_network'>[]
  onOpenDetails: (plan: InstallmentResponse) => void
}) {
  return (
    <HoldingsTable label="Installments table">
      <colgroup>
        {[25, 12, 15, 12, 12, 12, 12].map((width, index) => (
          <col key={index} style={{ width: `${width}%` }} />
        ))}
      </colgroup>
      <thead>
        <tr>
          <th scope="col" data-align="left">
            Name
          </th>
          <th scope="col" data-align="left">
            Frequency
          </th>
          <th scope="col">Account</th>
          <th scope="col">Progress</th>
          <th scope="col">Next payment</th>
          <th scope="col">Billed</th>
          <th scope="col">Remaining</th>
        </tr>
      </thead>
      <tbody>
        {installments.map((plan) => {
          const account = accounts.find((account) => account.id === plan.account_id) ?? {
            id: plan.account_id,
            name: accountNameById.get(plan.account_id) ?? '',
          }
          const active = plan.status === 'active'
          const days = daysUntil(plan.next_due_date)
          return (
            // biome-ignore lint/a11y/useKeyWithClickEvents: Native name button owns keyboard activation.
            <tr
              key={plan.id}
              className={`vestry-holdings-row cursor-pointer ${active ? '' : 'opacity-60'}`}
              onClick={(event) => {
                if (!(event.target as Element).closest('button')) onOpenDetails(plan)
              }}
            >
              <td data-align="left">
                <button
                  type="button"
                  aria-label={`View details for ${plan.name}`}
                  aria-haspopup="dialog"
                  onClick={() => onOpenDetails(plan)}
                  className="vestry-holdings-security w-full cursor-pointer border-0 bg-transparent p-0 text-left"
                >
                  <AccountCardThumbnail account={account} width={24} />
                  <span className="vestry-holdings-security-name">{plan.name}</span>
                  {plan.auto_post && active ? (
                    <HugeiconsIcon
                      icon={RepeatIcon}
                      size={12}
                      className="shrink-0 text-emerald-ink"
                      aria-label="Automatic posting enabled"
                    />
                  ) : null}
                  {!active ? (
                    <span className="vestry-holdings-muted text-xs">
                      {plan.status === 'completed' ? 'Completed' : 'Cancelled'}
                    </span>
                  ) : null}
                </button>
              </td>
              <td className="vestry-holdings-account-cell">
                <code className="vestry-holdings-account">
                  {FREQUENCY_LABEL[getFrequency(plan)] ?? getFrequency(plan)}
                </code>
              </td>
              <td className="truncate" title={accountNameById.get(plan.account_id)}>
                {accountNameById.get(plan.account_id) ?? <AccountValueDash />}
              </td>
              <td>
                <span
                  className="vestry-holdings-allocation"
                  title={`${plan.installments_paid} periods billed out of ${plan.installments_total}`}
                >
                  {plan.installments_paid}/{plan.installments_total}
                  <HoldingsPieIcon
                    percent={getProgressPercent(plan)}
                    className="vestry-holdings-allocation-icon"
                  />
                </span>
              </td>
              <td className="vestry-holdings-muted">
                {active && Number.isFinite(days) ? (
                  days < 0 ? (
                    `${Math.abs(days)} d overdue`
                  ) : days === 0 ? (
                    'today'
                  ) : (
                    `in ${days} d`
                  )
                ) : (
                  <AccountValueDash />
                )}
              </td>
              <td>
                <MoneyParts
                  amount={bookedAmount(plan)}
                  currency={plan.currency}
                  options={currencyMoneyOptions(plan.currency)}
                />
              </td>
              <td className="vestry-holdings-total">
                <MoneyParts
                  amount={outstandingAmount(plan)}
                  currency={plan.currency}
                  options={currencyMoneyOptions(plan.currency)}
                />
              </td>
            </tr>
          )
        })}
      </tbody>
    </HoldingsTable>
  )
}
