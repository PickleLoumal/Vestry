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
  autoPost: boolean
  notes: string
}

function formFromInstallment(installment: InstallmentResponse | null): EditFormState {
  return {
    name: installment?.name ?? '',
    autoPost: Boolean(installment?.auto_post),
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
      auto_post: form.autoPost,
      notes: form.notes.trim() || null,
    }

    await onSubmit(update)
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Edit installment</DialogTitle>
          <DialogDescription>
            Update the plan name, reference notes, and Run auto-post eligibility.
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

          <div className="flex items-center justify-between gap-4 rounded-lg border border-zinc-200/70 bg-zinc-50/60 p-4 text-sm">
            <span id="installment-edit-auto-post">Include in Run auto-post</span>
            <Switch
              checked={form.autoPost}
              aria-labelledby="installment-edit-auto-post"
              onCheckedChange={(checked) =>
                setForm((current) => ({ ...current, autoPost: checked }))
              }
            />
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
