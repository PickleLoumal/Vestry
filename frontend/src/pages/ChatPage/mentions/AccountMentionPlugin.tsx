import { formatMaskedCardLast4 } from '@/components/accounts/AccountCardPill'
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
import { createPortal } from 'react-dom'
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

const MENTION_MENU_WIDTH_PX = 320
const MENTION_LIST_LIMIT = 5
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
const PREVIEW_PANEL_WIDTH_PX = 336 /** w-[21rem] */
const PREVIEW_PANEL_GAP_PX = 8
const PREVIEW_PANEL_HEIGHT_EST_PX = 260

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
  /** px; relative to Composer `relative` wrapper (caret @ position horizontally) */
  const [menuLeft, setMenuLeft] = useState(0)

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
  /** Mouse left the list shell → no mouse-row chrome until re-enter */
  const [pointerInsideList, setPointerInsideList] = useState(false)
  /** Viewport-fixed; right of list, aligned to row (Linear-style side panel) */
  const [previewPos, setPreviewPos] = useState<{ left: number; top: number } | null>(null)
  const menuListRef = useRef<HTMLDivElement | null>(null)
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
      setPointerInsideList(false)
      setActiveIndex(-1)
      setPreviewPos(null)
      cancelHoverLeaveTimer()
    }
  }, [trigger, cancelHoverLeaveTimer])

  useLayoutEffect(() => {
    if (!trigger || disabled) {
      setMenuLeft(0)
      return
    }
    editor.getEditorState().read(() => {
      const node = $getNodeByKey(trigger.nodeKey)
      if (!$isTextNode(node)) return
      const range = createDOMRange(editor, node, trigger.startOffset, node, trigger.startOffset)
      if (!range) return
      const rects = range.getClientRects()
      const rect =
        rects.length > 0
          ? rects[0]
          : (() => {
              const collapsed = range.getBoundingClientRect()
              return collapsed
            })()
      const root = editor.getRootElement()
      const container = root?.parentElement
      if (!container) return
      const cs = container.getBoundingClientRect()
      const caretLeftViewport = rect.left
      let nextLeft = caretLeftViewport - cs.left
      const maxLeft = Math.max(0, cs.width - MENTION_MENU_WIDTH_PX)
      nextLeft = Math.min(Math.max(0, nextLeft), maxLeft)
      setMenuLeft(nextLeft)
    })
  }, [editor, disabled, trigger])

  // biome-ignore lint/correctness/useExhaustiveDependencies: `menuLeft` moves the menu in the composer; rects must flip even when the preview row id unchanged
  useLayoutEffect(() => {
    if (previewTargetId == null || !menuListRef.current || !trigger || candidates.length === 0) {
      setPreviewPos(null)
      return
    }
    const menu = menuListRef.current
    const row = menu.querySelector<HTMLElement>(`[data-mention-preview-row="${previewTargetId}"]`)
    if (!row) {
      setPreviewPos(null)
      return
    }
    const menuRect = menu.getBoundingClientRect()
    const rowRect = row.getBoundingClientRect()
    let left = menuRect.right + PREVIEW_PANEL_GAP_PX
    const margin = 8
    if (left + PREVIEW_PANEL_WIDTH_PX > window.innerWidth - margin) {
      left = menuRect.left - PREVIEW_PANEL_GAP_PX - PREVIEW_PANEL_WIDTH_PX
    }
    left = Math.max(margin, left)
    let top = rowRect.top
    top = Math.max(margin, Math.min(top, window.innerHeight - PREVIEW_PANEL_HEIGHT_EST_PX - margin))
    setPreviewPos({ left, top })
  }, [previewTargetId, menuLeft, trigger, candidates])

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

  const previewPanel =
    previewTargetId != null && previewPos != null
      ? createPortal(
          <span
            className="pointer-events-auto fixed z-[60]"
            style={{ left: previewPos.left, top: previewPos.top }}
            role="presentation"
            onMouseEnter={cancelHoverLeaveTimer}
            onMouseLeave={scheduleHoverLeave}
          >
            <AccountPreviewCard
              preview={previewQuery.data ?? undefined}
              labelSnapshot={previewTargetLabel}
              unavailable={previewQuery.isError && !previewQuery.data}
              pending={previewFetching}
            />
          </span>,
          document.body
        )
      : null

  return (
    <>
      <div
        ref={menuListRef}
        onMouseEnter={() => {
          setPointerInsideList(true)
          cancelHoverLeaveTimer()
        }}
        onMouseLeave={() => {
          setPointerInsideList(false)
          scheduleHoverLeave()
        }}
        className={[
          'absolute z-50 overflow-hidden rounded-xl border border-zinc-200/75 bg-white p-1.5 shadow-lg shadow-black/5',
          dropUp ? 'bottom-full mb-2' : 'top-full mt-2',
        ].join(' ')}
        style={{ left: menuLeft, width: MENTION_MENU_WIDTH_PX }}
      >
        {candidates.map((account, index) => {
          const maskedLast4 = formatMaskedCardLast4(account.card_last4)

          return (
            <button
              key={account.id}
              type="button"
              data-mention-preview-row={account.id}
              onMouseEnter={() => {
                cancelHoverLeaveTimer()
                setHoverAccountId(account.id)
              }}
              onMouseDown={(event) => {
                event.preventDefault()
                insertAccount(account)
              }}
              className={[
                'flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left text-[13px]',
                pointerInsideList && hoverAccountId != null
                  ? account.id === hoverAccountId
                    ? 'bg-zinc-100 text-zinc-900'
                    : 'text-zinc-600 hover:bg-zinc-50'
                  : activeIndex >= 0 && index === activeIndex
                    ? 'bg-zinc-100 text-zinc-900'
                    : 'text-zinc-600 hover:bg-zinc-50',
              ].join(' ')}
            >
              <span className="min-w-0 truncate">{account.name}</span>
              {maskedLast4 ? (
                <span className="ml-3 shrink-0 text-[11px] text-zinc-400">{maskedLast4}</span>
              ) : null}
            </button>
          )
        })}
      </div>
      {previewPanel}
    </>
  )
}
