import { useUserAuth } from '@/contexts/UserAuthContext'
import { customFetch } from '@/shared/api'
import type { ChatSuggestion, ChatSuggestionsResponse } from '@/shared/api/generated/model'
import { Search01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQuery } from '@tanstack/react-query'
import { motion, useReducedMotion } from 'framer-motion'
import { useEffect, useState } from 'react'
import { FALLBACK_SUGGESTED_PROMPTS } from './suggestedPromptFallbacks'

export async function consumeSuggestedPrompt(item: ChatSuggestion): Promise<void> {
  if (item.id.startsWith('fallback:')) return
  await customFetch('/chat-suggestions/consumed', { method: 'POST', body: item })
}

export function SuggestedPrompts({
  onSelect,
  paused = false,
  visible = true,
}: {
  onSelect: (item: ChatSuggestion) => void
  paused?: boolean
  visible?: boolean
}) {
  const { me } = useUserAuth()
  const actor = me?.id
  const reducedMotion = useReducedMotion()
  const [offset, setOffset] = useState(0)
  const [hovered, setHovered] = useState(false)
  const [focused, setFocused] = useState(false)
  const [snapshot, setSnapshot] = useState<{
    actor: string
    data: ChatSuggestionsResponse
  } | null>(null)
  const query = useQuery({
    queryKey: ['chat-suggestions', actor],
    queryFn: ({ signal }) => customFetch<ChatSuggestionsResponse>('/chat-suggestions', { signal }),
    enabled: Boolean(actor),
    networkMode: 'always',
    retry: false,
    staleTime: 15_000,
    refetchInterval: 30_000,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
  })

  useEffect(() => {
    if (!actor || !query.data) return
    if (query.data.status === 'disabled') {
      setSnapshot(null)
      return
    }
    // Keep the last successful batch through refreshes and transport failures.
    // A successful empty batch also supersedes stale suggestions. Adopt it
    // when idle, without moving a question during selection.
    if (
      (query.data.items?.length || query.data.status === 'ready') &&
      !paused &&
      !hovered &&
      !focused &&
      snapshot?.data !== query.data
    ) {
      setSnapshot({ actor, data: query.data })
      if (snapshot?.data.items !== query.data.items) setOffset(0)
    }
  }, [actor, query.data, snapshot, paused, hovered, focused])

  const data = snapshot && snapshot.actor === actor ? snapshot.data : query.data
  // Only an initial pending batch gets examples. A successful empty result is intentional.
  const coldStart = data?.status === 'pending' && !data.generated_at && !data.items?.length
  const available = data?.items?.length
    ? data.items.filter((item) => item.title === item.prompt && [...item.prompt].length <= 80)
    : coldStart
      ? FALLBACK_SUGGESTED_PROMPTS
      : []
  const disabled = !actor || query.data?.status === 'disabled'
  useEffect(() => {
    if (!visible || disabled || paused || hovered || focused || available.length <= 5) return
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') {
        setOffset((value) => (value + 5) % available.length)
      }
    }, 20_000)
    return () => window.clearInterval(timer)
  }, [available, disabled, paused, hovered, focused, visible])

  useEffect(() => {
    if (!visible) {
      setHovered(false)
      setFocused(false)
    }
  }, [visible])

  // On a first visit, read the persisted batch before choosing generic prompts.
  if (!visible || disabled || (!data && query.isPending) || !available.length) return null
  const items = Array.from(
    { length: Math.min(5, available.length) },
    (_, index) => available[(offset + index) % available.length]
  )
  return (
    <div
      className="flex w-full flex-col items-start gap-1"
      aria-label="Suggested prompts"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      onFocusCapture={() => setFocused(true)}
      onBlurCapture={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setFocused(false)
      }}
    >
      {coldStart && <span className="text-xs text-muted-foreground">Try a question</span>}
      {items.map((item, index) => (
        <motion.button
          key={`${offset}:${item.id}`}
          type="button"
          initial={reducedMotion ? false : { opacity: 0, y: -7 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{
            duration: reducedMotion ? 0 : 0.48,
            delay: reducedMotion ? 0 : 0.08 + index * 0.075,
            ease: [0.22, 1, 0.36, 1],
          }}
          onClick={() => onSelect(item)}
          className="group flex w-full items-start gap-2.5 rounded-sm py-1.5 text-left text-[14px]/[22px] text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
        >
          <HugeiconsIcon
            icon={Search01Icon}
            size={15}
            strokeWidth={1.5}
            aria-hidden="true"
            className="mt-[3px] shrink-0 text-subtle transition-colors group-hover:text-secondary-text"
          />
          <span>{item.prompt}</span>
        </motion.button>
      ))}
    </div>
  )
}
