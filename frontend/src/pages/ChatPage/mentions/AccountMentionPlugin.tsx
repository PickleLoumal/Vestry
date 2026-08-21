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
import { VestrySelectionMenuLabel } from '@/components/ui/vestry-selection-menu'
import { VESTRY_PLUGINS, type VestryPlugin } from '@/pages/PluginsPage/catalog'
import { type AccountResponse, useListAccountsAccountsGet } from '@/shared/api'
import { CreditCardIcon } from '@hugeicons/core-free-icons'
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
import { useCallback, useEffect, useLayoutEffect, useMemo, useState } from 'react'
import { $createAccountMentionNode } from './AccountMentionNode'
import { type ChatMention, mentionFromAccount, mentionFromPlugin } from './types'

type TriggerState = {
  nodeKey: NodeKey
  startOffset: number
  endOffset: number
  query: string
}

type MentionCandidate =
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
export function $insertChatMentionAtTrigger(trigger: TriggerState, mention: ChatMention): boolean {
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

export function ChatMentionPlugin({
  disabled,
  dropUp = false,
}: {
  disabled: boolean
  dropUp?: boolean
}) {
  const [editor] = useLexicalComposerContext()
  const queryClient = useQueryClient()
  const { data: accountsRes } = useListAccountsAccountsGet()
  const accounts = accountsRes?.data ?? []
  const [trigger, setTrigger] = useState<TriggerState | null>(null)
  const [activeIndex, setActiveIndex] = useState(-1)
  /** Menu bounds relative to the Lexical composer's `relative` wrapper. */
  const [menuPosition, setMenuPosition] = useState({ left: 0, top: 0, width: 0 })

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
      ...pluginCandidates.map((plugin) => ({ kind: 'plugin' as const, plugin })),
      ...accountCandidates.map((account) => ({ kind: 'account' as const, account })),
    ],
    [accountCandidates, pluginCandidates]
  )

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
        $insertChatMentionAtTrigger(trigger, mention)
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
        $insertChatMentionAtTrigger(trigger, mentionFromPlugin(plugin))
      })
      setTrigger(null)
    },
    [editor, trigger]
  )

  const insertCandidate = useCallback(
    (candidate: MentionCandidate) => {
      if (candidate.kind === 'plugin') insertPlugin(candidate.plugin)
      else insertAccount(candidate.account)
    },
    [insertAccount, insertPlugin]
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
        {pluginCandidates.length > 0 ? (
          <section aria-label="Plugins">
            <div className="px-2 pt-1 [&_p]:!text-[13px]">
              <VestrySelectionMenuLabel>Plugins</VestrySelectionMenuLabel>
            </div>
            {pluginCandidates.map((plugin, index) => (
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
                className="opacity-100"
                descriptionClassName="text-left tracking-normal"
                selected={index === activeIndex}
                data-mention-row={`plugin:${plugin.id}`}
                onMouseEnter={() => setActiveIndex(index)}
                onClick={() => insertPlugin(plugin)}
              />
            ))}
          </section>
        ) : null}
        {accountCandidates.length > 0 ? (
          <section aria-label="Accounts">
            <div className="px-2 pt-1 [&_p]:!text-[13px]">
              <VestrySelectionMenuLabel>Accounts</VestrySelectionMenuLabel>
            </div>
            {accountCandidates.map((account, accountIndex) => {
              const index = pluginCandidates.length + accountIndex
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
                  className="text-zinc-900 opacity-100"
                  descriptionClassName="tracking-normal text-zinc-900"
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
