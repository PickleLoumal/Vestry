import { VestryLightDialogContent } from '@/components/ui/VestryLightDialog'
import { Dialog } from '@/components/ui/dialog'
import type { CategoryRecord } from '@/features/categories/types'
import type { MarketQuote } from '@/shared/api/generated/model'
import { useEffect, useState } from 'react'

import { AccountTransactionCreateForm } from './AccountTransactionCreateForm'
import type {
  AccountOption,
  TransactionCreateRequest,
  TransactionCreateResponse,
  TransactionResponse,
  TransactionType,
} from './types'

export interface TransactionEditorDialogProps {
  open: boolean
  transaction?: TransactionResponse | null
  categories: CategoryRecord[]
  initialCategoryId?: string | null
  initialType?: TransactionType | null
  initialTag?: string | null
  initialSourceAccountId?: string | null
  initialDestinationAccountId?: string | null
  initialDescription?: string | null
  additionalAccounts?: AccountOption[]
  lockType?: boolean
  lockSourceAccount?: boolean
  lockDestinationAccount?: boolean
  fxRates?: MarketQuote[]
  fxRatesLoading?: boolean
  createRequest?: (request: TransactionCreateRequest) => Promise<TransactionCreateResponse>
  onOpenChange: (open: boolean) => void
}

/** One modal editor shared by the journal and cross-app transaction entry points. */
export function TransactionEditorDialog({
  open,
  transaction = null,
  categories,
  initialCategoryId = null,
  initialType = null,
  initialTag = null,
  initialSourceAccountId = null,
  initialDestinationAccountId = null,
  initialDescription = null,
  additionalAccounts = [],
  lockType = false,
  lockSourceAccount = false,
  lockDestinationAccount = false,
  fxRates,
  fxRatesLoading = false,
  createRequest,
  onOpenChange,
}: TransactionEditorDialogProps) {
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (open) setSubmitting(false)
  }, [open, transaction?.id])

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen && submitting) return
        onOpenChange(nextOpen)
      }}
    >
      <VestryLightDialogContent
        onEscapeKeyDown={(event) => {
          if (submitting) event.preventDefault()
        }}
        onPointerDownOutside={(event) => {
          if (submitting) event.preventDefault()
        }}
        onOpenAutoFocus={(event) => {
          event.preventDefault()
          document.getElementById('new-transaction-amount')?.focus()
        }}
        className="flex h-[480px] min-h-[480px] max-h-[calc(100vh-2rem)] flex-col overflow-visible supports-[corner-shape:squircle]:rounded-[32.4px] supports-[corner-shape:squircle]:[corner-shape:squircle] sm:supports-[corner-shape:squircle]:rounded-[32.4px] has-[[data-transaction-type=transfer]]:h-[672px] has-[[data-transaction-type=transfer]]:min-h-[672px]"
      >
        {open ? (
          <AccountTransactionCreateForm
            key={transaction?.id ?? 'create'}
            categories={categories}
            transaction={transaction}
            initialCategoryId={transaction ? null : initialCategoryId}
            initialType={transaction ? null : initialType}
            initialTag={transaction ? null : initialTag}
            initialSourceAccountId={transaction ? null : initialSourceAccountId}
            initialDestinationAccountId={transaction ? null : initialDestinationAccountId}
            initialDescription={transaction ? null : initialDescription}
            additionalAccounts={transaction ? [] : additionalAccounts}
            lockType={!transaction && lockType}
            lockSourceAccount={!transaction && lockSourceAccount}
            lockDestinationAccount={!transaction && lockDestinationAccount}
            fxRates={fxRates}
            fxRatesLoading={fxRatesLoading}
            createRequest={transaction ? undefined : createRequest}
            onCancel={() => {
              if (!submitting) onOpenChange(false)
            }}
            onCreated={() => {
              setSubmitting(false)
              onOpenChange(false)
            }}
            onSubmittingChange={setSubmitting}
          />
        ) : null}
      </VestryLightDialogContent>
    </Dialog>
  )
}
