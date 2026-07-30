import { VestryLightDialogContent } from '@/components/ui/VestryLightDialog'
import { Dialog } from '@/components/ui/dialog'
import type { CategoryRecord } from '@/features/categories/types'
import type { MarketQuote } from '@/shared/api/generated/model'
import { useEffect, useState } from 'react'

import { AccountTransactionCreateForm } from './AccountTransactionCreateForm'
import type { TransactionResponse } from './types'

export interface TransactionEditorDialogProps {
  open: boolean
  transaction?: TransactionResponse | null
  categories: CategoryRecord[]
  initialCategoryId?: string | null
  initialTag?: string | null
  fxRates?: MarketQuote[]
  fxRatesLoading?: boolean
  onOpenChange: (open: boolean) => void
}

/** One modal editor shared by the journal and cross-app transaction entry points. */
export function TransactionEditorDialog({
  open,
  transaction = null,
  categories,
  initialCategoryId = null,
  initialTag = null,
  fxRates,
  fxRatesLoading = false,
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
        className="flex h-[480px] min-h-[480px] max-h-[calc(100vh-2rem)] flex-col overflow-visible has-[[data-transaction-type=transfer]]:h-[672px] has-[[data-transaction-type=transfer]]:min-h-[672px]"
      >
        {open ? (
          <AccountTransactionCreateForm
            key={transaction?.id ?? 'create'}
            categories={categories}
            transaction={transaction}
            initialCategoryId={transaction ? null : initialCategoryId}
            initialTag={transaction ? null : initialTag}
            fxRates={fxRates}
            fxRatesLoading={fxRatesLoading}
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
