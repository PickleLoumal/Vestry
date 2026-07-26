import { type FormEvent, useEffect, useState } from 'react'

import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import { Field, FieldLabel } from '@/components/ui/field'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import {
  WorkspaceFormDialog,
  workspaceAccountFormControlClassName,
  workspaceFormLabelClassName,
} from '@/components/ui/workspace-form-dialog'
import type { InstallmentResponse, InstallmentUpdateRequest } from '@/shared/api/generated/model'
import { Alert02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

type InstallmentEditDialogProps = {
  installment: InstallmentResponse | null
  open: boolean
  isSubmitting?: boolean
  submitError?: string | null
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
  submitError,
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
    <WorkspaceFormDialog
      open={open}
      onOpenChange={onOpenChange}
      title="Edit installment"
      appearance="account"
      maxWidthClassName="max-w-[640px]"
      onSubmit={handleSubmit}
      dismissDisabled={isSubmitting}
      footer={
        <>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={isSubmitting}
            onClick={() => onOpenChange(false)}
          >
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={isSubmitting} aria-busy={isSubmitting}>
            {isSubmitting ? 'Saving…' : 'Save changes'}
          </Button>
        </>
      }
    >
      {submitError ? (
        <div role="alert">
          <VestryStatusPill
            tone="warning"
            icon={<HugeiconsIcon icon={Alert02Icon} size={12} strokeWidth={1.7} aria-hidden />}
          >
            {submitError}
          </VestryStatusPill>
        </div>
      ) : null}

      <Field className="gap-2">
        <FieldLabel htmlFor="installment-edit-name" className={workspaceFormLabelClassName}>
          Plan name
        </FieldLabel>
        <Input
          id="installment-edit-name"
          value={form.name}
          onChange={(event) => setForm((current) => ({ ...current, name: event.target.value }))}
          className={workspaceAccountFormControlClassName}
          disabled={isSubmitting}
          required
        />
      </Field>

      <Field className="gap-2">
        <FieldLabel htmlFor="installment-edit-notes" className={workspaceFormLabelClassName}>
          Notes
        </FieldLabel>
        <Textarea
          id="installment-edit-notes"
          value={form.notes}
          onChange={(event) => setForm((current) => ({ ...current, notes: event.target.value }))}
          rows={4}
          className="min-h-24 resize-y rounded-[9px] border-zinc-200 bg-white px-2.5 py-2 text-[13px] leading-5 text-zinc-900 shadow-none focus-visible:border-zinc-300 focus-visible:ring-2 focus-visible:ring-zinc-300"
          disabled={isSubmitting}
        />
      </Field>

      <div className="flex items-center justify-between gap-4 py-1">
        <FieldLabel
          htmlFor="installment-edit-auto-post"
          className={workspaceFormLabelClassName}
        >
          Automatic posting
        </FieldLabel>
        <Switch
          id="installment-edit-auto-post"
          checked={form.autoPost}
          disabled={isSubmitting}
          onCheckedChange={(checked) => setForm((current) => ({ ...current, autoPost: checked }))}
        />
      </div>
    </WorkspaceFormDialog>
  )
}
