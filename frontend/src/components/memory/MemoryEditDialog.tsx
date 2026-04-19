/**
 * MemoryEditDialog (PR D)
 *
 * Controlled dialog for editing a curated memory. Submitting calls
 * `useCuratedEdit`, which under the hood calls
 * `PATCH /admin/memory/curated/{id}` — and that endpoint always inserts a
 * NEW row + sets the old row's `superseded_by` to the new id. We never
 * UPDATE in place; the audit chain stays intact. The yellow banner makes
 * that contract visible to the operator.
 */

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
import { Textarea } from '@/components/ui/textarea'
import { useCuratedEdit } from '@/hooks/useCuratedMemory'
import { AdminApiError } from '@/lib/adminClient'
import type { CuratedMemoryItem } from '@/shared/api/generated/model'
import { type FormEvent, useEffect, useId, useState } from 'react'
import { toast } from 'sonner'

export interface MemoryEditDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  memory: CuratedMemoryItem | null
  /** user_id query param used when calling the admin route. */
  userId?: string | null
}

function clampConfidence(value: number): number {
  if (Number.isNaN(value)) return 0.7
  if (value < 0) return 0
  if (value > 1) return 1
  return value
}

export function MemoryEditDialog({ open, onOpenChange, memory, userId }: MemoryEditDialogProps) {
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
        user_id: userId ?? memory.user_id,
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
      const message = err instanceof AdminApiError ? err.message : 'Failed to edit memory.'
      toast.error('Edit failed', { description: message })
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="memory-edit-dialog">
        <DialogHeader>
          <DialogTitle>Edit memory</DialogTitle>
          <DialogDescription>
            {memory ? `${memory.memory_type} · ${memory.id.slice(0, 8)}` : ''}
          </DialogDescription>
        </DialogHeader>

        <form className="flex flex-col gap-3" onSubmit={handleSubmit}>
          <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
            Saving creates a new version. The current row is preserved as an audit trail.
          </div>

          <div className="flex flex-col gap-1.5 text-sm">
            <label htmlFor={titleId} className="text-zinc-700">
              Title
            </label>
            <Input
              id={titleId}
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              disabled={submitting}
              data-testid="memory-edit-title"
              required
            />
          </div>

          <div className="flex flex-col gap-1.5 text-sm">
            <label htmlFor={bodyId} className="text-zinc-700">
              Body
            </label>
            <Textarea
              id={bodyId}
              value={body}
              onChange={(event) => setBody(event.target.value)}
              disabled={submitting}
              rows={8}
              className="font-mono text-xs"
              data-testid="memory-edit-body"
              required
            />
          </div>

          <div className="flex flex-col gap-1.5 text-sm">
            <label htmlFor={confidenceId} className="text-zinc-700">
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
              data-testid="memory-edit-confidence"
            />
          </div>

          <DialogFooter className="mt-2 gap-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
              disabled={submitting}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={!canSubmit} data-testid="memory-edit-submit">
              {submitting ? 'Saving…' : 'Save new version'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
