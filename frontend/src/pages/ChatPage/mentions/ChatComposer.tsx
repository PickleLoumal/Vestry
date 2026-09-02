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
  $createParagraphNode,
  $createTextNode,
  $getRoot,
  $getSelection,
  $isElementNode,
  $isNodeSelection,
  $isRangeSelection,
  $isTextNode,
  COMMAND_PRIORITY_HIGH,
  type EditorState,
  KEY_DOWN_COMMAND,
} from 'lexical'
import { useEffect, useMemo, useRef } from 'react'
import {
  $createAccountMentionNode,
  $isAccountMentionNode,
  AccountMentionNode,
} from './AccountMentionNode'
import { ChatMentionPlugin } from './AccountMentionPlugin'
import { serializeCurrentEditor } from './serialization'
import { type ChatMention, chatMentionsEqual } from './types'

const EXTERNAL_TEXT_SYNC_TAG = 'vestry-chat-composer-external-sync'

const COMPOSER_PLACEHOLDER_BY_VARIANT = {
  welcome: 'Ask anything about your money, @ for accounts and plugins',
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
  return (
    <div
      className={cn(
        'pointer-events-none absolute top-1 text-[14px] leading-[1.5] text-zinc-400',
        compact ? 'left-0 right-0 truncate whitespace-nowrap' : 'left-1.5'
      )}
    >
      {text ?? COMPOSER_PLACEHOLDER_BY_VARIANT[variant]}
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
        if (tags.has(EXTERNAL_TEXT_SYNC_TAG)) return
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
          onChange(payload)
        })
      }}
    />
  )
}

function SendCommandPlugin({
  disabled,
  canSend,
  onSend,
}: {
  disabled: boolean
  canSend: boolean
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

        if (!shouldSend) {
          if (event.key === 'Backspace' || event.key === 'Delete') {
            let handledDelete = false
            editor.update(() => {
              const selection = $getSelection()
              if ($isRangeSelection(selection) && selection.isCollapsed()) {
                const anchor = selection.anchor
                const node = anchor.getNode()
                let target = null
                if ($isTextNode(node)) {
                  const text = node.getTextContent()
                  target =
                    event.key === 'Backspace' && text.slice(0, anchor.offset).trim() === ''
                      ? node.getPreviousSibling()
                      : event.key === 'Delete' && text.slice(anchor.offset).trim() === ''
                        ? node.getNextSibling()
                        : null
                } else if ($isElementNode(node)) {
                  target =
                    event.key === 'Backspace' && anchor.offset > 0
                      ? node.getChildAtIndex(anchor.offset - 1)
                      : event.key === 'Delete'
                        ? node.getChildAtIndex(anchor.offset)
                        : null
                }
                if ($isAccountMentionNode(target)) {
                  target.remove()
                  handledDelete = true
                }
              } else if ($isNodeSelection(selection)) {
                const nodes = selection.getNodes()
                for (const node of nodes) {
                  if ($isAccountMentionNode(node)) {
                    node.remove()
                    handledDelete = true
                  }
                }
              }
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
  }, [canSend, disabled, editor, onSend])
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
    let current = { query: '', mentions: [] as ChatMention[] }
    editor.getEditorState().read(() => {
      current = serializeCurrentEditor()
    })
    if (current.query === input && current.mentions.length > 0 && safeMentions.length === 0) {
      return
    }
    if (current.query === input && chatMentionsEqual(current.mentions, safeMentions)) {
      return
    }
    editor.update(
      () => {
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
      },
      { tag: EXTERNAL_TEXT_SYNC_TAG }
    )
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
  compact = false,
  onPayloadChange,
  onAddFiles,
  onEnableMission,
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
  compact?: boolean
  onPayloadChange: (payload: { query: string; mentions: ChatMention[] }) => void
  onAddFiles?: () => void
  onEnableMission?: () => void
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
                'w-full overflow-y-auto bg-transparent pr-0 text-[14px] font-normal leading-[1.5] tracking-[-0.01em] text-zinc-900 outline-none [font-family:var(--font-family-sans)] [font-feature-settings:normal] [font-variant-numeric:normal] disabled:cursor-not-allowed disabled:opacity-50',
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
        <AutoFocusPlugin />
        <ChangeBridge onChange={onPayloadChange} />
        <ExternalTextSyncPlugin input={input} mentions={mentions} />
        <FocusRequestPlugin focusKey={focusKey} />
        <EditableStatePlugin disabled={disabled} />
        <SendCommandPlugin disabled={disabled} canSend={canSend} onSend={onSend} />
        <ChatMentionPlugin
          disabled={disabled}
          dropUp={dropUp}
          openRequestKey={mentionMenuOpenKey}
          onAddFiles={onAddFiles}
          onEnableMission={onEnableMission}
        />
      </div>
    </LexicalComposer>
  )
}
