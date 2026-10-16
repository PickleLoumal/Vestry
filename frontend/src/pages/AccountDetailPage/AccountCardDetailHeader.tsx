import { AccountCardDetailFace } from '@/components/accounts/AccountCardDetailFace'
import {
  AccountCardReveal,
  AccountCardSettings,
  useAccountCardArchive,
} from '@/components/accounts/AccountCardSettings'
import { AccountFavoriteButton } from '@/components/accounts/AccountFavoriteButton'
import type { AccountResponse } from '@/shared/api'
import { motion, useReducedMotion } from 'motion/react'
import { useState } from 'react'
import { AccountCardInformation } from './AccountDetailsSidebar'

/** The header card owns the flip and reveals all of its settings together. */
export function AccountCardDetailHeader({ account: initialAccount }: { account: AccountResponse }) {
  const archive = useAccountCardArchive(initialAccount)
  const { account, archived } = archive
  const [expanded, setExpanded] = useState(false)
  const reduced = useReducedMotion()
  return (
    <section aria-label="Account card and details" className="pb-5 pt-4">
      <div className="flex min-w-0 flex-wrap items-center gap-6">
        <motion.div
          initial={false}
          animate={{ width: expanded ? 420 : 80 }}
          transition={reduced ? { duration: 0 } : { type: 'spring', stiffness: 240, damping: 30 }}
          className="max-w-full shrink-0"
        >
          <AccountCardDetailFace
            account={account}
            expanded={expanded}
            onExpandedChange={setExpanded}
            frozen={archived}
            faceClassName={expanded ? 'account-card-detail-face' : 'rounded-lg !p-0'}
          />
        </motion.div>
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h1 className="min-w-0 break-words text-2xl font-semibold tracking-tight sm:text-3xl">
              {account.name}
            </h1>
            <AccountFavoriteButton accountId={account.id} />
          </div>
          <p className="mt-1 text-sm text-muted-foreground">
            {account.type === 'credit_card'
              ? 'Credit card'
              : account.type === 'liability'
                ? 'Liability'
                : 'Asset'}
            <span className="mx-2" aria-hidden="true">
              ·
            </span>
            {account.currency_code}
          </p>
        </div>
      </div>
      <AccountCardReveal expanded={expanded}>
        <div className="grid min-w-0 items-start gap-6 pt-6 lg:grid-cols-[minmax(0,420px)_minmax(0,1fr)]">
          <AccountCardSettings {...archive} />
          <AccountCardInformation account={account} />
        </div>
      </AccountCardReveal>
    </section>
  )
}
