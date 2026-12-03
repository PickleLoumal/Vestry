import { cn } from '@/lib/utils'
import { AutoFocusPlugin } from '@lexical/react/LexicalAutoFocusPlugin'
import { LexicalComposer } from '@lexical/react/LexicalComposer'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { ContentEditable } from '@lexical/react/LexicalContentEditable'
import { LexicalErrorBoundary } from '@lexical/react/LexicalErrorBoundary'
import { HistoryPlugin } from '@lexical/react/LexicalHistoryPlugin'
import { OnChangePlugin } from '@lexical/react/LexicalOnChangePlugin'
import { RichTextPlugin } from '@lexical/react/LexicalRichTextPlugin'
import {
  $addUpdateTag,
  $createParagraphNode,
  $createTextNode,
  $getRoot,
  COMMAND_PRIORITY_HIGH,
  type EditorState,
  KEY_DOWN_COMMAND,
} from 'lexical'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { $createAccountMentionNode, AccountMentionNode } from './AccountMentionNode'
import { ChatMentionPlugin } from './AccountMentionPlugin'
import { $deleteAdjacentMention } from './mentionDeletion'
import { serializeCurrentEditor } from './serialization'
import { type ChatMention, chatMentionsEqual } from './types'

const EXTERNAL_TEXT_SYNC_TAG = 'vestry-chat-composer-external-sync'

const WELCOME_PLACEHOLDERS = [
  'Ask anything about your money',
  'Type @ to choose an account',
  'Type @ to choose a plugin',
  'Shift + Enter for a new line',
] as const

const COMPOSER_PLACEHOLDER_BY_VARIANT = {
  welcome: WELCOME_PLACEHOLDERS[0],
  followUp: 'Ask a follow-up',
} as const

export type ChatComposerPlaceholderVariant = keyof typeof COMPOSER_PLACEHOLDER_BY_VARIANT

function Placeholder({
  variant,
  text,
  compact = false,
}: {
  variant: ChatComposerPlaceholderVariant
  text?: string | null
  compact?: boolean
}) {
  const [index, setIndex] = useState(0)
  const reduceMotion = useReducedMotion()
  const rotates = variant === 'welcome' && text == null

  useEffect(() => {
    if (!rotates) return
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'hidden') return
      setIndex((current) => (current + 1) % WELCOME_PLACEHOLDERS.length)
    }, 4000)
    return () => window.clearInterval(timer)
  }, [rotates])

  const placeholder =
    text ?? (rotates ? WELCOME_PLACEHOLDERS[index] : COMPOSER_PLACEHOLDER_BY_VARIANT[variant])

  return (
    <div
      aria-hidden="true"
      className={cn(
        'pointer-events-none absolute top-1 text-[14px] leading-[1.5] text-subtle',
        compact ? 'left-0 right-0 truncate whitespace-nowrap' : 'left-1.5'
      )}
    >
      {rotates ? (
        <AnimatePresence initial={false} mode="wait">
          <motion.span
            key={placeholder}
            className="block"
            initial={{ opacity: 0, y: reduceMotion ? 0 : 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: reduceMotion ? 0 : -4 }}
            transition={{ duration: reduceMotion ? 0 : 0.16, ease: [0.22, 1, 0.36, 1] }}
          >
            {placeholder}
          </motion.span>
        </AnimatePresence>
      ) : (
        placeholder
      )}
    </div>
  )
}

function ChangeBridge({
  onChange,
}: {
  onChange: (payload: { query: string; mentions: ChatMention[] }) => void
}) {
  const lastPayloadRef = useRef<{ query: string; mentions: ChatMention[] } | null>(null)

  return (
    <OnChangePlugin
      ignoreSelectionChange
      onChange={(editorState: EditorState, _editor, tags) => {
        editorState.read(() => {
          const payload = serializeCurrentEditor()
          const previous = lastPayloadRef.current
          if (
            previous?.query === payload.query &&
            chatMentionsEqual(previous.mentions, payload.mentions)
          ) {
            return
          }
          lastPayloadRef.current = payload
          if (!tags.has(EXTERNAL_TEXT_SYNC_TAG)) onChange(payload)
        })
      }}
    />
  )
}

function SendCommandPlugin({
  disabled,
  canSend,
  onQueue,
  onSend,
}: {
  disabled: boolean
  canSend: boolean
  onQueue?: () => void
  onSend: () => void
}) {
  const [editor] = useLexicalComposerContext()
  useEffect(() => {
    return editor.registerCommand<KeyboardEvent>(
      KEY_DOWN_COMMAND,
      (event) => {
        const nativeKeyboardEvent = (event as KeyboardEvent & { nativeEvent?: KeyboardEvent })
          .nativeEvent
        const isImeComposing =
          event.isComposing || (nativeKeyboardEvent?.isComposing ?? false) || event.keyCode === 229
        const shouldSend = event.key === 'Enter' && !event.shiftKey && !isImeComposing

        if (event.key === 'Tab' && !event.shiftKey && !event.ctrlKey && !event.metaKey &&
          !event.altKey && !isImeComposing && !disabled && canSend && onQueue) {
          event.preventDefault()
          onQueue()
          return true
        }
        if (!shouldSend) {
          if (event.key === 'Backspace' || event.key === 'Delete') {
            let handledDelete = false
            editor.update(() => {
              handledDelete = $deleteAdjacentMention(event.key === 'Backspace')
            })
            if (handledDelete) {
              event.preventDefault()
              return true
            }
          }
          return false
        }
        event.preventDefault()
        if (!disabled && canSend) {
          onSend()
        }
        return true
      },
      COMMAND_PRIORITY_HIGH
    )
  }, [canSend, disabled, editor, onQueue, onSend])
  return null
}

function EditableStatePlugin({ disabled }: { disabled: boolean }) {
  const [editor] = useLexicalComposerContext()
  useEffect(() => {
    editor.setEditable(!disabled)
  }, [disabled, editor])
  return null
}

function FocusRequestPlugin({ focusKey }: { focusKey: number }) {
  const [editor] = useLexicalComposerContext()
  useEffect(() => {
    if (focusKey <= 0) {
      return
    }
    editor.focus()
  }, [editor, focusKey])
  return null
}

function ExternalTextSyncPlugin({ input, mentions }: { input: string; mentions: ChatMention[] }) {
  const [editor] = useLexicalComposerContext()
  useEffect(() => {
    const safeMentions = Array.isArray(mentions) ? mentions : []
    editor.update(() => {
      // Compare against the pending editor state: a newly mounted follow-up
      // composer can receive its prefill and its clear before Lexical commits.
      const current = serializeCurrentEditor()
      if (current.query === input && current.mentions.length > 0 && safeMentions.length === 0) {
        return
      }
      if (current.query === input && chatMentionsEqual(current.mentions, safeMentions)) {
        return
      }
      $addUpdateTag(EXTERNAL_TEXT_SYNC_TAG)
      const root = $getRoot()
      root.clear()
      const paragraph = $createParagraphNode()
      let cursor = 0
      for (const mention of safeMentions) {
        const token = `@${mention.label_snapshot}`
        const foundAt = input.indexOf(token, cursor)
        if (foundAt === -1) continue
        if (foundAt > cursor) {
          paragraph.append($createTextNode(input.slice(cursor, foundAt)))
        }
        paragraph.append($createAccountMentionNode(mention))
        cursor = foundAt + token.length
      }
      if (cursor < input.length) {
        paragraph.append($createTextNode(input.slice(cursor)))
      }
      root.append(paragraph)
      paragraph.selectEnd()
    })
  }, [editor, input, mentions])
  return null
}

export function ChatComposer({
  input,
  mentions = [],
  dropUp = false,
  placeholderVariant = 'followUp',
  placeholderText = null,
  disabled,
  canSend,
  focusKey = 0,
  mentionMenuOpenKey = 0,
  onMentionMenuOpenChange,
  compact = false,
  onPayloadChange,
  onAddFiles,
  onEnableMission,
  onQueue,
  onSend,
}: {
  input: string
  mentions: ChatMention[]
  dropUp?: boolean
  placeholderVariant?: ChatComposerPlaceholderVariant
  placeholderText?: string | null
  disabled: boolean
  canSend: boolean
  focusKey?: number
  mentionMenuOpenKey?: number
  onMentionMenuOpenChange?: (open: boolean) => void
  compact?: boolean
  onPayloadChange: (payload: { query: string; mentions: ChatMention[] }) => void
  onAddFiles?: () => void
  onEnableMission?: () => void
  onQueue?: () => void
  onSend: () => void
}) {
  const initialConfig = useMemo(
    () => ({
      namespace: 'VestryChatComposer',
      nodes: [AccountMentionNode],
      editable: true,
      onError(error: Error) {
        throw error
      },
    }),
    []
  )

  return (
    <LexicalComposer initialConfig={initialConfig}>
      <div className="relative">
        <RichTextPlugin
          contentEditable={
            <ContentEditable
              className={cn(
                'w-full overflow-y-auto bg-transparent pr-0 text-[14px] font-normal leading-[1.5] tracking-[-0.01em] text-foreground outline-none [font-family:var(--font-family-sans)] [font-feature-settings:normal] [font-variant-numeric:normal] disabled:cursor-not-allowed disabled:opacity-50',
                compact
                  ? 'min-h-7 max-h-[120px] py-[3px] pl-0'
                  : 'min-h-[38px] max-h-[200px] py-1 pl-1.5'
              )}
              spellCheck={false}
            />
          }
          placeholder={
            <Placeholder variant={placeholderVariant} text={placeholderText} compact={compact} />
          }
          ErrorBoundary={LexicalErrorBoundary}
        />
        <HistoryPlugin />
        {placeholderVariant !== 'welcome' ? <AutoFocusPlugin /> : null}
        <ChangeBridge onChange={onPayloadChange} />
        <ExternalTextSyncPlugin input={input} mentions={mentions} />
        <FocusRequestPlugin focusKey={focusKey} />
        <EditableStatePlugin disabled={disabled} />
        <SendCommandPlugin disabled={disabled} canSend={canSend} onQueue={onQueue} onSend={onSend} />
        <ChatMentionPlugin
          disabled={disabled}
          dropUp={dropUp}
          openRequestKey={mentionMenuOpenKey}
          onOpenChange={onMentionMenuOpenChange}
          onAddFiles={onAddFiles}
          onEnableMission={onEnableMission}
        />
      </div>
    </LexicalComposer>
  )
}
