import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { VestryAccountPill as AccountCardPill } from '@/components/accounts/VestryAccountPill'
import { CategoryIconPreview } from '@/features/categories/categoryIcons'
import { splitCategoryPath } from './categoryUi'
import type { AccountOption } from './types'

export type TransactionAccountMeta = Pick<AccountOption, 'name' | 'card_network' | 'card_last4'> & {
  system_purpose?: string | null
}

export function TransactionAccountPill({
  account,
  accountId,
  fallback,
}: {
  account?: TransactionAccountMeta
  accountId?: string | null
  fallback?: string | null
}) {
  const accountName = account?.name?.trim() || fallback?.trim()
  if (!accountName) return null

  return (
    <AccountCardPill
      value={accountName}
      accountName={accountName}
      cardLast4={account?.card_last4}
      network={account?.card_network}
      leading={
        <AccountCardThumbnail
          account={{
            id: accountId ?? '',
            name: accountName,
            card_network: account?.card_network ?? null,
          }}
          width={20}
        />
      }
      variant="account"
      size="sm"
      className="max-w-[12rem] overflow-visible border-border/70 bg-transparent"
      textClassName="max-w-[8rem]"
    />
  )
}

export function TransactionCategoryPill({
  display,
  iconKey,
}: {
  display?: string | null
  iconKey?: string | null
}) {
  const category = splitCategoryPath(display)
  const label = category ? [category.parent, category.child].filter(Boolean).join(' · ') : display
  if (!label) return null
  return (
    <span
      className="inline-flex min-w-0 max-w-full items-center gap-1.5 rounded-full border border-border/70 bg-transparent pl-2 pr-2.5 py-0.5 text-[12px] font-medium leading-4 text-secondary-text"
      title={label}
      data-transaction-category-pill
    >
      <CategoryIconPreview iconKey={iconKey} name={category?.child ?? category?.parent ?? label} size={16} />
      <span className="min-w-0 truncate">{label}</span>
    </span>
  )
}
