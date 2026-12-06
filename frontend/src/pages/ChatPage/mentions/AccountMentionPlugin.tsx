import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { VestryAccountLast4 } from '@/components/accounts/VestryAccountPill'
import {
  accountPreviewQueryKey,
  fetchAccountPreview,
} from '@/components/accounts/accountPreviewApi'
import { CodexAttachmentIcon } from '@/components/codex/CodexAttachmentIcon'
import {
  CODEX_COMMAND_MENU_MAX_HEIGHT_PX,
  CodexCommandMenu,
  CodexCommandMenuItem,
  CodexCommandMenuList,
} from '@/components/codex/CodexCommandMenu'
import { MoneyParts } from '@/components/common/MoneyParts'
import { PluginLogo } from '@/components/plugins/PluginLogo'
import { VESTRY_PLUGINS, type VestryPlugin } from '@/pages/PluginsPage/catalog'
import { pluginView, usePluginCatalog } from '@/pages/PluginsPage/platformApi'
import { type AccountResponse, useListAccountsAccountsGet } from '@/shared/api'
import { SchoolTieIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { useQueryClient } from '@tanstack/react-query'
import { AnimatePresence } from 'motion/react'
import {
  $createTextNode,
  $getNodeByKey,
  $getSelection,
  $isRangeSelection,
  $isTextNode,
  COMMAND_PRIORITY_CRITICAL,
  type EditorState,
  KEY_DOWN_COMMAND,
  type NodeKey,
} from 'lexical'
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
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

const candidateKey = (candidate: MentionCandidate) =>
  candidate.kind === 'account'
    ? `account:${candidate.account.id}`
    : candidate.kind === 'plugin'
      ? `plugin:${candidate.plugin.id}`
      : candidate.kind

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
      <span>{name}</span>
      <VestryAccountLast4 cardLast4={last4} className="ml-1.5 whitespace-nowrap" />
    </>
  )
}

export function handleMentionMenuKeyDown({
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
  if (event.isComposing || event.keyCode === 229) return false
  if (event.key === 'Escape') {
    event.preventDefault()
    event.stopPropagation()
    dismiss()
    return true
  }
  if (candidates.length === 0) return false
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault()
    event.stopPropagation()
    const direction = event.key === 'ArrowDown' ? 1 : -1
    setActiveIndex((current) => {
      const start = current < 0 ? (direction > 0 ? -1 : 0) : current
      return (start + direction + candidates.length) % candidates.length
    })
    return true
  }
  if (
    !['Enter', 'Tab'].includes(event.key) ||
    event.altKey ||
    event.metaKey ||
    event.ctrlKey ||
    event.shiftKey
  )
    return false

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

// biome-ignore lint/style/useNamingConvention: Reads Lexical editor state.
function $readTypedMentionTrigger(): TypedTriggerState | null {
  const selection = $getSelection()
  if (!$isRangeSelection(selection) || !selection.isCollapsed()) return null
  const node = selection.anchor.getNode()
  if (!$isTextNode(node)) return null
  const endOffset = selection.anchor.offset
  const before = node.getTextContent().slice(0, endOffset)
  const match = findMentionTrigger(before)
  return match ? { kind: 'typed', nodeKey: node.getKey(), endOffset, ...match } : null
}

// Lexical helper naming convention uses a `$` prefix for editor-state mutations.
// biome-ignore lint/style/useNamingConvention: Match Lexical helper naming.
export function $insertChatMentionAtTrigger(
  trigger: TypedTriggerState,
  mention: ChatMention
): NodeKey | null {
  const node = $getNodeByKey(trigger.nodeKey)
  if (!$isTextNode(node)) return null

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
  return mentionNode.getKey()
}

// Lexical helper naming convention uses a `$` prefix for editor-state mutations.
// biome-ignore lint/style/useNamingConvention: Match Lexical helper naming.
function $insertChatMentionAtSelection(mention: ChatMention): NodeKey | null {
  const selection = $getSelection()
  if (!$isRangeSelection(selection) || !selection.isCollapsed()) return null

  const mentionNode = $createAccountMentionNode(mention)
  const trailingNode = $createTextNode(' ')
  selection.insertNodes([mentionNode, trailingNode])
  trailingNode.select(1, 1)
  return mentionNode.getKey()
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
  const {
    data: accountsRes,
    isLoading: accountsLoading,
    isError: accountsError,
  } = useListAccountsAccountsGet()
  const accounts = accountsRes?.data ?? []
  const [trigger, setTrigger] = useState<TriggerState | null>(null)
  const { page: installedPluginPage } = usePluginCatalog(
    trigger?.query || '',
    0,
    Boolean(trigger) && !disabled
  )
  const triggerRef = useRef(trigger)
  triggerRef.current = trigger
  const dismissedTrigger = useRef<string | null>(null)
  const dismissMenu = useCallback(() => {
    const current = triggerRef.current
    dismissedTrigger.current = current && current.kind !== 'manual' ? JSON.stringify(current) : null
    setTrigger(null)
  }, [])
  const handledRequest = useRef(0)
  const [activeIndex, setActiveIndex] = useState(-1)
  const [navigationOrigin, setNavigationOrigin] = useState<'keyboard' | 'pointer'>('keyboard')
  const menuId = useId()
  const menuRef = useRef<HTMLDivElement>(null)
  const previousCandidates = useRef<MentionCandidate[]>([])

  /** Menu bounds relative to the Lexical composer's `relative` wrapper. */
  const [menuPosition, setMenuPosition] = useState({
    left: 0,
    top: 0,
    width: 0,
    maxHeight: CODEX_COMMAND_MENU_MAX_HEIGHT_PX,
  })

  useEffect(() => {
    if (disabled || openRequestKey <= 0 || handledRequest.current === openRequestKey) return
    handledRequest.current = openRequestKey
    if (triggerRef.current) {
      setTrigger(null)
      return
    }
    dismissedTrigger.current = null
    editor.focus(() => {
      setNavigationOrigin('keyboard')
      setTrigger({ kind: 'manual', query: '' })
      setActiveIndex(0)
    })
  }, [disabled, editor, openRequestKey])

  const open = Boolean(trigger) && !disabled
  useLayoutEffect(() => {
    onOpenChange?.(open)
  }, [onOpenChange, open])

  const accountCandidates = useMemo(() => {
    const needle = trigger?.query.trim().toLowerCase() ?? ''
    return accounts
      .filter((account) =>
        `${account.name} ${account.card_last4 ?? ''} ${account.currency_code}`
          .toLowerCase()
          .includes(needle)
      )
      .sort((a, b) => {
        const byActivity = compareLastActivityDesc(a, b)
        if (byActivity !== 0) return byActivity
        const rank = (account: AccountResponse) =>
          account.type === 'asset' || account.type === 'liability' || account.type === 'credit_card'
            ? 0
            : 1
        return rank(a) - rank(b) || a.name.localeCompare(b.name)
      })
  }, [accounts, trigger?.kind, trigger?.query])

  const pluginCandidates = useMemo(() => {
    const needle = trigger?.query.trim().toLowerCase() ?? ''
    const plugins = [
      ...VESTRY_PLUGINS,
      ...(installedPluginPage?.items || [])
        .filter((item) => item.enabled && item.status !== 'quarantined')
        .map(pluginView),
    ]
    return plugins.filter((plugin) =>
      `${plugin.name} ${plugin.description}`.toLowerCase().includes(needle)
    )
  }, [trigger?.kind, trigger?.query, installedPluginPage])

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
    [accountCandidates, onEnableMission, pluginCandidates, trigger]
  )

  const manualCandidateCount = trigger?.kind === 'manual' ? 1 + Number(Boolean(onEnableMission)) : 0

  useLayoutEffect(() => {
    if (!trigger) {
      previousCandidates.current = []
      return
    }
    const previous = previousCandidates.current[activeIndex]
    previousCandidates.current = candidates
    if (previous) {
      const index = candidates.findIndex(
        (candidate) => candidateKey(candidate) === candidateKey(previous)
      )
      setActiveIndex(index >= 0 ? index : candidates.length ? 0 : -1)
    } else if (activeIndex >= candidates.length) setActiveIndex(candidates.length ? 0 : -1)
  }, [activeIndex, candidates, trigger])

  useEffect(() => {
    if (disabled) setTrigger(null)
  }, [disabled])

  useEffect(() => {
    const root = editor.getRootElement()
    if (!root || !trigger || disabled) return
    const attributes = [
      'aria-controls',
      'aria-expanded',
      'aria-activedescendant',
      'aria-autocomplete',
    ]
    const previous = attributes.map((name) => root.getAttribute(name))
    root.setAttribute('aria-controls', menuId)
    root.setAttribute('aria-expanded', 'true')
    root.setAttribute('aria-autocomplete', 'list')
    if (activeIndex >= 0 && activeIndex < candidates.length) {
      root.setAttribute('aria-activedescendant', `${menuId}-option-${activeIndex}`)
    } else root.removeAttribute('aria-activedescendant')
    return () =>
      attributes.forEach((name, index) => {
        const value = previous[index]
        if (value == null) root.removeAttribute(name)
        else root.setAttribute(name, value)
      })
  }, [activeIndex, candidates.length, disabled, editor, menuId, trigger])

  useEffect(() => {
    if (!trigger) return
    const dismissOutside = (event: Event) => {
      const target = event.target
      if (!(target instanceof Node)) return
      const root = editor.getRootElement()
      const shell = root?.closest('[data-chat-input-mode]')
      const toggle = shell?.querySelector('[data-mention-trigger]')
      if (menuRef.current?.contains(target) || root?.contains(target) || toggle?.contains(target))
        return
      dismissMenu()
    }
    document.addEventListener('pointerdown', dismissOutside, true)
    document.addEventListener('focusin', dismissOutside)
    return () => {
      document.removeEventListener('pointerdown', dismissOutside, true)
      document.removeEventListener('focusin', dismissOutside)
    }
  }, [dismissMenu, editor, trigger])

  useLayoutEffect(() => {
    if (!trigger || disabled) return

    const measureMenuPosition = () => {
      const root = editor.getRootElement()
      const container = root?.parentElement
      const composerShell = container?.closest<HTMLElement>('[data-chat-input-mode]')
      if (!container || !composerShell) return

      const containerRect = container.getBoundingClientRect()
      const shellRect = composerShell.getBoundingClientRect()
      const viewport = window.visualViewport
      const viewportTop = viewport?.offsetTop ?? 0
      const viewportBottom = viewportTop + (viewport?.height ?? window.innerHeight)
      const availableHeight = dropUp
        ? shellRect.top - viewportTop
        : viewportBottom - shellRect.bottom
      const next = {
        left: shellRect.left - containerRect.left,
        top:
          (dropUp ? shellRect.top : shellRect.bottom) -
          containerRect.top +
          (dropUp ? -MENTION_MENU_GAP_PX : MENTION_MENU_GAP_PX),
        width: shellRect.width,
        maxHeight: Math.max(
          0,
          Math.min(CODEX_COMMAND_MENU_MAX_HEIGHT_PX, availableHeight - MENTION_MENU_GAP_PX * 2)
        ),
      }
      setMenuPosition((current) =>
        current.left === next.left &&
        current.top === next.top &&
        current.width === next.width &&
        current.maxHeight === next.maxHeight
          ? current
          : next
      )
    }

    measureMenuPosition()
    const root = editor.getRootElement()
    const observer =
      typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measureMenuPosition)
    const shell = root?.closest('[data-chat-input-mode]')
    if (shell) observer?.observe(shell)
    window.addEventListener('scroll', measureMenuPosition, true)
    window.visualViewport?.addEventListener('resize', measureMenuPosition)
    window.visualViewport?.addEventListener('scroll', measureMenuPosition)
    window.addEventListener('resize', measureMenuPosition)
    return () => {
      observer?.disconnect()
      window.removeEventListener('scroll', measureMenuPosition, true)
      window.visualViewport?.removeEventListener('resize', measureMenuPosition)
      window.visualViewport?.removeEventListener('scroll', measureMenuPosition)
      window.removeEventListener('resize', measureMenuPosition)
    }
  }, [editor, disabled, dropUp, trigger])

  useEffect(() => {
    const readTrigger = (editorState: EditorState) => {
      if (disabled) {
        setTrigger(null)
        return
      }
      editorState.read(() => {
        const next = $readTypedMentionTrigger()
        if (!next) {
          setTrigger(null)
          return
        }
        const identity = JSON.stringify(next)
        const previous = triggerRef.current
        if (JSON.stringify(previous) === identity || dismissedTrigger.current === identity) return
        dismissedTrigger.current = null
        setTrigger(next)
        if (previous?.kind !== next.kind || previous.startOffset !== next.startOffset)
          setActiveIndex(0)
        setNavigationOrigin('keyboard')
      })
    }
    const unregister = editor.registerUpdateListener(({ editorState }) => readTrigger(editorState))
    readTrigger(editor.getEditorState())
    return unregister
  }, [disabled, editor])

  const insertMention = useCallback((mention: ChatMention) => {
    if (!trigger) return
    let insertedKey: NodeKey | null = null
    editor.update(() => {
      insertedKey = trigger.kind === 'typed'
        ? $insertChatMentionAtTrigger(trigger, mention)
        : $insertChatMentionAtSelection(mention)
    }, {
      onUpdate: () => {
        if (!insertedKey || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return
        // Keep inline text legible from its first frame. Animate only the node
        // inserted by this gesture, after Lexical has committed its final line box.
        editor.getElementByKey(insertedKey)?.animate?.(
          [
            { transform: 'scale(0.96)', transformOrigin: 'center' },
            { transform: 'scale(1)', transformOrigin: 'center' },
          ],
          { duration: 160, easing: 'cubic-bezier(0.2, 0.8, 0.2, 1)' }
        )
      },
    })
    setTrigger(null)
  }, [editor, trigger])

  const insertAccount = useCallback((account: AccountResponse) => {
    insertMention(mentionFromAccount(account))
    void queryClient.prefetchQuery({
      queryKey: accountPreviewQueryKey(account.id),
      queryFn: () => fetchAccountPreview(account.id),
    })
  }, [insertMention, queryClient])
  const insertPlugin = useCallback((plugin: VestryPlugin) => {
    insertMention(mentionFromPlugin(plugin))
  }, [insertMention])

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
        if (!trigger) return false
        if (event.isComposing || editor.isComposing() || event.keyCode === 229) return false
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') setNavigationOrigin('keyboard')
        return handleMentionMenuKeyDown({
          event,
          candidates,
          activeIndex,
          setActiveIndex,
          dismiss: dismissMenu,
          select: insertCandidate,
        })
      },
      CHAT_MENTION_KEY_COMMAND_PRIORITY
    )
  }, [activeIndex, candidates, dismissMenu, editor, insertCandidate, trigger])

  const menu = trigger && !disabled ? (
    <CodexCommandMenu
      placement={dropUp ? 'above' : 'below'}
      ref={menuRef}
      id={menuId}
      maxHeight={menuPosition.maxHeight}
      aria-label="Mention"
      className="absolute z-50"
      style={{
        left: menuPosition.left,
        top: menuPosition.top,
        width: menuPosition.width || undefined,
        translate: dropUp ? '0 -100%' : undefined,
      }}
    >
      <CodexCommandMenuList>
        {trigger.kind === 'manual' ? (
          <section aria-label="Add">
            <div className="codex-command-menu-heading">Add</div>
            <CodexCommandMenuItem
              icon={<CodexAttachmentIcon />}
              title="Files and folders"
              selected={activeIndex === 0}
              scrollSelectedIntoView={navigationOrigin === 'keyboard'}
              data-mention-row="add-files"
              id={`${menuId}-option-0`}
              onMouseMove={() => {
                setNavigationOrigin('pointer')
                setActiveIndex(0)
              }}
              onClick={() => insertCandidate({ kind: 'add-files' })}
            />
            {onEnableMission ? (
              <CodexCommandMenuItem
                icon={
                  <HugeiconsIcon
                    icon={SchoolTieIcon}
                    size={16}
                    strokeWidth={1.65}
                    className="shrink-0 text-foreground"
                    aria-hidden
                  />
                }
                title="Mission"
                description="Set a financial mission to keep pursuing"
                selected={activeIndex === 1}
                scrollSelectedIntoView={navigationOrigin === 'keyboard'}
                data-mention-row="add-mission"
                id={`${menuId}-option-1`}
                onMouseMove={() => {
                  setNavigationOrigin('pointer')
                  setActiveIndex(1)
                }}
                onClick={() => insertCandidate({ kind: 'add-mission' })}
              />
            ) : null}
          </section>
        ) : null}
        {pluginCandidates.length > 0 ? (
          <section aria-label="Plugins">
            <div className="codex-command-menu-heading">Plugins</div>
            {pluginCandidates.map((plugin, pluginIndex) => {
              const index = manualCandidateCount + pluginIndex
              return (
                <CodexCommandMenuItem
                  key={`plugin:${plugin.id}`}
                  icon={<PluginLogo plugin={plugin} size="mention" decorative />}
                  title={plugin.name}
                  description={plugin.description}
                  descriptionClassName="tracking-normal"
                  selected={index === activeIndex}
                  scrollSelectedIntoView={navigationOrigin === 'keyboard'}
                  data-mention-row={`plugin:${plugin.id}`}
                  id={`${menuId}-option-${index}`}
                  onMouseMove={() => {
                    setNavigationOrigin('pointer')
                    setActiveIndex(index)
                  }}
                  onClick={() => insertPlugin(plugin)}
                />
              )
            })}
          </section>
        ) : null}
        {accountCandidates.length > 0 ? (
          <section aria-label="Accounts">
            <div className="codex-command-menu-heading">Accounts</div>
            {accountCandidates.map((account, accountIndex) => {
              const index = manualCandidateCount + pluginCandidates.length + accountIndex
              return (
                <CodexCommandMenuItem
                  key={`account:${account.id}`}
                  icon={<AccountCardThumbnail account={account} width={24} />}
                  iconClassName="mr-1 h-auto w-6"
                  title={accountMenuIdentity(account)}
                  description={
                    <span className="flex w-full items-center justify-end gap-2">
                      {account.is_system && account.system_purpose === 'goal_funding' ? (
                        <span className="rounded-full bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                          Goal-owned
                        </span>
                      ) : null}
                      <MoneyParts
                        amount={account.current_balance}
                        currency={account.currency_code}
                        options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                        className="text-inherit"
                      />
                    </span>
                  }
                  descriptionPosition="trailing"
                  descriptionClassName="text-inherit"
                  selected={index === activeIndex}
                  scrollSelectedIntoView={navigationOrigin === 'keyboard'}
                  data-mention-row={`account:${account.id}`}
                  id={`${menuId}-option-${index}`}
                  onMouseMove={() => {
                    setNavigationOrigin('pointer')
                    setActiveIndex(index)
                  }}
                  onClick={() => insertAccount(account)}
                />
              )
            })}
          </section>
        ) : null}
        {accountsLoading || accountsError || candidates.length === 0 ? (
          <output className="codex-command-menu-empty">
            {accountsLoading
              ? 'Loading accounts…'
              : accountsError
                ? 'Could not load accounts'
                : 'No results'}
          </output>
        ) : null}
      </CodexCommandMenuList>
    </CodexCommandMenu>
  ) : null

  return <AnimatePresence>{menu}</AnimatePresence>
}
