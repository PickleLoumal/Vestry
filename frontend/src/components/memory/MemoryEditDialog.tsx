/**
 * MemoryEditDialog (PR D)
 *
 * Controlled dialog for editing a curated memory. Submitting calls
 * `useCuratedEdit`, which under the hood calls
 * `PATCH /memory/curated/{id}` — and that endpoint always inserts a
 * NEW row + sets the old row's `superseded_by` to the new id. We never
 * UPDATE in place; the audit chain stays intact. The yellow banner makes
 * that contract visible to the operator.
 */

import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import { Textarea } from '@/components/ui/textarea'
import {
  WorkspaceFormDialog,
  workspaceAccountFormControlClassName,
  workspaceFormLabelClassName,
} from '@/components/ui/workspace-form-dialog'
import { useCuratedEdit } from '@/hooks/useCuratedMemory'
import { UserApiError } from '@/lib/userClient'
import type { CuratedMemoryItem } from '@/shared/api/generated/model'
import { Alert02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type FormEvent, useEffect, useId, useState } from 'react'
import { toast } from 'sonner'

export interface MemoryEditDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  memory: CuratedMemoryItem | null
}

function clampConfidence(value: number): number {
  if (Number.isNaN(value)) return 0.7
  if (value < 0) return 0
  if (value > 1) return 1
  return value
}

export function MemoryEditDialog({ open, onOpenChange, memory }: MemoryEditDialogProps) {
  const titleId = useId()
  const bodyId = useId()
  const confidenceId = useId()
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [confidence, setConfidence] = useState(0.7)
  const edit = useCuratedEdit()

  // Reset form whenever a new memory is loaded into the dialog.
  useEffect(() => {
    if (memory && open) {
      setTitle(memory.title)
      setBody(memory.body)
      setConfidence(memory.confidence)
    }
  }, [memory, open])

  const submitting = edit.isPending
  const titleTrimmed = title.trim()
  const bodyTrimmed = body.trim()
  const canSubmit = !submitting && titleTrimmed.length > 0 && bodyTrimmed.length > 0

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!canSubmit || !memory) return
    try {
      await edit.mutateAsync({
        memory_id: memory.id,
        payload: {
          new_title: titleTrimmed,
          new_body: bodyTrimmed,
          confidence: clampConfidence(confidence),
        },
      })
      toast.success('Memory updated', {
        description: 'A new version was written; the old one is now archived.',
      })
      onOpenChange(false)
    } catch (err) {
      const message = err instanceof UserApiError ? err.message : 'Failed to edit memory.'
      toast.error('Edit failed', { description: message })
    }
  }

  return (
    <WorkspaceFormDialog
      open={open}
      onOpenChange={onOpenChange}
      title="Edit memory"
      appearance="account"
      maxWidthClassName="max-w-[560px]"
      onSubmit={handleSubmit}
      contentProps={{ 'data-testid': 'memory-edit-dialog' }}
      dismissDisabled={submitting}
      footer={
        <>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => onOpenChange(false)}
            disabled={submitting}
          >
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={!canSubmit} data-testid="memory-edit-submit">
            {submitting ? 'Saving…' : 'Save new version'}
          </Button>
        </>
      }
    >
      <div>
        <VestryStatusPill
          tone="warning"
          icon={<HugeiconsIcon icon={Alert02Icon} size={12} strokeWidth={1.7} aria-hidden />}
        >
          Creates a new version
        </VestryStatusPill>
      </div>

      <div className="flex flex-col gap-1.5">
        <label htmlFor={titleId} className={workspaceFormLabelClassName}>
          Title
        </label>
        <Input
          id={titleId}
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          disabled={submitting}
          className={workspaceAccountFormControlClassName}
          data-testid="memory-edit-title"
          required
        />
      </div>

      <div className="flex flex-col gap-1.5">
        <label htmlFor={bodyId} className={workspaceFormLabelClassName}>
          Body
        </label>
        <Textarea
          id={bodyId}
          value={body}
          onChange={(event) => setBody(event.target.value)}
          disabled={submitting}
          rows={8}
          className="min-h-40 resize-y rounded-[9px] border-zinc-200 bg-white px-2.5 py-2 text-[13px] leading-5 text-zinc-900 shadow-none focus-visible:border-zinc-300 focus-visible:ring-2 focus-visible:ring-zinc-300"
          data-testid="memory-edit-body"
          required
        />
      </div>

      <div className="flex flex-col gap-1.5">
        <label htmlFor={confidenceId} className={workspaceFormLabelClassName}>
          Confidence ({(clampConfidence(confidence) * 100).toFixed(0)}%)
        </label>
        <Input
          id={confidenceId}
          type="number"
          min={0}
          max={1}
          step={0.05}
          value={confidence}
          onChange={(event) => setConfidence(Number.parseFloat(event.target.value))}
          disabled={submitting}
          className={workspaceAccountFormControlClassName}
          data-testid="memory-edit-confidence"
        />
      </div>
    </WorkspaceFormDialog>
  )
}
