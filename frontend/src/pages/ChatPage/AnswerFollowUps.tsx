import { createContext, useContext, useRef, useState } from 'react'
import { HugeiconsIcon } from '@hugeicons/react'
import { ArrowTurnForwardIcon } from '@hugeicons/core-free-icons'
import { toast } from 'sonner'
import type { AnswerDocument } from '@vestry/runtime-contracts'

export type SuggestedAction = NonNullable<AnswerDocument['suggested_actions']>[number]
export const FollowUpContext = createContext<{
  send: (action: SuggestedAction) => Promise<void>
  disabled: boolean
} | null>(null)

/** Follow-up questions submit through the existing chat send path. */
export function AnswerFollowUps({
  document,
  complete,
}: {
  document?: AnswerDocument | null
  complete: boolean
}) {
  const context = useContext(FollowUpContext)
  const submitting = useRef(false)
  const [pending, setPending] = useState<string | null>(null)
  const actions = (document?.suggested_actions ?? []).filter((action) => action.kind === 'question')
  if (!complete || !context || !actions.length) return null
  const send = async (action: SuggestedAction, key: string) => {
    if (submitting.current || context.disabled) return
    submitting.current = true
    setPending(key)
    try {
      await context.send(action)
    } catch (error) {
      toast.error('Unable to send follow-up', {
        description: error instanceof Error ? error.message : 'Please try again.',
      })
    } finally {
      submitting.current = false
      setPending(null)
    }
  }
  return (
    <div className="mt-5 flex flex-col border-t border-border/60 pt-4" aria-label="Suggested follow-ups">
      {actions.map((action, index) => {
        const key = `${document?.document_id}:${document?.revision}:${index}`
        return (
          <button
            key={key}
            type="button"
            disabled={context.disabled || pending !== null}
            aria-busy={pending === key}
            onClick={() => void send(action, key)}
            className="flex w-full items-start gap-3 rounded-lg px-2 py-3 text-left text-[15px] leading-relaxed transition-colors hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-default disabled:opacity-50"
          >
            <HugeiconsIcon icon={ArrowTurnForwardIcon} className="mt-1 size-4 shrink-0" aria-hidden="true" />
            <span className="min-w-0 flex-1 break-words">{action.label}</span>
          </button>
        )
      })}
    </div>
  )
}
