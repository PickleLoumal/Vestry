import { type FormEvent, useEffect, useState } from 'react'

import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Field, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import type { InstallmentResponse, InstallmentUpdateRequest } from '@/shared/api/generated/model'

type InstallmentEditDialogProps = {
  installment: InstallmentResponse | null
  open: boolean
  isSubmitting?: boolean
  onOpenChange: (open: boolean) => void
  onSubmit: (data: InstallmentUpdateRequest) => Promise<void> | void
}

type EditFormState = {
  name: string
  installmentAmount: string
  nextDueDate: string
  autoPost: boolean
  excludeFromBudget: boolean
  excludeFromEi: boolean
  notes: string
}

function toOptionalPositiveNumber(value: string): number | undefined {
  const normalized = value.trim()
  if (!normalized) return undefined
  const parsed = Number.parseFloat(normalized)
  return Number.isFinite(parsed) && parsed > 0 ? parsed : undefined
}

function formFromInstallment(installment: InstallmentResponse | null): EditFormState {
  return {
    name: installment?.name ?? '',
    installmentAmount: installment ? String(installment.installment_amount) : '',
    nextDueDate: installment?.next_due_date ?? '',
    autoPost: Boolean(installment?.auto_post),
    excludeFromBudget: Boolean(installment?.exclude_from_budget),
    excludeFromEi: Boolean(installment?.exclude_from_ei),
    notes: installment?.notes ?? '',
  }
}

export function InstallmentEditDialog({
  installment,
  open,
  isSubmitting = false,
  onOpenChange,
  onSubmit,
}: InstallmentEditDialogProps) {
  const [form, setForm] = useState<EditFormState>(() => formFromInstallment(installment))

  useEffect(() => {
    if (open) {
      setForm(formFromInstallment(installment))
    }
  }, [installment, open])

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!installment) return

    const update: InstallmentUpdateRequest = {
      name: form.name.trim(),
      installment_amount: toOptionalPositiveNumber(form.installmentAmount),
      next_due_date: form.nextDueDate || null,
      auto_post: form.autoPost,
      exclude_from_budget: form.excludeFromBudget,
      exclude_from_ei: form.excludeFromEi,
      notes: form.notes.trim() || null,
    }

    await onSubmit(update)
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Edit Installment</DialogTitle>
          <DialogDescription>
            Update the plan metadata, next due date, and automation settings.
          </DialogDescription>
        </DialogHeader>

        <form className="flex flex-col gap-5" onSubmit={handleSubmit}>
          <FieldGroup>
            <Field>
              <FieldLabel htmlFor="installment-edit-name">Plan name</FieldLabel>
              <Input
                id="installment-edit-name"
                value={form.name}
                onChange={(event) =>
                  setForm((current) => ({ ...current, name: event.target.value }))
                }
                required
              />
            </Field>

            <div className="grid gap-4 sm:grid-cols-2">
              <Field>
                <FieldLabel htmlFor="installment-edit-amount">Per-period amount</FieldLabel>
                <Input
                  id="installment-edit-amount"
                  inputMode="decimal"
                  value={form.installmentAmount}
                  onChange={(event) =>
                    setForm((current) => ({
                      ...current,
                      installmentAmount: event.target.value.replace(/[^0-9.]/g, ''),
                    }))
                  }
                  required
                />
              </Field>

              <Field>
                <FieldLabel htmlFor="installment-edit-next-due">Next due date</FieldLabel>
                <Input
                  id="installment-edit-next-due"
                  type="date"
                  value={form.nextDueDate}
                  onChange={(event) =>
                    setForm((current) => ({ ...current, nextDueDate: event.target.value }))
                  }
                />
              </Field>
            </div>

            <Field>
              <FieldLabel htmlFor="installment-edit-notes">Notes</FieldLabel>
              <Textarea
                id="installment-edit-notes"
                value={form.notes}
                onChange={(event) =>
                  setForm((current) => ({ ...current, notes: event.target.value }))
                }
                rows={3}
              />
            </Field>
          </FieldGroup>

          <div className="grid gap-3 rounded-lg border border-zinc-200/70 bg-zinc-50/60 p-4">
            {[
              { key: 'autoPost', label: 'Auto post future charges' },
              { key: 'excludeFromBudget', label: 'Exclude from budget analytics' },
              { key: 'excludeFromEi', label: 'Exclude from expense/income analytics' },
            ].map(({ key, label }) => {
              const labelId = `installment-edit-${key}`
              return (
                <div key={key} className="flex items-center justify-between gap-4 text-sm">
                  <span id={labelId}>{label}</span>
                  <Switch
                    checked={Boolean(form[key as keyof EditFormState])}
                    aria-labelledby={labelId}
                    onCheckedChange={(checked) =>
                      setForm((current) => ({ ...current, [key]: checked }))
                    }
                  />
                </div>
              )
            })}
          </div>

          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={isSubmitting} aria-busy={isSubmitting}>
              {isSubmitting ? 'Saving…' : 'Save changes'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
