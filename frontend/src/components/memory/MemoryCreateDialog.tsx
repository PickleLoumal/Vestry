/**
 * MemoryCreateDialog (PR D)
 *
 * Operator-driven creation of a curated memory row. Mirrors the
 * `POST /admin/memory/curated` contract:
 *   - `memory_type` is one of MEMORY_TYPES
 *   - `financial_state` requires `force=true` (the AI critic prompt is
 *     explicit that financial numbers should come from tools, not from
 *     hand-edited narrative; we surface that rule in-place here)
 *   - All operator-created rows are tagged `source = 'user_edit'`
 *     server-side so the dream runner can distinguish them later.
 */

import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import { useCuratedCreate } from '@/hooks/useCuratedMemory'
import { AdminApiError } from '@/lib/adminClient'
import { type FormEvent, useEffect, useId, useState } from 'react'
import { toast } from 'sonner'
import { DEFAULT_MEMORY_TYPE, MEMORY_TYPES, getMemoryTypeMeta } from './memoryTypes'

export interface MemoryCreateDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  userId: string | null
  /** Optional initial memory_type — used when invoked from a tab context. */
  initialType?: string
}

function clampConfidence(value: number): number {
  if (Number.isNaN(value)) return 0.7
  if (value < 0) return 0
  if (value > 1) return 1
  return value
}

export function MemoryCreateDialog({
  open,
  onOpenChange,
  userId,
  initialType,
}: MemoryCreateDialogProps) {
  const titleInputId = useId()
  const bodyInputId = useId()
  const confidenceInputId = useId()
  const forceCheckboxId = useId()
  const ackCheckboxId = useId()
  const [type, setType] = useState<string>(initialType ?? DEFAULT_MEMORY_TYPE)
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [confidence, setConfidence] = useState(0.7)
  const [force, setForce] = useState(false)
  const [acknowledged, setAcknowledged] = useState(false)
  const create = useCuratedCreate()

  // Reset form on every open so a previous draft never leaks across sessions.
  useEffect(() => {
    if (!open) return
    setType(initialType ?? DEFAULT_MEMORY_TYPE)
    setTitle('')
    setBody('')
    setConfidence(0.7)
    setForce(false)
    setAcknowledged(false)
  }, [open, initialType])

  const meta = getMemoryTypeMeta(type)
  const requiresForce = meta?.requiresForce ?? false
  const submitting = create.isPending
  const titleTrimmed = title.trim()
  const bodyTrimmed = body.trim()
  // For protected types, the operator must explicitly tick the override
  // before the server even sees the request.
  const canSubmit =
    !submitting &&
    titleTrimmed.length > 0 &&
    bodyTrimmed.length > 0 &&
    Boolean(userId) &&
    (!requiresForce || (force && acknowledged))

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!canSubmit || !userId) return
    try {
      await create.mutateAsync({
        user_id: userId,
        payload: {
          memory_type: type,
          title: titleTrimmed,
          body: bodyTrimmed,
          confidence: clampConfidence(confidence),
          force: requiresForce ? true : undefined,
        },
      })
      toast.success('Memory created', { description: `${meta?.label ?? type} for ${userId}` })
      onOpenChange(false)
    } catch (err) {
      const message = err instanceof AdminApiError ? err.message : 'Failed to create memory.'
      toast.error('Create failed', { description: message })
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="memory-create-dialog">
        <DialogHeader>
          <DialogTitle>New memory</DialogTitle>
          <DialogDescription>
            {userId ? `Creating for ${userId}` : 'Pick a user first'}
          </DialogDescription>
        </DialogHeader>

        <form className="flex flex-col gap-3" onSubmit={handleSubmit}>
          <div className="flex flex-col gap-1.5 text-sm">
            <span className="text-zinc-700">Type</span>
            <Select value={type} onValueChange={setType} disabled={submitting}>
              <SelectTrigger data-testid="memory-create-type">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {MEMORY_TYPES.map((opt) => (
                  <SelectItem
                    key={opt.value}
                    value={opt.value}
                    data-testid={`memory-create-type-option-${opt.value}`}
                  >
                    {opt.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            {meta ? <p className="text-[11px] text-zinc-500">{meta.description}</p> : null}
          </div>

          {requiresForce ? (
            <div
              className="flex flex-col gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900"
              data-testid="memory-create-force-warning"
            >
              <span className="font-medium">{meta?.label ?? type} requires explicit override.</span>
              <span>
                Memory is context, not a fact source. Numbers should normally come from tools. If
                you really need to capture this, tick both boxes:
              </span>
              <div className="flex items-center gap-2 text-amber-900">
                <Checkbox
                  id={forceCheckboxId}
                  checked={force}
                  onCheckedChange={(v) => setForce(v === true)}
                  data-testid="memory-create-force"
                />
                <label htmlFor={forceCheckboxId} className="cursor-pointer select-none">
                  Override safety guards (force=true)
                </label>
              </div>
              <div className="flex items-center gap-2 text-amber-900">
                <Checkbox
                  id={ackCheckboxId}
                  checked={acknowledged}
                  onCheckedChange={(v) => setAcknowledged(v === true)}
                  disabled={!force}
                  data-testid="memory-create-ack"
                />
                <label
                  htmlFor={ackCheckboxId}
                  className={`select-none ${force ? 'cursor-pointer' : 'cursor-not-allowed opacity-60'}`}
                >
                  I understand this bypasses tool-grounded numbers.
                </label>
              </div>
            </div>
          ) : null}

          <div className="flex flex-col gap-1.5 text-sm">
            <label htmlFor={titleInputId} className="text-zinc-700">
              Title
            </label>
            <Input
              id={titleInputId}
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              disabled={submitting}
              data-testid="memory-create-title"
              required
            />
          </div>

          <div className="flex flex-col gap-1.5 text-sm">
            <label htmlFor={bodyInputId} className="text-zinc-700">
              Body
            </label>
            <Textarea
              id={bodyInputId}
              value={body}
              onChange={(event) => setBody(event.target.value)}
              disabled={submitting}
              rows={6}
              className="font-mono text-xs"
              data-testid="memory-create-body"
              required
            />
          </div>

          <div className="flex flex-col gap-1.5 text-sm">
            <label htmlFor={confidenceInputId} className="text-zinc-700">
              Confidence ({(clampConfidence(confidence) * 100).toFixed(0)}%)
            </label>
            <Input
              id={confidenceInputId}
              type="number"
              min={0}
              max={1}
              step={0.05}
              value={confidence}
              onChange={(event) => setConfidence(Number.parseFloat(event.target.value))}
              disabled={submitting}
              data-testid="memory-create-confidence"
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
            <Button
              type="submit"
              disabled={!canSubmit}
              data-testid="memory-create-submit"
              // The label is for screen readers / non-targeted assertions; tests
              // can also just use the testid above.
              aria-describedby={requiresForce ? forceCheckboxId : undefined}
            >
              {submitting ? 'Creating…' : 'Create memory'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
