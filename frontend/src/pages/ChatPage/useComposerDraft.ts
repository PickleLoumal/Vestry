import { CHAT_DRAFT_STORAGE_PREFIX } from '@/shared/userStorage'
import type { ChatFileAttachment, ChatImageAttachment, ChatTurnSubmission } from '@/components/chat/chatTurnQueue'
import { type SetStateAction, useCallback, useLayoutEffect, useRef, useState } from 'react'
import { getStorageItem, scopedChatStorageKey, setStorageItem } from './chatStreamUtils'
import { type ChatMention, chatMentionsEqual } from './mentions/types'

type ComposerDraft = {
  input: string
  mentions: ChatMention[]
  images: ChatImageAttachment[]
  files: ChatFileAttachment[]
}

function readComposerDraft(raw: string | null): ComposerDraft {
  let draft: Partial<ComposerDraft> | null = null
  try {
    if (raw) draft = JSON.parse(raw)
  } catch {
    // A malformed local draft opens an empty composer.
  }
  return {
    input: typeof draft?.input === 'string' ? draft.input : '',
    mentions: Array.isArray(draft?.mentions) ? draft.mentions : [],
    images: Array.isArray(draft?.images) ? draft.images : [],
    files: Array.isArray(draft?.files) ? draft.files : [],
  }
}

function encodeDraft(draft: ComposerDraft) {
  return JSON.stringify({
    ...draft,
    images: draft.images.map(({ previewUrl: _, ...image }) => image),
  })
}

export function draftStorageKey(sessionId: string, userId: string | null | undefined) {
  return scopedChatStorageKey(`${CHAT_DRAFT_STORAGE_PREFIX}${sessionId}`, userId)
}

export function restoreInterruptedDraft(threadId: string, actorId: string | null, inputs: ChatTurnSubmission[]) {
  const key = draftStorageKey(threadId, actorId)
  window.dispatchEvent(new CustomEvent('flush-chat-draft', { detail: key }))
  const draft = readComposerDraft(getStorageItem(key))
  const merged = encodeDraft({
    input: [...inputs.map(input => input.query), draft.input].filter(Boolean).join('\n\n'),
    mentions: [...inputs.flatMap(input => input.mentions), ...draft.mentions],
    images: [...inputs.flatMap(input => input.images ?? []), ...draft.images],
    files: [...inputs.flatMap(input => input.files ?? []), ...draft.files],
  })
  localStorage.setItem(key, merged)
  window.dispatchEvent(new StorageEvent('storage', { key, newValue: merged }))
}

export function useComposerDraft(key: string, onChange: () => void) {
  const [draft, setDraft] = useState(() => readComposerDraft(null))
  const owner = useRef({
    key,
    draft,
    raw: null as string | null,
    timer: undefined as number | undefined,
  })

  const flush = useCallback(() => {
    const state = owner.current
    if (state.timer === undefined) return
    window.clearTimeout(state.timer)
    state.timer = undefined
    state.raw = encodeDraft(state.draft)
    setStorageItem(state.key, state.raw)
  }, [])

  useLayoutEffect(() => {
    const restore = () => {
      const raw = getStorageItem(key)
      const draft = readComposerDraft(raw)
      owner.current = { key, raw, draft, timer: undefined }
      setDraft(draft)
      onChange()
    }
    restore()
    const onStorage = (event: StorageEvent) => {
      if (
        (event.key === key || event.key === null) &&
        owner.current.timer === undefined &&
        owner.current.raw !== getStorageItem(key)
      )
        restore()
    }
    const onFlush = (event: Event) => {
      if ((event as CustomEvent<string>).detail === key) flush()
    }
    window.addEventListener('flush-chat-draft', onFlush)
    window.addEventListener('storage', onStorage)
    return () => {
      window.removeEventListener('flush-chat-draft', onFlush)
      window.removeEventListener('storage', onStorage)
      flush()
    }
  }, [key, flush, onChange])

  const edit = useCallback(
    <K extends keyof ComposerDraft>(field: K, action: SetStateAction<ComposerDraft[K]>) => {
      const state = owner.current
      const prior = state.draft[field]
      const value = typeof action === 'function' ? action(prior) : action
      if (prior === value) return
      state.draft = { ...state.draft, [field]: value }
      onChange()
      setDraft(state.draft)
      window.clearTimeout(state.timer)
      state.timer = window.setTimeout(flush, 250)
    },
    [flush, onChange]
  )

  const consumeDraft = useCallback(() => {
    const state = owner.current
    window.clearTimeout(state.timer)
    state.timer = undefined
    const raw = getStorageItem(state.key)
    if (raw === state.raw) {
      state.draft = readComposerDraft(null)
      state.raw = encodeDraft(state.draft)
      setStorageItem(state.key, state.raw)
    } else {
      // Another window replaced the submitted draft while this receipt was in flight.
      state.raw = raw
      state.draft = readComposerDraft(raw)
    }
    setDraft(state.draft)
  }, [])

  const setInput = useCallback((value: SetStateAction<string>) => edit('input', value), [edit])
  const setImages = useCallback(
    (value: SetStateAction<ChatImageAttachment[]>) => edit('images', value),
    [edit]
  )
  const setFiles = useCallback(
    (value: SetStateAction<ChatFileAttachment[]>) => edit('files', value),
    [edit]
  )
  const setMentions = useCallback(
    (value: ChatMention[]) => {
      edit('mentions', (prior) => (chatMentionsEqual(value, prior) ? prior : value))
    },
    [edit]
  )
  return { draft, setInput, setImages, setFiles, setMentions, consumeDraft }
}
