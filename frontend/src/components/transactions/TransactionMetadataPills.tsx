import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { VestryAccountPill as AccountCardPill } from '@/components/accounts/VestryAccountPill'
import { defaultColorForName } from '@/features/categories/categoryTree'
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
  color,
}: {
  display?: string | null
  color?: string | null
}) {
  const category = splitCategoryPath(display)
  const label = category ? [category.parent, category.child].filter(Boolean).join(' · ') : display
  if (!label) return null
  return (
    <span
      className="inline-flex min-w-0 max-w-full items-center gap-1.5 rounded-full border border-border/70 bg-transparent px-2.5 py-0.5 text-[12px] font-medium leading-4 text-secondary-text"
      title={label}
      data-transaction-category-pill
    >
      <span
        aria-hidden
        className="size-1.5 shrink-0 rounded-full"
        style={{
          backgroundColor:
            color || defaultColorForName(category?.child ?? category?.parent ?? label),
        }}
      />
      <span className="min-w-0 truncate">{label}</span>
    </span>
  )
}
