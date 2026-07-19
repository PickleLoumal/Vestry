import { formatMaskedCardLast4 } from '@/components/accounts/AccountCardPill'
import { AccountNetworkMark } from '@/components/accounts/AccountNetworkMark'
import {
  VestrySelectionMenuCascade,
  VestrySelectionMenuLabel,
  VestrySelectionMenuOption,
  VestrySelectionMenuShell,
} from '@/components/ui/vestry-selection-menu'
import { type AccountResponse, useListAccountsAccountsGet } from '@/shared/api'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { createDOMRange } from '@lexical/selection'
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
import { AccountPreviewCard } from './AccountPreviewCard'
import { accountPreviewQueryKey, fetchAccountPreview, useAccountPreview } from './accountPreviewApi'
import { type ChatMention, mentionFromAccount } from './types'

type TriggerState = {
  nodeKey: NodeKey
  startOffset: number
  endOffset: number
  query: string
}

const MENTION_MENU_WIDTH_PX = 210
const MENTION_LIST_LIMIT = 5
/** Gap between caret line and the mention menu (matches former mt-2 / mb-2). */
const MENTION_MENU_GAP_PX = 8
/** Must match VestrySelectionMenuLabel block + Option row height. */
const CASCADE_LABEL_BLOCK_PX = 28
/** Icon option rows use `h-8` (see VestrySelectionMenuOption). */
const CASCADE_OPTION_ROW_PX = 32
export const ACCOUNT_MENTION_KEY_COMMAND_PRIORITY = COMMAND_PRIORITY_CRITICAL

/** ISO date `YYYY-MM-DD`; missing activity sorts last. */
function compareLastActivityDesc(a: AccountResponse, b: AccountResponse): number {
  const da = a.last_activity_date
  const db = b.last_activity_date
  if (da && db) return db.localeCompare(da)
  if (da && !db) return -1
  if (!da && db) return 1
  return 0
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
export function $insertAccountMentionAtTrigger(
  trigger: TriggerState,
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

export function AccountMentionPlugin({
  disabled,
  dropUp = false,
}: {
  disabled: boolean
  dropUp?: boolean
}) {
  const [editor] = useLexicalComposerContext()
  const queryClient = useQueryClient()
  const { data: accountsRes } = useListAccountsAccountsGet()
  const accounts: AccountResponse[] =
    accountsRes && 'data' in accountsRes && Array.isArray(accountsRes.data) ? accountsRes.data : []
  const [trigger, setTrigger] = useState<TriggerState | null>(null)
  const [activeIndex, setActiveIndex] = useState(-1)
  /**
   * Menu origin relative to Composer `relative` wrapper.
   * `top` is the caret edge (above for dropUp via translateY(-100%), below otherwise).
   */
  const [menuPosition, setMenuPosition] = useState({ left: 0, top: 0 })

  const candidates = useMemo(() => {
    const needle = trigger?.query.trim().toLowerCase() ?? ''
    return accounts
      .filter((account) => account.name.toLowerCase().includes(needle))
      .sort((a, b) => {
        const byActivity = compareLastActivityDesc(a, b)
        if (byActivity !== 0) return byActivity
        const rank = (account: AccountResponse) =>
          account.type === 'asset' || account.type === 'liability' ? 0 : 1
        return rank(a) - rank(b) || a.name.localeCompare(b.name)
      })
      .slice(0, MENTION_LIST_LIMIT)
  }, [accounts, trigger?.query])

  const [hoverAccountId, setHoverAccountId] = useState<string | null>(null)
  const hoverLeaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const previewTargetId = useMemo(() => {
    if (candidates.length === 0) return null
    if (hoverAccountId != null) return hoverAccountId
    if (activeIndex >= 0 && activeIndex < candidates.length) {
      return candidates[activeIndex]?.id ?? null
    }
    return null
  }, [candidates, activeIndex, hoverAccountId])

  const previewTargetLabel = useMemo(() => {
    if (previewTargetId == null) return ''
    return candidates.find((a) => a.id === previewTargetId)?.name ?? ''
  }, [candidates, previewTargetId])

  const previewRowIndex = useMemo(() => {
    if (previewTargetId == null) return -1
    return candidates.findIndex((account) => account.id === previewTargetId)
  }, [candidates, previewTargetId])

  const previewQuery = useAccountPreview(previewTargetId ?? '', Boolean(previewTargetId))

  const cancelHoverLeaveTimer = useCallback(() => {
    if (hoverLeaveTimerRef.current != null) {
      clearTimeout(hoverLeaveTimerRef.current)
      hoverLeaveTimerRef.current = null
    }
  }, [])

  const scheduleHoverLeave = useCallback(() => {
    cancelHoverLeaveTimer()
    hoverLeaveTimerRef.current = setTimeout(() => {
      hoverLeaveTimerRef.current = null
      setHoverAccountId(null)
    }, 140)
  }, [cancelHoverLeaveTimer])

  useEffect(() => {
    return () => {
      cancelHoverLeaveTimer()
    }
  }, [cancelHoverLeaveTimer])

  useEffect(() => {
    if (!trigger) {
      setHoverAccountId(null)
      setActiveIndex(-1)
      cancelHoverLeaveTimer()
    }
  }, [trigger, cancelHoverLeaveTimer])

  useLayoutEffect(() => {
    if (!trigger || disabled) {
      setMenuPosition({ left: 0, top: 0 })
      return
    }

    const measureMenuPosition = () => {
      editor.getEditorState().read(() => {
        const node = $getNodeByKey(trigger.nodeKey)
        if (!$isTextNode(node)) return
        const range = createDOMRange(editor, node, trigger.startOffset, node, trigger.startOffset)
        if (!range) return
        const rects = range.getClientRects()
        const rect = rects.length > 0 ? rects[0] : range.getBoundingClientRect()
        const root = editor.getRootElement()
        const container = root?.parentElement
        if (!container) return
        const cs = container.getBoundingClientRect()
        const maxLeft = Math.max(0, cs.width - MENTION_MENU_WIDTH_PX)
        const nextLeft = Math.min(Math.max(0, rect.left - cs.left), maxLeft)
        // dropUp: menu hangs above the caret line; else opens just below it.
        const nextTop = dropUp
          ? rect.top - cs.top - MENTION_MENU_GAP_PX
          : rect.bottom - cs.top + MENTION_MENU_GAP_PX
        setMenuPosition((current) =>
          current.left === nextLeft && current.top === nextTop
            ? current
            : { left: nextLeft, top: nextTop }
        )
      })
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
        setActiveIndex(-1)
      })
    })
  }, [disabled, editor])

  const insertAccount = useCallback(
    (account: AccountResponse) => {
      if (!trigger) return
      const mention = mentionFromAccount(account)
      editor.update(() => {
        $insertAccountMentionAtTrigger(trigger, mention)
      })
      void queryClient.prefetchQuery({
        queryKey: accountPreviewQueryKey(account.id),
        queryFn: () => fetchAccountPreview(account.id),
      })
      setTrigger(null)
    },
    [editor, queryClient, trigger]
  )

  useEffect(() => {
    return editor.registerCommand<KeyboardEvent>(
      KEY_DOWN_COMMAND,
      (event) => {
        if (!trigger || candidates.length === 0) return false
        if (event.key === 'Escape') {
          event.preventDefault()
          setTrigger(null)
          return true
        }
        if (event.key === 'ArrowDown') {
          event.preventDefault()
          setHoverAccountId(null)
          setActiveIndex((current) =>
            candidates.length === 0 ? -1 : current < 0 ? 0 : (current + 1) % candidates.length
          )
          return true
        }
        if (event.key === 'ArrowUp') {
          event.preventDefault()
          setHoverAccountId(null)
          setActiveIndex((current) =>
            candidates.length === 0
              ? -1
              : current < 0
                ? candidates.length - 1
                : (current - 1 + candidates.length) % candidates.length
          )
          return true
        }
        if (event.key === 'Enter' && !event.metaKey && !event.ctrlKey && !event.shiftKey) {
          event.preventDefault()
          event.stopPropagation()
          const id = hoverAccountId ?? (activeIndex >= 0 ? candidates[activeIndex]?.id : undefined)
          const chosen = id ? candidates.find((a) => a.id === id) : undefined
          insertAccount(chosen ?? candidates[0])
          return true
        }
        return false
      },
      ACCOUNT_MENTION_KEY_COMMAND_PRIORITY
    )
  }, [activeIndex, candidates, editor, hoverAccountId, insertAccount, trigger])

  if (!trigger || candidates.length === 0) return null

  const previewFetching =
    Boolean(previewTargetId) && previewQuery.isFetching && previewQuery.data == null

  const cascadeTopPx =
    CASCADE_LABEL_BLOCK_PX + Math.max(0, previewRowIndex) * CASCADE_OPTION_ROW_PX

  return (
    <VestrySelectionMenuShell
      role="listbox"
      aria-label="Mention account"
      onMouseEnter={cancelHoverLeaveTimer}
      onMouseLeave={scheduleHoverLeave}
      className="absolute z-50 w-[210px] overflow-visible"
      style={{
        left: menuPosition.left,
        top: menuPosition.top,
        width: MENTION_MENU_WIDTH_PX,
        transform: dropUp ? 'translateY(-100%)' : undefined,
      }}
    >
      <div className="relative flex flex-col">
        <VestrySelectionMenuLabel>Account</VestrySelectionMenuLabel>
        {candidates.map((account, index) => {
          const maskedLast4 = formatMaskedCardLast4(account.card_last4)
          const isActive =
            hoverAccountId != null
              ? account.id === hoverAccountId
              : activeIndex >= 0 && index === activeIndex

          return (
            <VestrySelectionMenuOption
              key={account.id}
              icon={<AccountNetworkMark account={account} muted />}
              label={account.name}
              value={maskedLast4 || undefined}
              selected={false}
              active={isActive}
              showCheck={false}
              data-mention-preview-row={account.id}
              onMouseEnter={() => {
                cancelHoverLeaveTimer()
                setHoverAccountId(account.id)
              }}
              onMouseDown={(event) => {
                event.preventDefault()
                insertAccount(account)
              }}
              onSelect={() => insertAccount(account)}
            />
          )
        })}

        {previewTargetId != null && previewRowIndex >= 0 ? (
          <VestrySelectionMenuCascade
            side="right"
            style={{ top: cascadeTopPx }}
            className="w-[280px]"
            aria-label={`${previewTargetLabel || 'Account'} preview`}
            onMouseEnter={cancelHoverLeaveTimer}
            onMouseLeave={scheduleHoverLeave}
          >
            <AccountPreviewCard
              surface="menu"
              preview={previewQuery.data ?? undefined}
              labelSnapshot={previewTargetLabel}
              unavailable={previewQuery.isError && !previewQuery.data}
              pending={previewFetching}
            />
          </VestrySelectionMenuCascade>
        ) : null}
      </div>
    </VestrySelectionMenuShell>
  )
}
