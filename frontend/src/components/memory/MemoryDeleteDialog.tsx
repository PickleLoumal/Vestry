/**
 * MemoryDeleteDialog (PR D)
 *
 * Hard-deletes a curated memory row via `DELETE /memory/curated/{id}`.
 * The route on the server is a true DELETE — there is no soft-delete /
 * tombstone here. To make the consequences obvious to the operator we:
 *
 *   1. Force a typed confirmation matching the memory title for any row.
 *   2. Show an extra red banner when the row's `memory_type === 'user_profile'`
 *      since the autonomous strategist depends on it heavily.
 */

import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { VESTRY_LIGHT_DIALOG_OVERLAY_CLASS } from '@/components/ui/VestryLightDialog'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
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
import {
  workspaceAccountFormControlClassName,
  workspaceFormLabelClassName,
} from '@/components/ui/workspace-form-dialog'
import { useCuratedDelete } from '@/hooks/useCuratedMemory'
import { UserApiError } from '@/lib/userClient'
import type { CuratedMemoryItem } from '@/shared/api/generated/model'
import { Alert02Icon, Delete02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useId, useState } from 'react'
import { toast } from 'sonner'

export interface MemoryDeleteDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  memory: CuratedMemoryItem | null
}

const SENSITIVE_TYPES = new Set<string>(['user_profile'])

export function MemoryDeleteDialog({ open, onOpenChange, memory }: MemoryDeleteDialogProps) {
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
      })
      toast.success('Memory deleted', {
        description: `${memory.memory_type} · ${memory.title}`,
      })
      onOpenChange(false)
    } catch (err) {
      const message = err instanceof UserApiError ? err.message : 'Failed to delete memory.'
      toast.error('Delete failed', { description: message })
    }
  }

  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent
        className="w-[min(92vw,480px)] max-w-none gap-0 rounded-[18px] p-0"
        overlayClassName={VESTRY_LIGHT_DIALOG_OVERLAY_CLASS}
        data-testid="memory-delete-dialog"
      >
        <AlertDialogHeader className="space-y-1.5 px-5 pb-3 pt-5 text-left">
          <AlertDialogTitle className="text-[14px] font-medium leading-5 tracking-[-0.02em] text-zinc-950">
            Delete memory?
          </AlertDialogTitle>
          <AlertDialogDescription className="text-[13px] leading-5 text-zinc-500">
            Hard delete — this row will not be recoverable. The supersede chain pointing at it stays
            intact, but the body content is gone for good.
          </AlertDialogDescription>
        </AlertDialogHeader>

        <div className="space-y-4 px-5 pb-4 pt-1">
          <div className="space-y-2">
            <VestryStatusPill
              tone="warning"
              role="alert"
              icon={<HugeiconsIcon icon={Alert02Icon} size={12} strokeWidth={1.7} aria-hidden />}
            >
              Permanent deletion
            </VestryStatusPill>
            {sensitive ? (
              <p
                className="text-[12px] leading-5 text-zinc-500"
                data-testid="memory-delete-sensitive"
              >
                User profile memories are used during planning. Deleting this one may reduce answer
                quality until memory consolidation rebuilds it.
              </p>
            ) : null}
          </div>

          <div className="flex flex-col gap-1.5">
            <label htmlFor={confirmInputId} className={workspaceFormLabelClassName}>
              Type the memory title to confirm
            </label>
            <p className="truncate text-[12px] leading-4 text-zinc-500">{memory.title}</p>
            <Input
              id={confirmInputId}
              value={confirmation}
              onChange={(event) => setConfirmation(event.target.value)}
              placeholder={memory.title}
              autoFocus
              className={workspaceAccountFormControlClassName}
              data-testid="memory-delete-confirm-input"
            />
          </div>
        </div>

        <AlertDialogFooter className="flex-row items-center justify-end gap-2 px-5 py-3 sm:space-x-0">
          <AlertDialogCancel asChild>
            <Button type="button" variant="outline" size="sm" disabled={submitting}>
              Cancel
            </Button>
          </AlertDialogCancel>
          <AlertDialogAction asChild>
            <Button
              type="button"
              variant="destructive"
              size="sm"
              disabled={!matches || submitting}
              onClick={(event) => {
                event.preventDefault()
                void handleDelete()
              }}
              data-testid="memory-delete-submit"
            >
              <HugeiconsIcon icon={Delete02Icon} size={14} strokeWidth={1.7} aria-hidden />
              {submitting ? 'Deleting…' : 'Delete'}
            </Button>
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
