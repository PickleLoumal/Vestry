import type {
  AccountResponse,
  CategoryResponse,
  InstallmentResponse,
  InstallmentUpdateRequest,
} from '@/shared/api/generated/model'
import { useEffect, useMemo, useState } from 'react'
import { InstallmentConfirmationSheet } from './InstallmentConfirmationSheet'
import { InstallmentCreateForm } from './InstallmentCreateForm'
import {
  type InstallmentPreviewData,
  type InstallmentPreviewInput,
  previewInstallmentUpdate,
} from './api'

type Props = {
  installment: InstallmentResponse | null
  accounts: AccountResponse[]
  categories: CategoryResponse[]
  open: boolean
  isSubmitting?: boolean
  submitError?: string | null
  onOpenChange: (open: boolean) => void
  onSubmit: (data: InstallmentUpdateRequest) => Promise<void> | void
}

export function InstallmentEditDialog({
  installment,
  accounts,
  categories,
  open,
  isSubmitting = false,
  submitError,
  onOpenChange,
  onSubmit,
}: Props) {
  const [draft, setDraft] = useState<InstallmentPreviewInput | null>(null)
  const [preview, setPreview] = useState<InstallmentPreviewData | null>(null)
  const [request, setRequest] = useState<InstallmentUpdateRequest | null>(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    setDraft(null)
    setPreview(null)
    setRequest(null)
    setError(null)
  }, [open, installment?.id])

  const initialValue = useMemo<InstallmentPreviewInput | null>(
    () =>
      installment
        ? {
            name: installment.name,
            amount_basis: installment.amount_basis as InstallmentPreviewInput['amount_basis'],
            amount: installment.amount,
            fee_basis: installment.fee_basis as InstallmentPreviewInput['fee_basis'],
            fee_amount: installment.fee_amount,
            currency: installment.currency,
            frequency: installment.frequency,
            installments_total: installment.installments_total,
            installments_paid: installment.installments_paid,
            start_date: installment.start_date,
            account_id: installment.account_id,
            category_id: installment.category_id,
            source_transaction_id: installment.source_transaction_id,
            // Creation provenance is immutable; the update endpoint preserves it.
            origin: 'manual',
            tags: installment.tags,
            auto_post: installment.auto_post,
            exclude_from_budget: installment.exclude_from_budget,
            exclude_from_ei: installment.exclude_from_ei,
            notes: installment.notes,
          }
        : null,
    [installment]
  )

  const handlePreview = async (terms: InstallmentPreviewInput) => {
    if (!installment) return
    const data: InstallmentUpdateRequest = {
      ...(installment.status === 'active'
        ? { terms }
        : { name: terms.name, notes: terms.notes, auto_post: terms.auto_post }),
      expected_revision: installment.edit_revision ?? 0,
      expected_installments_paid: installment.installments_paid,
    }
    setError(null)
    setPending(true)
    try {
      const result = await previewInstallmentUpdate(installment.id, data)
      setDraft(terms)
      setRequest(data)
      setPreview({
        summary: {
          ...result,
          principal_total: result.principal_total ?? 0,
          final_payment_amount: result.final_payment_amount ?? 0,
          first_payment_date: null,
        },
        schedule: result.schedule ?? [],
      })
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to preview changes.')
    } finally {
      setPending(false)
    }
  }

  return (
    <>
      <InstallmentCreateForm
        metadataOnly={installment?.status !== 'active'}
        mode="edit"
        open={open && !preview}
        accounts={accounts}
        categories={categories}
        initialValue={draft ?? initialValue}
        isPreviewPending={pending}
        submitError={error ?? submitError}
        onClose={() => onOpenChange(false)}
        onPreview={handlePreview}
      />
      <InstallmentConfirmationSheet
        mode="edit"
        open={open && Boolean(preview)}
        preview={preview}
        draft={draft}
        accountLabel={accounts.find((account) => account.id === draft?.account_id)?.name}
        categoryLabel={categories.find((category) => category.id === draft?.category_id)?.name}
        submitError={submitError}
        isSubmitting={isSubmitting}
        onBack={() => setPreview(null)}
        onConfirm={() => {
          if (request) void onSubmit(request)
        }}
        onOpenChange={onOpenChange}
      />
    </>
  )
}
