import { Button } from '@/components/ui/Button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { useAdminAuth } from '@/contexts/AdminAuthContext'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useUnreadAutomationRuns } from '@/features/automations/hooks'
import { formatLongLocalDateKey, useLocalDateKey } from '@/hooks/useLocalDateKey'
import { cn } from '@/lib/utils'
import {
  CHAT_SESSION_TAG_FILTERS,
  type ChatSessionDateFilter,
  ChatSessionSidebar,
} from '@/pages/ChatPage/ChatSessionSidebar'
import { WeatherIcon } from '@/pages/ChatPage/ContextBar'
import { SESSION_STORAGE_KEY, setStorageItem } from '@/pages/ChatPage/chatStreamUtils'
import { useEnvironmentContext } from '@/pages/ChatPage/useEnvironmentContext'
import type { MarketDataResponse } from '@/shared/api/generated/model'
import { isLocalAppMode } from '@/shared/api/runtime'
import {
  Bookmark02Icon,
  Calendar03Icon,
  ChartHistogramIcon,
  CreditCardChangeIcon,
  File02Icon,
  FilterIcon,
  Home03Icon,
  Layers02Icon,
  LayoutAlignLeftIcon,
  LayoutAlignRightIcon,
  LeftToRightListBulletIcon,
  Menu01Icon,
  MoreHorizontalIcon,
  PlusSignIcon,
  Task01Icon,
  TransactionHistoryIcon,
  WalletCardsIcon,
  WalletDone02Icon,
  WorkflowCircle06Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import NumberFlow from '@number-flow/react'
import { AnimatePresence, motion } from 'framer-motion'
import type {
  CSSProperties,
  KeyboardEvent,
  MouseEvent,
  MutableRefObject,
  PointerEvent,
} from 'react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom'
import '@/components/ui/GlobalNav.css'
import { AppLayoutSpendToolbar } from '@/components/layout/AppLayoutSpendToolbar'
import type {
  AppLayoutChatOutletContext,
  ChatSessionPanelApi,
} from '@/components/layout/appLayoutChatOutletContext'
import {
  type ElectronTitlebarGeometry,
  type ElectronTitlebarRect,
  resolveElectronTitlebarGeometry,
} from '@/components/layout/electronTitlebarGeometry'

type SidebarIcon = any

type MenuItem = {
  text: string
  href: string
  comingSoon?: boolean
  /** Active only for exact `/chat` (not `/chat/reports`, etc.) */
  activeChatRoot?: boolean
  iconBadge?: boolean
  badgeCount?: number
  /** Semantic pick for finance / quant workflows (Hugeicons icon object). */
  icon: SidebarIcon
}

type SidebarSection = {
  /** Omit for a label-free block (e.g. Ask Vestry links before Core Ledger) */
  title?: string
  items: MenuItem[]
}

const CHAT_HISTORY_DATE_FILTERS: Array<{ value: ChatSessionDateFilter; label: string }> = [
  { value: 'all', label: 'All' },
  { value: 'today', label: 'Today' },
  { value: '7d', label: '7 days' },
  { value: '30d', label: '30 days' },
]

const SIDEBAR_WIDTH_STORAGE_KEY = 'vestry:app-sidebar-width'
const SIDEBAR_DEFAULT_WIDTH = 248
const SIDEBAR_MIN_WIDTH = 220
const SIDEBAR_MAX_WIDTH = 360
const SIDEBAR_TOGGLE_MS = 300
const CHAT_HISTORY_WIDTH_STORAGE_KEY = 'vestry:chat-history-width'
const CHAT_HISTORY_DEFAULT_WIDTH = 304
const CHAT_HISTORY_MIN_WIDTH = 240
const CHAT_HISTORY_MAX_WIDTH = 480
const CHAT_HISTORY_TOGGLE_MS = 220
/** Delay before dismissing the collapsed-desktop peek so the cursor can reach the panel. */
const SIDEBAR_PEEK_CLOSE_MS = 160
/** Left-edge hit target width while the desktop sidebar is collapsed. */
const SIDEBAR_PEEK_EDGE_PX = 12
/** Matches Tailwind `pl-2` — desktop shell gutter when the sidebar is fully hidden. */
const DESKTOP_SHELL_GUTTER_PX = 8
type WindowControlsOverlayLike = {
  readonly visible?: boolean
  getTitlebarAreaRect: () => ElectronTitlebarRect
  addEventListener: (type: 'geometrychange', listener: () => void) => void
  removeEventListener: (type: 'geometrychange', listener: () => void) => void
}

function getWindowControlsOverlay(): WindowControlsOverlayLike | null {
  if (typeof window === 'undefined') return null
  const overlay = (
    window.navigator as Navigator & {
      windowControlsOverlay?: WindowControlsOverlayLike
    }
  ).windowControlsOverlay
  return overlay && typeof overlay.getTitlebarAreaRect === 'function' ? overlay : null
}

function clampSidebarWidth(width: number) {
  return Math.min(SIDEBAR_MAX_WIDTH, Math.max(SIDEBAR_MIN_WIDTH, Math.round(width)))
}

function clampChatHistoryWidth(width: number) {
  return Math.min(CHAT_HISTORY_MAX_WIDTH, Math.max(CHAT_HISTORY_MIN_WIDTH, Math.round(width)))
}

function readStoredChatHistoryWidth() {
  try {
    if (typeof window === 'undefined') return CHAT_HISTORY_DEFAULT_WIDTH
    const raw = window.localStorage.getItem(CHAT_HISTORY_WIDTH_STORAGE_KEY)
    const parsed = raw ? Number.parseFloat(raw) : Number.NaN
    return Number.isFinite(parsed) ? clampChatHistoryWidth(parsed) : CHAT_HISTORY_DEFAULT_WIDTH
  } catch {
    return CHAT_HISTORY_DEFAULT_WIDTH
  }
}

function readElectronTitlebarGeometry(): ElectronTitlebarGeometry {
  if (typeof window === 'undefined') {
    return resolveElectronTitlebarGeometry({ rect: null })
  }
  const overlay = getWindowControlsOverlay()
  return resolveElectronTitlebarGeometry({
    rect: overlay?.getTitlebarAreaRect() ?? null,
    overlayVisible: overlay?.visible,
  })
}

function useElectronTitlebarGeometry(enabled: boolean): ElectronTitlebarGeometry {
  const [geometry, setGeometry] = useState(() => readElectronTitlebarGeometry())

  useEffect(() => {
    if (!enabled) return
    const update = () => setGeometry(readElectronTitlebarGeometry())
    update()
    const overlay = getWindowControlsOverlay()
    overlay?.addEventListener('geometrychange', update)
    window.addEventListener('resize', update)
    return () => {
      overlay?.removeEventListener('geometrychange', update)
      window.removeEventListener('resize', update)
    }
  }, [enabled])

  return geometry
}

function readStoredSidebarWidth() {
  try {
    if (typeof window === 'undefined') return SIDEBAR_DEFAULT_WIDTH
    const raw = window.localStorage.getItem(SIDEBAR_WIDTH_STORAGE_KEY)
    const parsed = raw ? Number.parseFloat(raw) : Number.NaN
    return Number.isFinite(parsed) ? clampSidebarWidth(parsed) : SIDEBAR_DEFAULT_WIDTH
  } catch {
    return SIDEBAR_DEFAULT_WIDTH
  }
}

function ChatHistoryFilterPopover({
  dateFilter,
  tagFilter,
  onDateFilterChange,
  onTagFilterChange,
}: {
  dateFilter: ChatSessionDateFilter
  tagFilter: string
  onDateFilterChange: (value: ChatSessionDateFilter) => void
  onTagFilterChange: (value: string) => void
}) {
  const hasActiveFilter = dateFilter !== 'all' || tagFilter !== 'all'

  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          aria-label="Filter chat history by date or tag"
          className={cn(
            'size-7 rounded-[9px] text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900',
            hasActiveFilter && 'bg-zinc-100 text-zinc-900'
          )}
        >
          <HugeiconsIcon icon={FilterIcon} size={15} strokeWidth={1.6} />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-44 p-1.5" align="end" sideOffset={8}>
        <div className="flex flex-col gap-2">
          <div className="flex flex-col gap-0.5">
            <p className="px-1.5 py-1 text-[10px] font-medium text-zinc-400">Date</p>
            {CHAT_HISTORY_DATE_FILTERS.map((option) => (
              <button
                key={option.value}
                type="button"
                className={cn(
                  'rounded-md px-2 py-1.5 text-left text-[12px] transition-colors hover:bg-zinc-100',
                  dateFilter === option.value ? 'text-zinc-900' : 'text-zinc-500'
                )}
                onClick={() => onDateFilterChange(option.value)}
              >
                {option.label}
              </button>
            ))}
          </div>

          <div className="h-px bg-zinc-100" />

          <div className="flex flex-col gap-0.5">
            <p className="px-1.5 py-1 text-[10px] font-medium text-zinc-400">Tag</p>
            <button
              type="button"
              className={cn(
                'rounded-md px-2 py-1.5 text-left text-[12px] transition-colors hover:bg-zinc-100',
                tagFilter === 'all' ? 'text-zinc-900' : 'text-zinc-500'
              )}
              onClick={() => onTagFilterChange('all')}
            >
              All
            </button>
            {CHAT_SESSION_TAG_FILTERS.map((option) => (
              <button
                key={option.value}
                type="button"
                className={cn(
                  'rounded-md px-2 py-1.5 text-left text-[12px] transition-colors hover:bg-zinc-100',
                  tagFilter === option.value ? 'text-zinc-900' : 'text-zinc-500'
                )}
                onClick={() => onTagFilterChange(option.value)}
              >
                {option.label}
              </button>
            ))}
          </div>
        </div>
      </PopoverContent>
    </Popover>
  )
}

interface AppLayoutProps {
  marketData?: MarketDataResponse | null
  marketLoading?: boolean
}

/** Ask Vestry (no section label); Core Ledger (Overview + ledger surfaces); config */
function buildSidebarSections({
  showMemory,
  showTools,
  unreadAutomationRuns,
}: {
  showMemory: boolean
  showTools: boolean
  unreadAutomationRuns: number
}): SidebarSection[] {
  const configurationItems: MenuItem[] = [
    { text: 'Categories', href: '/categories', icon: Layers02Icon },
    { text: 'Budgeting', href: '/budgeting', icon: ChartHistogramIcon },
    { text: 'Savings', href: '/savings', icon: WalletDone02Icon },
    { text: 'Skills', href: '/skills', icon: File02Icon },
  ]
  if (showTools) {
    configurationItems.push({ text: 'Tools', href: '/tools', icon: LayoutAlignLeftIcon })
  }
  if (showMemory) {
    // Current-user memory entry; backend scopes records through the signed user session.
    configurationItems.push({ text: 'Memory', href: '/memory', icon: Bookmark02Icon })
  }
  return [
    {
      items: [
        {
          text: 'New',
          href: '/chat?new=1',
          icon: PlusSignIcon,
          iconBadge: true,
          activeChatRoot: true,
        },
        { text: 'Chat History', href: '/chat/history', icon: TransactionHistoryIcon },
        {
          text: 'Automations',
          href: '/automations',
          icon: WorkflowCircle06Icon,
          badgeCount: unreadAutomationRuns,
        },
      ],
    },
    {
      title: 'Core Ledger',
      items: [
        { text: 'Overview', href: '/quant', icon: Home03Icon },
        { text: 'Transactions', href: '/transactions', icon: LeftToRightListBulletIcon },
        { text: 'CSV imports', href: '/imports/csv', icon: File02Icon },
        { text: 'Accounts', href: '/accounts', icon: WalletCardsIcon },
        { text: 'Goals', href: '/goals', icon: Task01Icon },
        { text: 'Subscriptions', href: '/subscriptions', icon: Calendar03Icon },
        { text: 'Installments', href: '/installments', icon: CreditCardChangeIcon },
      ],
    },
    {
      title: 'Configuration',
      items: configurationItems,
    },
  ]
}

function SidebarProfileFooter({
  collapsed,
  onNavigate,
  onOpenChatHistory,
}: {
  collapsed: boolean
  onNavigate: () => void
  onOpenChatHistory: () => void
}) {
  const { me, logout, status } = useUserAuth()
  const navigate = useNavigate()
  const [avatarFailed, setAvatarFailed] = useState(false)
  const [accountMenuOpen, setAccountMenuOpen] = useState(false)

  const avatarUrl = me?.avatarUrl?.trim() ?? ''

  useEffect(() => {
    setAvatarFailed(false)
  }, [avatarUrl])

  if (status === 'loading' || !me?.authenticated) return null

  const primary = (me.displayName?.trim() || me.username || 'Account').slice(0, 120)
  const subtitle = me.username ? `@${me.username}` : ''
  const initial = (me.displayName?.trim() || me.username || '?').slice(0, 1).toUpperCase()

  async function handleLogout() {
    setAccountMenuOpen(false)
    await logout()
    onNavigate()
    navigate('/login')
  }

  const accountMenuBody = (
    <div className="flex flex-col gap-0.5 p-1">
      <Link
        to="/profile"
        className="rounded-md px-2 py-1.5 text-[13px] text-zinc-800 hover:bg-zinc-100"
        onClick={() => {
          setAccountMenuOpen(false)
          onNavigate()
        }}
      >
        Profile
      </Link>
      <button
        type="button"
        className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px] text-zinc-800 hover:bg-zinc-100"
        onClick={() => {
          setAccountMenuOpen(false)
          onOpenChatHistory()
        }}
      >
        <HugeiconsIcon
          icon={TransactionHistoryIcon}
          size={15}
          strokeWidth={1.6}
          className="shrink-0 text-zinc-600"
          aria-hidden
        />
        Chat history
      </button>
      <button
        type="button"
        className="rounded-md px-2 py-1.5 text-left text-[13px] text-zinc-800 hover:bg-zinc-100"
        onClick={() => {
          void handleLogout()
        }}
      >
        Log out
      </button>
    </div>
  )

  const avatarFrameClass =
    'relative flex size-9 shrink-0 items-center justify-center overflow-hidden rounded-full'

  const avatarBody =
    avatarUrl && !avatarFailed ? (
      <img
        src={avatarUrl}
        alt=""
        className="size-full object-cover"
        onError={() => setAvatarFailed(true)}
      />
    ) : (
      <span className="text-[12px] font-semibold text-zinc-600" aria-hidden>
        {initial}
      </span>
    )

  if (collapsed) {
    return (
      <div className="flex w-full shrink-0 flex-col px-4 pt-3 pb-1">
        <div className="relative h-9">
          <Popover open={accountMenuOpen} onOpenChange={setAccountMenuOpen}>
            <PopoverTrigger asChild>
              <button
                type="button"
                className={cn(
                  avatarFrameClass,
                  'absolute -top-[0.5px] -left-0.5 size-9 outline-none focus-visible:ring-2 focus-visible:ring-zinc-400'
                )}
                aria-label="Account menu"
              >
                {avatarBody}
              </button>
            </PopoverTrigger>
            <PopoverContent className="w-44 p-0" align="center" side="top" sideOffset={10}>
              {accountMenuBody}
            </PopoverContent>
          </Popover>
        </div>
      </div>
    )
  }

  return (
    <div className="flex shrink-0 items-center gap-2 px-4 pt-3 pb-1 -ml-0.5">
      <Link
        to="/profile"
        title="Profile"
        aria-label={`Profile (${primary})`}
        className={cn(
          avatarFrameClass,
          'outline-none ring-offset-[#F3F3F4] focus-visible:ring-2 focus-visible:ring-zinc-400'
        )}
        onClick={onNavigate}
      >
        {avatarBody}
      </Link>
      <div className="min-w-0 flex-1">
        <p className="truncate text-[13px] font-bold tracking-[-0.02em] text-zinc-900">{primary}</p>
        {subtitle ? (
          <p className="truncate text-xs font-medium tracking-[-0.01em] text-zinc-500">
            {subtitle}
          </p>
        ) : null}
      </div>
      <Popover open={accountMenuOpen} onOpenChange={setAccountMenuOpen}>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            className="shrink-0 text-zinc-500 hover:text-zinc-900"
            aria-label="Account menu"
          >
            <HugeiconsIcon icon={MoreHorizontalIcon} size={16} strokeWidth={1.6} />
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-44 p-0" align="end" side="top" sideOffset={8}>
          {accountMenuBody}
        </PopoverContent>
      </Popover>
    </div>
  )
}

function NavIcon({
  icon,
  className,
  badge = false,
  active = false,
}: {
  icon: SidebarIcon
  className?: string
  badge?: boolean
  active?: boolean
}) {
  if (badge) {
    return (
      <span className="relative flex size-4 shrink-0 items-center justify-center" aria-hidden>
        <span
          className={cn(
            'absolute left-1/2 top-1/2 flex size-5 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full',
            active ? 'bg-zinc-200/80' : 'bg-zinc-100/80'
          )}
        >
          <HugeiconsIcon icon={icon} size={13} strokeWidth={1.8} className={className} />
        </span>
      </span>
    )
  }

  return (
    <span className="flex size-4 shrink-0 items-center justify-center" aria-hidden>
      <HugeiconsIcon icon={icon} size={15} strokeWidth={1.6} className={className} />
    </span>
  )
}

function getMenuItemPath(item: MenuItem) {
  return item.href.split('?')[0]
}

function opensChatHistoryPanel(item: MenuItem) {
  return getMenuItemPath(item) === '/chat/history'
}

function isSidebarItemActive({
  item,
  pathname,
  chatHistoryOpen,
}: {
  item: MenuItem
  pathname: string
  chatHistoryOpen: boolean
}) {
  if (item.activeChatRoot) {
    return pathname === '/chat' && !chatHistoryOpen
  }
  if (opensChatHistoryPanel(item)) {
    return chatHistoryOpen || pathname === '/chat/history'
  }
  const itemPath = getMenuItemPath(item)
  return pathname === itemPath || pathname.startsWith(`${itemPath}/`)
}

function handleSidebarItemClick({
  event,
  item,
  onNavigate,
  onOpenChatHistory,
}: {
  event: MouseEvent<HTMLAnchorElement>
  item: MenuItem
  onNavigate: () => void
  onOpenChatHistory: () => void
}) {
  if (item.comingSoon) {
    event.preventDefault()
    return
  }
  if (opensChatHistoryPanel(item)) {
    event.preventDefault()
    onOpenChatHistory()
    return
  }
  onNavigate()
}

function SidebarNavSections({
  pathname,
  onNavigate,
  onOpenChatHistory,
  chatHistoryOpen,
  sections,
  collapsed = false,
}: {
  pathname: string
  onNavigate: () => void
  onOpenChatHistory: () => void
  chatHistoryOpen: boolean
  sections: SidebarSection[]
  collapsed?: boolean
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 pb-3 pt-3">
      {sections.map((section, sectionIndex) => (
        <div
          key={section.title ?? `sidebar-block-${sectionIndex}-${section.items[0]?.href}`}
          className="w-full"
        >
          {section.title ? (
            <div
              className={cn(
                'mb-2.5 flex h-[13px] items-center px-2',
                collapsed && 'w-9 justify-center px-0'
              )}
            >
              {collapsed ? (
                <span className="block h-px w-4 rounded-full bg-zinc-300/80" aria-hidden />
              ) : (
                <h3 className="globalnav-sidebar-section-title !mb-0 overflow-hidden whitespace-nowrap">
                  {section.title}
                </h3>
              )}
            </div>
          ) : null}
          <ul className="flex flex-col gap-0">
            {section.items.map((item) => {
              const isActive = isSidebarItemActive({ item, pathname, chatHistoryOpen })
              return (
                <li key={item.href} className="relative h-8">
                  <Link
                    to={item.href}
                    title={collapsed ? item.text : undefined}
                    aria-label={collapsed ? item.text : undefined}
                    className={cn(
                      'flex min-h-8 select-none items-center gap-2 rounded-[10px] py-1 text-[13px] font-medium transition-colors duration-150',
                      !collapsed && '-ml-0.5 pr-2 pl-2.5',
                      collapsed && 'absolute -left-0.5 size-8 justify-center gap-0 px-0 py-0',
                      isActive
                        ? 'bg-zinc-200/50 text-zinc-900'
                        : 'text-zinc-600 hover:bg-zinc-200/30 hover:text-zinc-900',
                      item.comingSoon && 'cursor-not-allowed opacity-40 hover:bg-transparent'
                    )}
                    onClick={(e) => {
                      handleSidebarItemClick({
                        event: e,
                        item,
                        onNavigate,
                        onOpenChatHistory,
                      })
                    }}
                  >
                    <NavIcon
                      icon={item.icon}
                      badge={item.iconBadge}
                      active={isActive}
                      className={cn(
                        isActive
                          ? 'text-zinc-900'
                          : item.iconBadge
                            ? 'text-zinc-400'
                            : 'text-zinc-600',
                        item.comingSoon && 'text-zinc-500'
                      )}
                    />
                    <span
                      className={cn(
                        'min-w-0 flex-1 truncate transition-opacity duration-150',
                        collapsed && 'hidden'
                      )}
                    >
                      {item.text}
                    </span>
                    {!collapsed && item.badgeCount ? (
                      <span className="min-w-5 rounded-full bg-zinc-200 px-1.5 text-center text-[10px] font-medium tabular-nums text-zinc-700">
                        {item.badgeCount > 99 ? '99+' : item.badgeCount}
                      </span>
                    ) : null}
                  </Link>
                </li>
              )
            })}
          </ul>
        </div>
      ))}
    </div>
  )
}

function ChatHistorySecondaryPanel({
  open,
  currentSessionId,
  refreshTrigger,
  chatSessionApi,
  onClose,
  onFallbackNavigate,
}: {
  open: boolean
  currentSessionId: string
  refreshTrigger: number
  chatSessionApi: ChatSessionPanelApi | null
  onClose: () => void
  onFallbackNavigate: (to: string) => void
}) {
  const [dateFilter, setDateFilter] = useState<ChatSessionDateFilter>('all')
  const [tagFilter, setTagFilter] = useState('all')
  const [panelWidth, setPanelWidth] = useState(readStoredChatHistoryWidth)
  const [resizing, setResizing] = useState(false)
  const panelElRef = useRef<HTMLElement | null>(null)
  const liveWidthRef = useRef(panelWidth)
  const resizeStartRef = useRef<{ startX: number; startWidth: number } | null>(null)
  const resizeRafRef = useRef(0)

  const handleSessionSelect = useCallback(
    async (sessionId: string) => {
      if (chatSessionApi) {
        await chatSessionApi.onSessionSelect(sessionId)
      } else {
        setStorageItem(SESSION_STORAGE_KEY, sessionId)
        onFallbackNavigate('/chat')
      }
    },
    [chatSessionApi, onFallbackNavigate]
  )

  const handleNewSession = useCallback(() => {
    if (chatSessionApi) {
      chatSessionApi.onNewSession()
    } else {
      onFallbackNavigate('/chat?new=1')
    }
    onClose()
  }, [chatSessionApi, onClose, onFallbackNavigate])

  const handleSessionDeleted = useCallback(
    (sessionId: string) => {
      chatSessionApi?.onSessionDeleted?.(sessionId)
    },
    [chatSessionApi]
  )

  useEffect(() => {
    if (resizing) return
    liveWidthRef.current = panelWidth
    try {
      window.localStorage.setItem(CHAT_HISTORY_WIDTH_STORAGE_KEY, String(panelWidth))
    } catch {
      /* ignore unavailable storage */
    }
  }, [panelWidth, resizing])

  const applyLiveWidth = useCallback((width: number) => {
    liveWidthRef.current = width
    panelElRef.current?.style.setProperty('--chat-history-width', `${width}px`)
  }, [])

  useEffect(() => {
    if (!resizing) return

    const previousCursor = document.body.style.cursor
    const previousUserSelect = document.body.style.userSelect
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
    applyLiveWidth(liveWidthRef.current)

    const handlePointerMove = (event: globalThis.PointerEvent) => {
      const start = resizeStartRef.current
      if (!start) return
      const next = clampChatHistoryWidth(start.startWidth + event.clientX - start.startX)
      liveWidthRef.current = next
      if (resizeRafRef.current !== 0) return
      resizeRafRef.current = window.requestAnimationFrame(() => {
        resizeRafRef.current = 0
        applyLiveWidth(liveWidthRef.current)
      })
    }

    const stopResize = () => {
      if (resizeRafRef.current !== 0) {
        window.cancelAnimationFrame(resizeRafRef.current)
        resizeRafRef.current = 0
      }
      const committed = liveWidthRef.current
      applyLiveWidth(committed)
      resizeStartRef.current = null
      setPanelWidth(committed)
      setResizing(false)
    }

    window.addEventListener('pointermove', handlePointerMove, { passive: true })
    window.addEventListener('pointerup', stopResize)
    window.addEventListener('pointercancel', stopResize)

    return () => {
      if (resizeRafRef.current !== 0) {
        window.cancelAnimationFrame(resizeRafRef.current)
        resizeRafRef.current = 0
      }
      document.body.style.cursor = previousCursor
      document.body.style.userSelect = previousUserSelect
      window.removeEventListener('pointermove', handlePointerMove)
      window.removeEventListener('pointerup', stopResize)
      window.removeEventListener('pointercancel', stopResize)
    }
  }, [applyLiveWidth, resizing])

  const beginResize = useCallback(
    (event: PointerEvent<HTMLButtonElement>) => {
      if (!open) return
      event.preventDefault()
      liveWidthRef.current = panelWidth
      resizeStartRef.current = {
        startX: event.clientX,
        startWidth: panelWidth,
      }
      setResizing(true)
    },
    [open, panelWidth]
  )

  const handleResizeKeyDown = useCallback(
    (event: KeyboardEvent<HTMLButtonElement>) => {
      if (!open) return

      if (event.key === 'Home') {
        event.preventDefault()
        setPanelWidth(CHAT_HISTORY_MIN_WIDTH)
        return
      }

      if (event.key === 'End') {
        event.preventDefault()
        setPanelWidth(CHAT_HISTORY_MAX_WIDTH)
        return
      }

      const delta = event.shiftKey ? 24 : 12
      if (event.key === 'ArrowLeft') {
        event.preventDefault()
        setPanelWidth((width) => clampChatHistoryWidth(width - delta))
      }
      if (event.key === 'ArrowRight') {
        event.preventDefault()
        setPanelWidth((width) => clampChatHistoryWidth(width + delta))
      }
    },
    [open]
  )

  const desktopPanelStyle = {
    '--chat-history-width': `${resizing ? liveWidthRef.current : panelWidth}px`,
    width: open ? 'var(--chat-history-width)' : 0,
    opacity: open ? 1 : 0,
    transform: open ? 'translateX(0)' : 'translateX(-12px)',
    transition: resizing
      ? 'none'
      : `width ${CHAT_HISTORY_TOGGLE_MS}ms cubic-bezier(0.23, 1, 0.32, 1), opacity ${CHAT_HISTORY_TOGGLE_MS}ms cubic-bezier(0.23, 1, 0.32, 1), transform ${CHAT_HISTORY_TOGGLE_MS}ms cubic-bezier(0.23, 1, 0.32, 1)`,
    ...(resizing ? { contain: 'layout style', willChange: 'width' } : {}),
  } as CSSProperties

  return (
    <>
      <aside
        ref={panelElRef}
        style={desktopPanelStyle}
        className={cn(
          'relative hidden h-full min-h-0 shrink-0 flex-col overflow-hidden border-l border-r border-zinc-200/70 bg-white md:flex',
          !open && 'pointer-events-none border-l-0 border-r-0',
          resizing && 'pointer-events-auto'
        )}
        aria-label="Chat history"
        aria-hidden={!open}
      >
        <div className="flex h-[47px] w-[var(--chat-history-width)] min-w-[var(--chat-history-width)] shrink-0 items-center justify-between gap-3 border-b border-zinc-200/70 px-5">
          <div className="min-w-0 flex-1">
            <p className="truncate text-[13px] font-semibold tracking-[-0.02em] text-zinc-900">
              Chat history
            </p>
          </div>
          <ChatHistoryFilterPopover
            dateFilter={dateFilter}
            tagFilter={tagFilter}
            onDateFilterChange={setDateFilter}
            onTagFilterChange={setTagFilter}
          />
        </div>
        <div className="min-h-0 w-[var(--chat-history-width)] min-w-[var(--chat-history-width)] flex-1 shrink-0 overflow-hidden">
          <ChatSessionSidebar
            currentSessionId={currentSessionId}
            refreshTrigger={refreshTrigger}
            searchQuery=""
            dateFilter={dateFilter}
            tagFilter={tagFilter}
            onNewSession={handleNewSession}
            onSessionDeleted={handleSessionDeleted}
            onSessionSelect={handleSessionSelect}
            onAutomationSelect={(automationId) =>
              onFallbackNavigate(`/automations/${automationId}`)
            }
            headerClassName="hidden"
            header={<div />}
          />
        </div>
        <button
          type="button"
          disabled={!open}
          aria-label="Resize chat history"
          title="Resize chat history"
          onPointerDown={beginResize}
          onKeyDown={handleResizeKeyDown}
          className={cn(
            'electron-no-drag group absolute inset-y-0 right-0 z-[120] hidden w-2.5 cursor-col-resize touch-none outline-none md:block',
            'focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-offset-2 focus-visible:ring-offset-white',
            !open && 'pointer-events-none opacity-0',
            resizing && 'cursor-col-resize'
          )}
        >
          <span
            className={cn(
              'pointer-events-none absolute inset-y-14 right-0 w-px rounded-full bg-transparent transition-colors duration-150',
              'group-hover:bg-zinc-300 group-focus-visible:bg-zinc-400',
              resizing && 'bg-zinc-400'
            )}
            aria-hidden
          />
        </button>
      </aside>
      <AnimatePresence initial={false}>
        {open ? (
          <motion.div
            key="chat-history-mobile-panel"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.18 }}
            className="fixed inset-0 z-[60] bg-black/15 backdrop-blur-sm md:hidden"
          >
            <button
              type="button"
              aria-label="Close chat history"
              className="absolute inset-0"
              onClick={onClose}
            />
            <motion.aside
              initial={{ x: -320 }}
              animate={{ x: 0 }}
              exit={{ x: -320 }}
              transition={{ duration: 0.24, ease: [0.23, 1, 0.32, 1] }}
              className="relative z-10 flex h-full w-[min(320px,calc(100vw-28px))] flex-col overflow-hidden bg-white shadow-[16px_0_40px_rgba(0,0,0,0.12)]"
              aria-label="Chat history"
            >
              <div className="flex h-[47px] shrink-0 items-center justify-between gap-3 border-b border-zinc-200/70 px-5">
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[13px] font-semibold tracking-[-0.02em] text-zinc-900">
                    Chat history
                  </p>
                </div>
                <ChatHistoryFilterPopover
                  dateFilter={dateFilter}
                  tagFilter={tagFilter}
                  onDateFilterChange={setDateFilter}
                  onTagFilterChange={setTagFilter}
                />
              </div>
              <div className="min-h-0 flex-1 overflow-hidden">
                <ChatSessionSidebar
                  currentSessionId={currentSessionId}
                  refreshTrigger={refreshTrigger}
                  searchQuery=""
                  dateFilter={dateFilter}
                  tagFilter={tagFilter}
                  onNewSession={handleNewSession}
                  onSessionDeleted={handleSessionDeleted}
                  onSessionSelect={handleSessionSelect}
                  onAutomationSelect={(automationId) =>
                    onFallbackNavigate(`/automations/${automationId}`)
                  }
                  headerClassName="hidden"
                  header={<div />}
                />
              </div>
            </motion.aside>
          </motion.div>
        ) : null}
      </AnimatePresence>
    </>
  )
}

const TOPBAR_TICK_PERCENT_FORMAT = {
  style: 'percent' as const,
  maximumFractionDigits: 2,
  minimumFractionDigits: 2,
  signDisplay: 'never' as const,
}

const TICKER_ROTATE_INTERVAL = 5000 // 5 seconds

type TickerRow = any

function useHeaderMarketTicker(marketData?: MarketDataResponse | null) {
  const [tickerIndex, setTickerIndex] = useState(0)

  const allTickerItems = useMemo((): TickerRow[] => {
    if (!marketData) return []
    return [
      ...marketData.indices.map((m) => ({
        label: m.label,
        change: m.change_percent,
        trend: m.trend,
      })),
      ...marketData.crypto.map((m) => ({
        label: m.label,
        change: m.change_percent,
        trend: m.trend,
      })),
      ...marketData.fx_rates.map((m) => ({
        label: m.label,
        change: m.change_percent,
        trend: m.trend,
      })),
    ]
  }, [marketData])

  const tickerCountRef = useRef(allTickerItems.length)
  tickerCountRef.current = allTickerItems.length

  const safeIndex = allTickerItems.length > 0 ? tickerIndex % allTickerItems.length : 0

  useEffect(() => {
    const interval = setInterval(() => {
      setTickerIndex((prev) => {
        const count = tickerCountRef.current
        if (count <= 1) return 0
        return (prev + 1) % count
      })
    }, TICKER_ROTATE_INTERVAL)
    return () => clearInterval(interval)
  }, [])

  return { allTickerItems, safeIndex }
}

function AppLayoutTopBar({
  currentDate,
  env,
  marketLoading,
  allTickerItems,
  safeIndex,
  onOpenMobileMenu,
}: {
  currentDate: string
  env: ReturnType<typeof useEnvironmentContext>
  marketLoading: boolean
  allTickerItems: TickerRow[]
  safeIndex: number
  onOpenMobileMenu: () => void
}) {
  const row = allTickerItems[safeIndex]

  return (
    <header className="relative flex h-10 w-full min-w-0 select-none items-center justify-between rounded-[10px] border border-zinc-200/50 bg-white/80 pl-4 pr-4 backdrop-blur-md">
      <div className="relative z-10 flex min-w-0 flex-1 items-center gap-4">
        {/* Mobile toggle */}
        <button
          type="button"
          className="p-1 text-zinc-600 transition-colors hover:text-zinc-900 md:hidden"
          onClick={onOpenMobileMenu}
          aria-label="Open navigation menu"
        >
          <HugeiconsIcon icon={Menu01Icon} size={15} strokeWidth={1.6} aria-hidden />
        </button>

        <div className="hidden flex-row items-center gap-2 text-[11px] leading-tight md:flex">
          <span className="font-medium text-zinc-900">{currentDate}</span>
          {(env.city || env.temperature != null) && (
            <span className="flex items-center gap-1.5 text-zinc-400">
              {env.city}
              {env.temperature != null && env.weatherCode && (
                <>
                  {env.city && <span className="opacity-40">·</span>}
                  <span className="inline-flex items-center gap-1">
                    <WeatherIcon code={env.weatherCode} />
                    <span className="inline-flex items-baseline gap-0 leading-none">
                      <NumberFlow
                        value={env.temperature ?? 0}
                        locales="en-HK"
                        format={{ maximumFractionDigits: 0, minimumFractionDigits: 0 }}
                        className="tabular-nums"
                      />
                      <span>°</span>
                    </span>
                  </span>
                </>
              )}
            </span>
          )}
        </div>
      </div>

      <div className="relative z-0 flex shrink-0 items-center">
        {marketLoading ? (
          <span className="text-[11px] text-zinc-400">Loading market data...</span>
        ) : row ? (
          <div className="flex items-baseline gap-1.5 text-[11px]">
            <span className="text-zinc-600">{row.label}</span>
            <span
              className={cn(
                'inline-flex items-baseline gap-0 font-medium',
                row.trend === 'up' ? 'text-emerald-600' : 'text-red-600'
              )}
            >
              {row.change == null || !Number.isFinite(row.change) ? (
                <span className="tabular-nums">—</span>
              ) : (
                <>
                  <span className="tabular-nums">{row.change >= 0 ? '+' : '−'}</span>
                  <NumberFlow
                    value={Math.abs(row.change) / 100}
                    locales="en-HK"
                    format={TOPBAR_TICK_PERCENT_FORMAT}
                    className="tabular-nums"
                  />
                  <span aria-hidden>{row.trend === 'up' ? ' ↑' : ' ↓'}</span>
                </>
              )}
            </span>
          </div>
        ) : null}
      </div>
    </header>
  )
}

type DesktopSidebarPeekApi = {
  open: () => void
  scheduleClose: () => void
  close: () => void
}

/**
 * Isolated peek layer: open/close state lives here so hover does not re-render
 * AppLayout + Outlet (the main source of previous jank).
 */
function DesktopSidebarPeek({
  apiRef,
  sidebarWidth,
  pathname,
  sections,
  chatHistoryOpen,
  onNavigate,
  onOpenChatHistory,
}: {
  apiRef: MutableRefObject<DesktopSidebarPeekApi | null>
  sidebarWidth: number
  pathname: string
  sections: SidebarSection[]
  chatHistoryOpen: boolean
  onNavigate: () => void
  onOpenChatHistory: () => void
}) {
  const [open, setOpen] = useState(false)
  const [mounted, setMounted] = useState(false)
  const closeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const clearCloseTimer = useCallback(() => {
    if (closeTimerRef.current == null) return
    clearTimeout(closeTimerRef.current)
    closeTimerRef.current = null
  }, [])

  const openPeek = useCallback(() => {
    clearCloseTimer()
    setMounted(true)
    setOpen(true)
  }, [clearCloseTimer])

  const closePeek = useCallback(() => {
    clearCloseTimer()
    setOpen(false)
  }, [clearCloseTimer])

  const scheduleClosePeek = useCallback(() => {
    clearCloseTimer()
    closeTimerRef.current = setTimeout(() => {
      setOpen(false)
      closeTimerRef.current = null
    }, SIDEBAR_PEEK_CLOSE_MS)
  }, [clearCloseTimer])

  useEffect(() => {
    apiRef.current = {
      open: openPeek,
      scheduleClose: scheduleClosePeek,
      close: closePeek,
    }
    return () => {
      apiRef.current = null
    }
  }, [apiRef, openPeek, scheduleClosePeek, closePeek])

  useEffect(() => {
    if (!open) return
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') closePeek()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, closePeek])

  useEffect(() => () => clearCloseTimer(), [clearCloseTimer])

  return (
    <>
      <div
        aria-hidden
        className="electron-no-drag pointer-events-auto fixed bottom-0 left-0 z-[240] hidden md:block"
        style={{
          top: 'max(env(titlebar-area-height, 40px), 40px)',
          width: SIDEBAR_PEEK_EDGE_PX,
        }}
        onPointerEnter={openPeek}
        onPointerLeave={scheduleClosePeek}
      />
      <button
        type="button"
        tabIndex={-1}
        aria-label="Dismiss navigation"
        aria-hidden={!open}
        className={cn(
          'electron-no-drag fixed inset-0 z-[245] hidden bg-black/20 md:block',
          'transition-opacity duration-150 ease-out',
          open ? 'pointer-events-auto opacity-100' : 'pointer-events-none opacity-0'
        )}
        onClick={closePeek}
        onPointerEnter={scheduleClosePeek}
      />
      <aside
        data-app-sidebar-peek
        aria-label="Navigation"
        aria-hidden={!open}
        style={{
          ['--app-sidebar-width' as string]: `${sidebarWidth}px`,
          top: 'calc(max(env(titlebar-area-height, 40px), 40px) + 6px)',
          width: 'min(var(--app-sidebar-width), calc(100vw - 28px))',
          contain: 'layout paint style',
          willChange: open ? 'transform' : 'auto',
        }}
        className={cn(
          'electron-no-drag fixed bottom-2 left-2 z-[250] hidden flex-col overflow-hidden rounded-[12px] border border-zinc-200/80 bg-white md:flex',
          'shadow-[0_8px_28px_rgba(0,0,0,0.12)]',
          'transition-transform duration-150 ease-out',
          open
            ? 'pointer-events-auto translate-x-0'
            : 'pointer-events-none -translate-x-[calc(100%+0.75rem)]'
        )}
        onPointerEnter={openPeek}
        onPointerLeave={scheduleClosePeek}
      >
        {mounted ? (
          <div className="flex h-full min-h-0 w-full min-w-0 flex-col pb-2">
            <SidebarNavSections
              pathname={pathname}
              onNavigate={onNavigate}
              onOpenChatHistory={onOpenChatHistory}
              chatHistoryOpen={chatHistoryOpen}
              sections={sections}
              collapsed={false}
            />
            <SidebarProfileFooter
              collapsed={false}
              onNavigate={onNavigate}
              onOpenChatHistory={onOpenChatHistory}
            />
          </div>
        ) : null}
      </aside>
    </>
  )
}

export function AppLayout({ marketData, marketLoading = false }: AppLayoutProps) {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [sidebarWidth, setSidebarWidth] = useState(readStoredSidebarWidth)
  const [sidebarResizing, setSidebarResizing] = useState(false)
  const [chatSessionApi, setChatSessionApi] = useState<ChatSessionPanelApi | null>(null)
  const [chatHistoryPanelOpen, setChatHistoryPanelOpen] = useState(false)
  const sidebarResizeStartRef = useRef<{ startX: number; startWidth: number } | null>(null)
  /** Live width during drag — updated without React so Outlet does not re-render. */
  const liveSidebarWidthRef = useRef(sidebarWidth)
  const sidebarElRef = useRef<HTMLElement | null>(null)
  const sidebarResizeRafRef = useRef(0)
  const sidebarPeekApiRef = useRef<DesktopSidebarPeekApi | null>(null)
  const [fallbackChatSessionId] = useState(() => {
    try {
      return localStorage.getItem(SESSION_STORAGE_KEY) ?? ''
    } catch {
      return ''
    }
  })
  const location = useLocation()
  const navigate = useNavigate()
  const currentDateKey = useLocalDateKey()
  const currentDate = useMemo(() => formatLongLocalDateKey(currentDateKey), [currentDateKey])
  const env = useEnvironmentContext()
  const { allTickerItems, safeIndex } = useHeaderMarketTicker(marketData)
  const { me } = useUserAuth()
  const { status: adminStatus, me: adminMe } = useAdminAuth()
  const isDesktopShell =
    isLocalAppMode() || (typeof window !== 'undefined' && Boolean(window.vestryDesktop))
  const titlebarGeometry = useElectronTitlebarGeometry(isDesktopShell)
  // Show the Memory entry whenever curated memory isn't *known* to be off.
  // - loading / unauthed / expired -> show it; clicking lands on /memory and
  //   RequireAdmin renders the inline login card. Without this, there is no
  //   discoverable entry point for an operator who hasn't logged in yet.
  // - authed -> respect the `curated_enabled` feature flag from /admin/auth/me.
  const showMemoryEntry = adminStatus === 'authed' ? Boolean(adminMe?.curated_enabled) : true
  const showToolsEntry = Boolean(me?.isAdmin)
  const unreadAutomationRuns = useUnreadAutomationRuns()
  const unreadAutomationRunCount = unreadAutomationRuns.data?.length ?? 0
  const sidebarSections = useMemo(
    () =>
      buildSidebarSections({
        showMemory: showMemoryEntry,
        showTools: showToolsEntry,
        unreadAutomationRuns: unreadAutomationRunCount,
      }),
    [showMemoryEntry, showToolsEntry, unreadAutomationRunCount]
  )

  const toggleMobileMenu = useCallback(() => {
    setMobileMenuOpen((prev) => !prev)
  }, [])

  const closeMobileMenu = useCallback(() => {
    setMobileMenuOpen(false)
  }, [])

  const closeChatHistoryPanel = useCallback(() => {
    setChatHistoryPanelOpen(false)
  }, [])

  const handlePrimaryNavigate = useCallback(() => {
    setMobileMenuOpen(false)
    setChatHistoryPanelOpen(false)
    sidebarPeekApiRef.current?.close()
  }, [])

  const handleFallbackChatNavigate = useCallback(
    (to: string) => {
      navigate(to)
    },
    [navigate]
  )

  const toggleChatHistoryPanel = useCallback(() => {
    setMobileMenuOpen(false)
    sidebarPeekApiRef.current?.close()
    const isChatRoute = location.pathname.startsWith('/chat')
    setChatHistoryPanelOpen((prev) => (isChatRoute ? !prev : true))
    if (!isChatRoute) {
      navigate('/chat')
    }
  }, [location.pathname, navigate])

  // Close sheet on navigation (Biome’s deps rule misfires here: we intentionally key off pathname).
  // biome-ignore lint/correctness/useExhaustiveDependencies: sync drawer with route changes
  useEffect(() => {
    setMobileMenuOpen(false)
  }, [location.pathname])

  useEffect(() => {
    if (location.pathname !== '/chat/history') {
      return
    }
    setChatHistoryPanelOpen(true)
    navigate('/chat', { replace: true })
  }, [location.pathname, navigate])

  const layoutOutletContext = useMemo<AppLayoutChatOutletContext>(
    () => ({
      marketData,
      marketLoading,
      setChatSessionApi,
    }),
    [marketData, marketLoading]
  )

  const toggleSidebarCollapsed = useCallback(() => {
    sidebarPeekApiRef.current?.close()
    setSidebarCollapsed((prev) => !prev)
  }, [])

  useEffect(() => {
    if (sidebarResizing) return
    liveSidebarWidthRef.current = sidebarWidth
    try {
      window.localStorage.setItem(SIDEBAR_WIDTH_STORAGE_KEY, String(sidebarWidth))
    } catch {
      /* ignore unavailable storage */
    }
  }, [sidebarWidth, sidebarResizing])

  const applyLiveSidebarWidth = useCallback((width: number) => {
    liveSidebarWidthRef.current = width
    sidebarElRef.current?.style.setProperty('--app-sidebar-width', `${width}px`)
  }, [])

  useEffect(() => {
    if (!sidebarResizing) return

    const previousCursor = document.body.style.cursor
    const previousUserSelect = document.body.style.userSelect
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
    applyLiveSidebarWidth(liveSidebarWidthRef.current)

    const handlePointerMove = (event: globalThis.PointerEvent) => {
      const start = sidebarResizeStartRef.current
      if (!start) return
      const next = clampSidebarWidth(start.startWidth + event.clientX - start.startX)
      liveSidebarWidthRef.current = next
      if (sidebarResizeRafRef.current !== 0) return
      sidebarResizeRafRef.current = window.requestAnimationFrame(() => {
        sidebarResizeRafRef.current = 0
        applyLiveSidebarWidth(liveSidebarWidthRef.current)
      })
    }

    const stopResize = () => {
      if (sidebarResizeRafRef.current !== 0) {
        window.cancelAnimationFrame(sidebarResizeRafRef.current)
        sidebarResizeRafRef.current = 0
      }
      const committed = liveSidebarWidthRef.current
      applyLiveSidebarWidth(committed)
      sidebarResizeStartRef.current = null
      setSidebarWidth(committed)
      setSidebarResizing(false)
    }

    window.addEventListener('pointermove', handlePointerMove, { passive: true })
    window.addEventListener('pointerup', stopResize)
    window.addEventListener('pointercancel', stopResize)

    return () => {
      if (sidebarResizeRafRef.current !== 0) {
        window.cancelAnimationFrame(sidebarResizeRafRef.current)
        sidebarResizeRafRef.current = 0
      }
      document.body.style.cursor = previousCursor
      document.body.style.userSelect = previousUserSelect
      window.removeEventListener('pointermove', handlePointerMove)
      window.removeEventListener('pointerup', stopResize)
      window.removeEventListener('pointercancel', stopResize)
    }
  }, [applyLiveSidebarWidth, sidebarResizing])

  const beginSidebarResize = useCallback(
    (event: PointerEvent<HTMLButtonElement>) => {
      if (sidebarCollapsed) return
      event.preventDefault()
      liveSidebarWidthRef.current = sidebarWidth
      sidebarResizeStartRef.current = {
        startX: event.clientX,
        startWidth: sidebarWidth,
      }
      setSidebarResizing(true)
    },
    [sidebarCollapsed, sidebarWidth]
  )

  const handleSidebarResizeKeyDown = useCallback(
    (event: KeyboardEvent<HTMLButtonElement>) => {
      if (sidebarCollapsed) return

      if (event.key === 'Home') {
        event.preventDefault()
        setSidebarWidth(SIDEBAR_MIN_WIDTH)
        return
      }

      if (event.key === 'End') {
        event.preventDefault()
        setSidebarWidth(SIDEBAR_MAX_WIDTH)
        return
      }

      const delta = event.shiftKey ? 24 : 12
      if (event.key === 'ArrowLeft') {
        event.preventDefault()
        setSidebarWidth((width) => clampSidebarWidth(width - delta))
      }
      if (event.key === 'ArrowRight') {
        event.preventDefault()
        setSidebarWidth((width) => clampSidebarWidth(width + delta))
      }
    },
    [sidebarCollapsed]
  )

  // Prefer live ref while dragging so incidental AppLayout re-renders (ticker,
  // auth) do not snap width back to the pre-drag React state.
  const sidebarStyle = {
    '--app-sidebar-width': `${sidebarResizing ? liveSidebarWidthRef.current : sidebarWidth}px`,
    ...(sidebarResizing ? { contain: 'layout style', willChange: 'width' } : {}),
  } as CSSProperties

  const mainColumnStyle: CSSProperties | undefined = isDesktopShell
    ? {
        paddingLeft: sidebarCollapsed ? DESKTOP_SHELL_GUTTER_PX : 0,
        transition: sidebarResizing ? undefined : `padding-left ${SIDEBAR_TOGGLE_MS}ms ease-in-out`,
      }
    : undefined
  const toolbarRowStyle: CSSProperties | undefined = isDesktopShell
    ? {
        paddingLeft: sidebarCollapsed ? titlebarGeometry.toolbarClearPx : 0,
        transition: sidebarResizing ? undefined : `padding-left ${SIDEBAR_TOGGLE_MS}ms ease-in-out`,
      }
    : undefined

  if (location.pathname === '/onboarding') {
    return (
      <div
        className="relative flex h-screen w-full flex-col overflow-hidden bg-[#f7f7f6] text-zinc-900 font-sans"
        data-onboarding-focus-layout
      >
        {isDesktopShell ? (
          <div
            className="electron-titlebar-h electron-drag-region hidden w-full shrink-0 bg-[#f7f7f6] md:block"
            aria-hidden
          />
        ) : null}
        <main className="flex min-h-0 min-w-0 flex-1 overflow-hidden">
          <Outlet context={layoutOutletContext} />
        </main>
      </div>
    )
  }

  return (
    <div className="relative flex h-screen w-full overflow-hidden bg-[#F3F3F4] text-zinc-900 font-sans">
      {isDesktopShell ? (
        /* Titlebar chrome above the main TopBar (z-310). Drag only the
           traffic-light gutter — never the toggle box, and never the spend
           toolbar. Toggle left position stays titlebarGeometry.toggleLeftPx. */
        <div className="electron-titlebar-h pointer-events-none absolute inset-x-0 top-0 z-[400] hidden md:block">
          <div
            aria-hidden
            className="electron-drag-region pointer-events-auto absolute inset-y-0 left-0"
            style={{ width: Math.max(0, titlebarGeometry.toggleLeftPx) }}
          />
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-expanded={!sidebarCollapsed}
            style={{ left: titlebarGeometry.toggleLeftPx }}
            onClick={toggleSidebarCollapsed}
            onPointerEnter={() => {
              if (sidebarCollapsed) sidebarPeekApiRef.current?.open()
            }}
            onPointerLeave={() => {
              if (sidebarCollapsed) sidebarPeekApiRef.current?.scheduleClose()
            }}
            className="electron-no-drag electron-titlebar-toggle-pos pointer-events-auto absolute z-[1] size-8 rounded-[9px] bg-transparent text-zinc-500 hover:bg-zinc-200/50 hover:text-zinc-900 aria-expanded:bg-transparent aria-expanded:text-zinc-500"
          >
            <HugeiconsIcon
              icon={sidebarCollapsed ? LayoutAlignLeftIcon : LayoutAlignRightIcon}
              size={16}
              strokeWidth={1.6}
            />
          </Button>
        </div>
      ) : null}
      {isDesktopShell && sidebarCollapsed ? (
        <DesktopSidebarPeek
          apiRef={sidebarPeekApiRef}
          sidebarWidth={sidebarWidth}
          pathname={location.pathname}
          sections={sidebarSections}
          chatHistoryOpen={chatHistoryPanelOpen}
          onNavigate={handlePrimaryNavigate}
          onOpenChatHistory={toggleChatHistoryPanel}
        />
      ) : null}
      {/* ==========================================
          SIDEBAR (Persistent on Desktop, Drawer on Mobile)
          ========================================== */}

      {/* Mobile scrim — button so keyboard users can dismiss */}
      <button
        type="button"
        aria-label="Close navigation"
        className={cn(
          'fixed inset-0 z-40 bg-black/20 backdrop-blur-sm transition-opacity md:hidden',
          mobileMenuOpen ? 'visible opacity-100' : 'pointer-events-none invisible opacity-0'
        )}
        onClick={closeMobileMenu}
      />

      <div className="flex min-h-0 min-w-0 flex-1">
        <aside
          ref={sidebarElRef}
          data-app-sidebar
          style={sidebarStyle}
          className={cn(
            // z-50: mobile drawer above scrim; md:z-0: flex sibling must not stack above main (static flex items still use z-index)
            'fixed inset-y-0 left-0 z-50 flex w-[min(var(--app-sidebar-width),calc(100vw-28px))] flex-col overflow-hidden bg-[#F3F3F4] transition-[width,transform] ease-in-out md:static md:z-0 md:translate-x-0 md:relative',
            isDesktopShell ? 'pt-14 md:pt-0' : 'pt-14',
            // Desktop shell: collapse means fully hidden (Linear-style); web keeps the icon rail.
            sidebarCollapsed
              ? isDesktopShell
                ? 'md:w-0'
                : 'md:w-[65px]'
              : 'md:w-[var(--app-sidebar-width)]',
            sidebarResizing ? 'transition-transform md:transition-none' : 'duration-300',
            mobileMenuOpen ? 'translate-x-0' : '-translate-x-full md:translate-x-0'
          )}
        >
          {isDesktopShell ? (
            /* Height spacer only — do not mark as drag; a sidebar drag strip
               overlaps the absolute toggle and steals Electron clicks. */
            <div className="electron-titlebar-h relative hidden w-full shrink-0 md:block" />
          ) : null}
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-expanded={!sidebarCollapsed}
            onClick={toggleSidebarCollapsed}
            className={cn(
              'electron-no-drag absolute z-[110] hidden bg-transparent text-zinc-500 hover:bg-transparent hover:text-zinc-900 aria-expanded:bg-transparent aria-expanded:text-zinc-500 dark:hover:bg-transparent md:inline-flex',
              isDesktopShell && 'md:hidden',
              'left-3 top-2.5 size-10 rounded-[10px]'
            )}
          >
            <HugeiconsIcon
              icon={sidebarCollapsed ? LayoutAlignLeftIcon : LayoutAlignRightIcon}
              size={16}
              strokeWidth={1.6}
            />
          </Button>
          <button
            type="button"
            disabled={sidebarCollapsed}
            aria-label="Resize navigation sidebar"
            title="Resize navigation sidebar"
            onPointerDown={beginSidebarResize}
            onKeyDown={handleSidebarResizeKeyDown}
            className={cn(
              'electron-no-drag group absolute inset-y-0 right-0 z-[120] hidden w-2.5 cursor-col-resize touch-none outline-none md:block',
              'focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#F3F3F4]',
              sidebarCollapsed && 'pointer-events-none opacity-0',
              sidebarResizing && 'cursor-col-resize'
            )}
          >
            <span
              className={cn(
                'pointer-events-none absolute inset-y-14 right-0 w-px rounded-full bg-transparent transition-colors duration-150',
                'group-hover:bg-zinc-300 group-focus-visible:bg-zinc-400',
                sidebarResizing && 'bg-zinc-400'
              )}
              aria-hidden
            />
          </button>
          <div
            className={cn(
              'flex h-full min-h-0 w-full min-w-0 flex-col pb-2',
              // Desktop shell: keep content at natural width so collapsing
              // clips it like a curtain instead of squishing labels.
              isDesktopShell &&
                'md:w-[var(--app-sidebar-width)] md:min-w-[var(--app-sidebar-width)]'
            )}
          >
            {/* Collapsed desktop: nav lives in DesktopSidebarPeek only. */}
            {!(isDesktopShell && sidebarCollapsed) ? (
              <>
                <SidebarNavSections
                  pathname={location.pathname}
                  onNavigate={handlePrimaryNavigate}
                  onOpenChatHistory={toggleChatHistoryPanel}
                  chatHistoryOpen={chatHistoryPanelOpen}
                  sections={sidebarSections}
                  collapsed={sidebarCollapsed && !isDesktopShell}
                />
                <SidebarProfileFooter
                  collapsed={sidebarCollapsed && !isDesktopShell}
                  onNavigate={handlePrimaryNavigate}
                  onOpenChatHistory={toggleChatHistoryPanel}
                />
              </>
            ) : null}
          </div>
        </aside>

        {/* ==========================================
          MAIN CONTENT AREA (Outlet)
          ========================================== */}
        <div
          style={mainColumnStyle}
          className="relative z-0 flex min-h-0 min-w-0 flex-1 flex-col bg-[#F3F3F4] pr-2 pb-2 md:z-10"
        >
          {/* TopBar below titlebar chrome (z-400). Shell is pointer-events-none
              so it never covers the toggle; chips/drag-gap re-enable hits. */}
          <div
            className={cn(
              'relative z-40 shrink-0 overflow-visible pb-0',
              isDesktopShell ? 'pointer-events-none pt-[3px] md:z-[310]' : 'pt-2.5 md:z-[100]'
            )}
          >
            <div
              style={toolbarRowStyle}
              className={cn(
                'flex w-full min-w-0 flex-row items-center',
                isDesktopShell ? 'mb-1' : 'mb-3.5'
              )}
            >
              <div className="electron-no-drag pointer-events-auto flex min-w-0 w-full max-w-[479px] shrink-0 items-center">
                <AppLayoutTopBar
                  currentDate={currentDate}
                  env={env}
                  marketLoading={marketLoading}
                  allTickerItems={allTickerItems}
                  safeIndex={safeIndex}
                  onOpenMobileMenu={toggleMobileMenu}
                />
              </div>
              <div
                className={cn(
                  'hidden h-10 min-w-3 flex-1 md:block',
                  isDesktopShell && 'pointer-events-auto electron-drag-region'
                )}
              />
              <AppLayoutSpendToolbar className="electron-no-drag pointer-events-auto relative hidden h-10 w-auto min-w-0 shrink-0 md:flex" />
            </div>
          </div>

          <div
            className={cn(
              'flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden',
              sidebarResizing && 'pointer-events-none'
            )}
          >
            <main className="relative flex min-h-0 flex-1 overflow-hidden rounded-[10px] bg-white shadow-[0_1px_2px_rgba(0,0,0,0.03),0_8px_24px_rgba(0,0,0,0.04)]">
              <ChatHistorySecondaryPanel
                open={chatHistoryPanelOpen}
                currentSessionId={chatSessionApi?.sessionId ?? fallbackChatSessionId}
                refreshTrigger={chatSessionApi?.sessionRefreshTrigger ?? 0}
                chatSessionApi={chatSessionApi}
                onClose={closeChatHistoryPanel}
                onFallbackNavigate={handleFallbackChatNavigate}
              />
              <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
                <Outlet context={layoutOutletContext} />
              </div>
            </main>
          </div>
        </div>
      </div>
    </div>
  )
}
