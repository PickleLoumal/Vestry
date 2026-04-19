/**
 * MemoryDeleteDialog (PR D)
 *
 * Hard-deletes a curated memory row via `DELETE /admin/memory/curated/{id}`.
 * The route on the server is a true DELETE — there is no soft-delete /
 * tombstone here. To make the consequences obvious to the operator we:
 *
 *   1. Force a typed confirmation matching the memory title for any row.
 *   2. Show an extra red banner when the row's `memory_type === 'user_profile'`
 *      since the autonomous strategist depends on it heavily.
 */

import { buttonVariants } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { useCuratedDelete } from '@/hooks/useCuratedMemory'
import { AdminApiError } from '@/lib/adminClient'
import { cn } from '@/lib/utils'
import type { CuratedMemoryItem } from '@/shared/api/generated/model'
import { useEffect, useId, useState } from 'react'
import { toast } from 'sonner'

export interface MemoryDeleteDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  memory: CuratedMemoryItem | null
  /** user_id query param for the delete call. */
  userId?: string | null
}

const SENSITIVE_TYPES = new Set<string>(['user_profile'])

export function MemoryDeleteDialog({
  open,
  onOpenChange,
  memory,
  userId,
}: MemoryDeleteDialogProps) {
  const confirmInputId = useId()
  const [confirmation, setConfirmation] = useState('')
  const del = useCuratedDelete()

  useEffect(() => {
    if (!open) setConfirmation('')
  }, [open])

  if (!memory) return null

  const sensitive = SENSITIVE_TYPES.has(memory.memory_type)
  const matches = confirmation.trim() === memory.title.trim()
  const submitting = del.isPending

  const handleDelete = async () => {
    if (!matches || submitting) return
    try {
      await del.mutateAsync({
        memory_id: memory.id,
        user_id: userId ?? memory.user_id,
      })
      toast.success('Memory deleted', {
        description: `${memory.memory_type} · ${memory.title}`,
      })
      onOpenChange(false)
    } catch (err) {
      const message = err instanceof AdminApiError ? err.message : 'Failed to delete memory.'
      toast.error('Delete failed', { description: message })
    }
  }

  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent data-testid="memory-delete-dialog">
        <AlertDialogHeader>
          <AlertDialogTitle>Delete memory?</AlertDialogTitle>
          <AlertDialogDescription>
            Hard delete — this row will not be recoverable. The supersede chain pointing at it stays
            intact, but the body content is gone for good.
          </AlertDialogDescription>
        </AlertDialogHeader>

        {sensitive ? (
          <div
            className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-900"
            data-testid="memory-delete-sensitive"
          >
            <strong>Heads up:</strong> {memory.memory_type} memories are read on every plan step.
            Deleting one can degrade the agent's behaviour for {memory.user_id} until the next
            consolidation pass rebuilds it.
          </div>
        ) : null}

        <div className="flex flex-col gap-1.5 text-sm">
          <label htmlFor={confirmInputId} className="text-zinc-700">
            Type the memory title to confirm:{' '}
            <span className="font-mono text-xs text-zinc-900">{memory.title}</span>
          </label>
          <Input
            id={confirmInputId}
            value={confirmation}
            onChange={(event) => setConfirmation(event.target.value)}
            placeholder={memory.title}
            autoFocus
            data-testid="memory-delete-confirm-input"
          />
        </div>

        <AlertDialogFooter>
          <AlertDialogCancel disabled={submitting}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            disabled={!matches || submitting}
            onClick={(event) => {
              event.preventDefault()
              void handleDelete()
            }}
            className={cn(buttonVariants({ variant: 'destructive' }))}
            data-testid="memory-delete-submit"
          >
            {submitting ? 'Deleting…' : 'Delete'}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
