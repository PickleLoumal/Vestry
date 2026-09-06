import {
  accountPreviewQueryKey,
  fetchAccountPreview,
} from '@/components/accounts/accountPreviewApi'
import {
  CodexCommandMenu,
  CodexCommandMenuItem,
  CodexCommandMenuList,
} from '@/components/codex/CodexCommandMenu'
import { MoneyParts } from '@/components/common/MoneyParts'
import { VESTRY_PLUGINS, type VestryPlugin } from '@/pages/PluginsPage/catalog'
import { type AccountResponse, useListAccountsAccountsGet } from '@/shared/api'
import { Attachment01Icon, CreditCardIcon, SchoolTieIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { useQueryClient } from '@tanstack/react-query'
import {
  $createTextNode,
  $getNodeByKey,
  $getSelection,
  $isRangeSelection,
  $isTextNode,
  COMMAND_PRIORITY_CRITICAL,
  KEY_DOWN_COMMAND,
  type NodeKey,
} from 'lexical'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { $createAccountMentionNode } from './AccountMentionNode'
import { type ChatMention, mentionFromAccount, mentionFromPlugin } from './types'

type TypedTriggerState = {
  kind: 'typed'
  nodeKey: NodeKey
  startOffset: number
  endOffset: number
  query: string
}

type TriggerState = TypedTriggerState | { kind: 'manual'; query: '' }

type MentionCandidate =
  | { kind: 'add-files' }
  | { kind: 'add-mission' }
  | { kind: 'plugin'; plugin: VestryPlugin }
  | { kind: 'account'; account: AccountResponse }

/** Gap between caret line and the mention menu (matches former mt-2 / mb-2). */
const MENTION_MENU_GAP_PX = 8
export const CHAT_MENTION_KEY_COMMAND_PRIORITY = COMMAND_PRIORITY_CRITICAL

/** ISO date `YYYY-MM-DD`; missing activity sorts last. */
function compareLastActivityDesc(a: AccountResponse, b: AccountResponse): number {
  const da = a.last_activity_date
  const db = b.last_activity_date
  if (da && db) return db.localeCompare(da)
  if (da && !db) return -1
  if (!da && db) return 1
  return 0
}

function accountMenuIdentity(account: AccountResponse) {
  const explicitLast4 = account.card_last4?.replace(/\D/g, '').slice(-4) ?? ''
  const nameMatch = account.name.trim().match(/^(.*?)[\s(（]*([0-9]{4})[)）]?\s*$/)
  const inferredLast4 = nameMatch?.[2] ?? ''
  const last4 = explicitLast4.length === 4 ? explicitLast4 : inferredLast4
  const name =
    inferredLast4 && (!explicitLast4 || explicitLast4 === inferredLast4)
      ? nameMatch?.[1]?.trim() || account.name
      : account.name

  return (
    <>
      <span className="vestry-type-normal text-zinc-900">{name}</span>
      {last4 ? (
        <span className="vestry-type-small ml-1.5 whitespace-nowrap text-zinc-400">
          <span className="mr-1 tracking-[0.16em]">····</span>
          <span className="tabular-nums">{last4}</span>
        </span>
      ) : null}
    </>
  )
}

function handleMentionMenuKeyDown({
  event,
  candidates,
  activeIndex,
  setActiveIndex,
  dismiss,
  select,
}: {
  event: KeyboardEvent
  candidates: MentionCandidate[]
  activeIndex: number
  setActiveIndex: (update: (current: number) => number) => void
  dismiss: () => void
  select: (candidate: MentionCandidate) => void
}): boolean {
  if (event.key === 'Escape') {
    event.preventDefault()
    dismiss()
    return true
  }
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault()
    const direction = event.key === 'ArrowDown' ? 1 : -1
    setActiveIndex((current) => {
      const start = current < 0 ? (direction > 0 ? -1 : 0) : current
      return (start + direction + candidates.length) % candidates.length
    })
    return true
  }
  if (event.key !== 'Enter' || event.metaKey || event.ctrlKey || event.shiftKey) return false

  event.preventDefault()
  event.stopPropagation()
  const selectedCandidate = candidates[activeIndex >= 0 ? activeIndex : 0]
  if (selectedCandidate) select(selectedCandidate)
  return true
}

function findMentionTrigger(
  textBeforeCaret: string
): { startOffset: number; query: string } | null {
  const match = /(^|\s)@([^\s@]*)$/.exec(textBeforeCaret)
  if (!match) return null
  return {
    startOffset: textBeforeCaret.length - (match[2]?.length ?? 0) - 1,
    query: match[2] ?? '',
  }
}

// Lexical helper naming convention uses a `$` prefix for editor-state mutations.
// biome-ignore lint/style/useNamingConvention: Match Lexical helper naming.
export function $insertChatMentionAtTrigger(
  trigger: TypedTriggerState,
  mention: ChatMention
): boolean {
  const node = $getNodeByKey(trigger.nodeKey)
  if (!$isTextNode(node)) {
    return false
  }

  const text = node.getTextContent()
  const before = text.slice(0, trigger.startOffset)
  const after = text.slice(trigger.endOffset)
  const mentionNode = $createAccountMentionNode(mention)

  if (before.length > 0) {
    node.setTextContent(before)
    node.insertAfter(mentionNode)
  } else {
    node.replace(mentionNode)
  }

  const trailingText = after.length > 0 ? after : ' '
  const trailingNode = $createTextNode(trailingText)
  mentionNode.insertAfter(trailingNode)
  const caretOffset = trailingText.startsWith(' ') ? 1 : 0
  trailingNode.select(caretOffset, caretOffset)
  return true
}

// Lexical helper naming convention uses a `$` prefix for editor-state mutations.
// biome-ignore lint/style/useNamingConvention: Match Lexical helper naming.
function $insertChatMentionAtSelection(mention: ChatMention): boolean {
  const selection = $getSelection()
  if (!$isRangeSelection(selection) || !selection.isCollapsed()) return false

  const mentionNode = $createAccountMentionNode(mention)
  const trailingNode = $createTextNode(' ')
  selection.insertNodes([mentionNode, trailingNode])
  trailingNode.select(1, 1)
  return true
}

export function ChatMentionPlugin({
  disabled,
  dropUp = false,
  openRequestKey = 0,
  onOpenChange,
  onAddFiles,
  onEnableMission,
}: {
  disabled: boolean
  dropUp?: boolean
  openRequestKey?: number
  onOpenChange?: (open: boolean) => void
  onAddFiles?: () => void
  onEnableMission?: () => void
}) {
  const [editor] = useLexicalComposerContext()
  const queryClient = useQueryClient()
  const { data: accountsRes } = useListAccountsAccountsGet()
  const accounts = accountsRes?.data ?? []
  const [trigger, setTrigger] = useState<TriggerState | null>(null)
  const triggerRef = useRef(trigger)
  triggerRef.current = trigger
  const handledRequest = useRef(0)
  const [activeIndex, setActiveIndex] = useState(-1)
  /** Menu bounds relative to the Lexical composer's `relative` wrapper. */
  const [menuPosition, setMenuPosition] = useState({ left: 0, top: 0, width: 0 })

  useEffect(() => {
    if (disabled || openRequestKey <= 0 || handledRequest.current === openRequestKey) return
    handledRequest.current = openRequestKey
    if (triggerRef.current) {
      setTrigger(null)
      return
    }
    editor.focus(() => {
      setTrigger({ kind: 'manual', query: '' })
      setActiveIndex(0)
    })
  }, [disabled, editor, openRequestKey])

  useEffect(() => {
    onOpenChange?.(Boolean(trigger))
  }, [onOpenChange, trigger])

  const accountCandidates = useMemo(() => {
    const needle = trigger?.query.trim().toLowerCase() ?? ''
    return accounts
      .filter((account) => account.name.toLowerCase().includes(needle))
      .sort((a, b) => {
        const byActivity = compareLastActivityDesc(a, b)
        if (byActivity !== 0) return byActivity
        const rank = (account: AccountResponse) =>
          account.type === 'asset' || account.type === 'liability' || account.type === 'credit_card'
            ? 0
            : 1
        return rank(a) - rank(b) || a.name.localeCompare(b.name)
      })
  }, [accounts, trigger?.query])

  const pluginCandidates = useMemo(() => {
    const needle = trigger?.query.trim().toLowerCase() ?? ''
    return VESTRY_PLUGINS.filter((plugin) =>
      `${plugin.name} ${plugin.description}`.toLowerCase().includes(needle)
    )
  }, [trigger?.query])

  const candidates = useMemo<MentionCandidate[]>(
    () => [
      ...(trigger?.kind === 'manual'
        ? [
            { kind: 'add-files' as const },
            ...(onEnableMission ? [{ kind: 'add-mission' as const }] : []),
          ]
        : []),
      ...pluginCandidates.map((plugin) => ({ kind: 'plugin' as const, plugin })),
      ...accountCandidates.map((account) => ({ kind: 'account' as const, account })),
    ],
    [accountCandidates, onEnableMission, pluginCandidates, trigger?.kind]
  )

  const manualCandidateCount = trigger?.kind === 'manual' ? 1 + Number(Boolean(onEnableMission)) : 0

  useLayoutEffect(() => {
    if (!trigger || disabled) {
      setMenuPosition({ left: 0, top: 0, width: 0 })
      return
    }

    const measureMenuPosition = () => {
      const root = editor.getRootElement()
      const container = root?.parentElement
      const composerShell = container?.closest<HTMLElement>('[data-chat-input-mode]')
      if (!container || !composerShell) return

      const containerRect = container.getBoundingClientRect()
      const shellRect = composerShell.getBoundingClientRect()
      const next = {
        left: shellRect.left - containerRect.left,
        top:
          (dropUp ? shellRect.top : shellRect.bottom) -
          containerRect.top +
          (dropUp ? -MENTION_MENU_GAP_PX : MENTION_MENU_GAP_PX),
        width: shellRect.width,
      }
      setMenuPosition((current) =>
        current.left === next.left && current.top === next.top && current.width === next.width
          ? current
          : next
      )
    }

    measureMenuPosition()
    const root = editor.getRootElement()
    root?.addEventListener('scroll', measureMenuPosition, { passive: true })
    window.addEventListener('resize', measureMenuPosition)
    return () => {
      root?.removeEventListener('scroll', measureMenuPosition)
      window.removeEventListener('resize', measureMenuPosition)
    }
  }, [editor, disabled, dropUp, trigger])

  useEffect(() => {
    return editor.registerUpdateListener(({ editorState }) => {
      if (disabled) {
        setTrigger(null)
        return
      }
      editorState.read(() => {
        const selection = $getSelection()
        if (!$isRangeSelection(selection) || !selection.isCollapsed()) {
          setTrigger(null)
          return
        }
        const anchor = selection.anchor
        const node = anchor.getNode()
        if (!$isTextNode(node)) {
          setTrigger(null)
          return
        }
        const before = node.getTextContent().slice(0, anchor.offset)
        const match = findMentionTrigger(before)
        if (!match) {
          setTrigger(null)
          return
        }
        setTrigger({
          kind: 'typed',
          nodeKey: node.getKey(),
          startOffset: match.startOffset,
          endOffset: anchor.offset,
          query: match.query,
        })
        setActiveIndex(0)
      })
    })
  }, [disabled, editor])

  const insertAccount = useCallback(
    (account: AccountResponse) => {
      if (!trigger) return
      const mention = mentionFromAccount(account)
      editor.update(() => {
        if (trigger.kind === 'typed') $insertChatMentionAtTrigger(trigger, mention)
        else $insertChatMentionAtSelection(mention)
      })
      void queryClient.prefetchQuery({
        queryKey: accountPreviewQueryKey(account.id),
        queryFn: () => fetchAccountPreview(account.id),
      })
      setTrigger(null)
    },
    [editor, queryClient, trigger]
  )

  const insertPlugin = useCallback(
    (plugin: VestryPlugin) => {
      if (!trigger) return
      editor.update(() => {
        const mention = mentionFromPlugin(plugin)
        if (trigger.kind === 'typed') $insertChatMentionAtTrigger(trigger, mention)
        else $insertChatMentionAtSelection(mention)
      })
      setTrigger(null)
    },
    [editor, trigger]
  )

  const insertCandidate = useCallback(
    (candidate: MentionCandidate) => {
      if (candidate.kind === 'add-files') {
        setTrigger(null)
        onAddFiles?.()
      } else if (candidate.kind === 'add-mission') {
        setTrigger(null)
        onEnableMission?.()
      } else if (candidate.kind === 'plugin') insertPlugin(candidate.plugin)
      else insertAccount(candidate.account)
    },
    [insertAccount, insertPlugin, onAddFiles, onEnableMission]
  )

  useEffect(() => {
    return editor.registerCommand<KeyboardEvent>(
      KEY_DOWN_COMMAND,
      (event) => {
        if (!trigger || candidates.length === 0) return false
        return handleMentionMenuKeyDown({
          event,
          candidates,
          activeIndex,
          setActiveIndex,
          dismiss: () => setTrigger(null),
          select: insertCandidate,
        })
      },
      CHAT_MENTION_KEY_COMMAND_PRIORITY
    )
  }, [activeIndex, candidates, editor, insertCandidate, trigger])

  if (!trigger || candidates.length === 0) return null

  return (
    <CodexCommandMenu
      aria-label="Mention"
      className="absolute z-50"
      style={{
        left: menuPosition.left,
        top: menuPosition.top,
        width: menuPosition.width || undefined,
        transform: dropUp ? 'translateY(-100%)' : undefined,
      }}
    >
      <CodexCommandMenuList>
        {trigger.kind === 'manual' ? (
          <section aria-label="Add">
            <div className="sticky top-0 z-10 bg-white px-2 py-1 text-[14px] leading-5 text-zinc-400">
              Add
            </div>
            <CodexCommandMenuItem
              icon={
                <HugeiconsIcon
                  icon={Attachment01Icon}
                  size={17}
                  strokeWidth={1.7}
                  className="shrink-0 text-zinc-900"
                  aria-hidden
                />
              }
              title="Files and folders"
              selected={activeIndex === 0}
              data-mention-row="add-files"
              onMouseEnter={() => setActiveIndex(0)}
              onClick={() => insertCandidate({ kind: 'add-files' })}
            />
            {onEnableMission ? (
              <CodexCommandMenuItem
                icon={
                  <HugeiconsIcon
                    icon={SchoolTieIcon}
                    size={16}
                    strokeWidth={1.65}
                    className="shrink-0 text-zinc-900"
                    aria-hidden
                  />
                }
                title="Mission"
                description="Set a financial mission to keep pursuing"
                selected={activeIndex === 1}
                data-mention-row="add-mission"
                onMouseEnter={() => setActiveIndex(1)}
                onClick={() => insertCandidate({ kind: 'add-mission' })}
              />
            ) : null}
          </section>
        ) : null}
        {pluginCandidates.length > 0 ? (
          <section aria-label="Plugins">
            <div className="sticky top-0 z-10 bg-white px-2 pb-1 pt-2 text-[14px] leading-5 text-zinc-400">
              Plugins
            </div>
            {pluginCandidates.map((plugin, pluginIndex) => {
              const index = manualCandidateCount + pluginIndex
              return (
                <CodexCommandMenuItem
                  key={`plugin:${plugin.id}`}
                  icon={
                    <img
                      src={plugin.logo}
                      alt=""
                      aria-hidden="true"
                      className="size-4 rounded-[4px] object-contain"
                    />
                  }
                  title={plugin.name}
                  description={plugin.description}
                  descriptionClassName="tracking-normal"
                  selected={index === activeIndex}
                  data-mention-row={`plugin:${plugin.id}`}
                  onMouseEnter={() => setActiveIndex(index)}
                  onClick={() => insertPlugin(plugin)}
                />
              )
            })}
          </section>
        ) : null}
        {accountCandidates.length > 0 ? (
          <section aria-label="Accounts">
            <div className="sticky top-0 z-10 bg-white px-2 pb-1 pt-2 text-[14px] leading-5 text-zinc-400">
              Accounts
            </div>
            {accountCandidates.map((account, accountIndex) => {
              const index = manualCandidateCount + pluginCandidates.length + accountIndex
              return (
                <CodexCommandMenuItem
                  key={`account:${account.id}`}
                  icon={
                    <HugeiconsIcon
                      icon={CreditCardIcon}
                      size={15}
                      strokeWidth={1.7}
                      className="shrink-0 text-zinc-900"
                      aria-hidden
                    />
                  }
                  title={accountMenuIdentity(account)}
                  description={
                    <span className="flex w-full items-center justify-end gap-2">
                      {account.is_system && account.system_purpose === 'goal_funding' ? (
                        <span className="rounded-full bg-zinc-100 px-1.5 py-0.5 text-[10px] font-medium text-zinc-500">
                          Goal-owned
                        </span>
                      ) : null}
                      <MoneyParts
                        amount={account.current_balance}
                        currency={account.currency_code}
                        options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                        className="vestry-type-normal text-zinc-900"
                      />
                    </span>
                  }
                  descriptionPosition="trailing"
                  className="text-zinc-900"
                  descriptionClassName="text-[14px] tracking-normal text-zinc-900"
                  selected={index === activeIndex}
                  data-mention-row={`account:${account.id}`}
                  onMouseEnter={() => setActiveIndex(index)}
                  onClick={() => insertAccount(account)}
                />
              )
            })}
          </section>
        ) : null}
      </CodexCommandMenuList>
    </CodexCommandMenu>
  )
}
