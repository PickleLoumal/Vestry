import { Wallet01Icon } from '@hugeicons/core-free-icons'
import { MoneyParts } from '@/components/common/MoneyParts'
import { InstallmentProgressRing } from '@/components/installments/InstallmentProgressRing'
import { VestryCard } from '@/components/ui/VestryCard'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from '@/components/ui/overviewCardSurface'
import { cn } from '@/lib/utils'
import type { AccountResponse } from '@/shared/api'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { NavigationIcon } from '@/components/icons/NavigationIcon'
import type { ComponentProps, ReactNode } from 'react'
import { AccountCycleEditor } from './AccountCycleEditor'
import { AccountPropertyEditor, type EditableAccountProperty } from './AccountPropertyEditor'

type PropertyIcon = ComponentProps<typeof NavigationIcon>['icon']

export function AccountCardInformation({ account }: { account: AccountResponse }) {
  const credit = account.type === 'credit_card' ? account.credit_card : null
  const money = (amount: number | null | undefined) =>
    typeof amount === 'number' ? (
      <MoneyParts
        amount={amount}
        currency={account.currency_code}
        options={currencyMoneyOptions(account.currency_code)}
      />
    ) : (
      '—'
    )
  const rows: {
    label: string
    value: ReactNode
    icon: PropertyIcon | null
    field?: EditableAccountProperty
  }[] = [
    { label: 'Account', value: account.name, icon: 'fin_billfold', field: 'name' },
    {
      label: 'Type',
      field: 'account_type',
      icon:
        account.type === 'credit_card'
          ? 'fin_payment_card'
          : account.type === 'liability'
            ? 'loan_payment'
            : 'fin_asset_allocation_study_a1',
      value:
        account.type === 'credit_card'
          ? 'Credit card'
          : account.type === 'liability'
            ? 'Liability'
            : 'Asset',
    },
    {
      label: 'Currency',
      value: account.currency_code,
      icon: 'ui_currency',
      field: 'currency_code',
    },
    {
      label: 'Network',
      value: account.card_network === 'generic' ? 'Default' : account.card_network.toUpperCase(),
      icon: 'fin_payment_card',
      field: 'card_network',
    },
    ...(credit
      ? [
          {
            label: 'Current cycle',
            icon: null,
            value: <AccountCycleEditor account={account} />,
          },
          {
            label: 'Credit limit',
            value: money(credit.credit_limit),
            icon: 'fin_credit_facility_candidate_c1' as const,
            field: 'credit_limit' as const,
          },
          {
            label: 'Available credit',
            value: money(credit.available_credit),
            icon: 'fin_billfold' as const,
          },
          {
            label: 'Utilization',
            icon: null,
            value: (
              <span className="flex items-center gap-2">
                <InstallmentProgressRing
                  current={credit.utilization_pct ?? 0}
                  total={100}
                  size={16}
                  radius={6}
                  strokeWidth={1.7}
                />
                <span>
                  {credit.utilization_pct == null ? '—' : `${credit.utilization_pct.toFixed(1)}%`}
                </span>
              </span>
            ),
          },
        ]
      : []),
  ]

  return (
    <section aria-label="Card information">
      <VestryCard className={cn(OVERVIEW_OUTER_CARD_SHADOW_CLASS, 'p-3')}>
        <dl>
          {rows.map(({ label, value, icon, field }) => (
            <div
              key={label}
              className="grid grid-cols-[minmax(0,1fr)_minmax(0,2fr)] items-start gap-3 px-1 py-2.5 text-sm"
            >
              <dt className="text-muted-foreground">{label}</dt>
              <dd className="flex min-w-0 items-start gap-2 tabular-nums">
                {field && icon ? (
                  <AccountPropertyEditor
                    key={account.id}
                    account={account}
                    field={field}
                    label={label}
                    icon={icon}
                  >
                    {value}
                  </AccountPropertyEditor>
                ) : (
                  <>
                    {icon && (
                      <NavigationIcon
                        icon={icon}
                        classicIcon={label === 'Available credit' ? Wallet01Icon : undefined}
                        size={16}
                        strokeWidth={1.7}
                        className="mt-0.5 shrink-0 text-muted-foreground"
                        aria-hidden
                      />
                    )}
                    <div className="min-w-0 break-words">{value}</div>
                  </>
                )}
              </dd>
            </div>
          ))}
        </dl>
      </VestryCard>
    </section>
  )
}
