import { DesktopInteractiveTiming } from '@/components/desktop/DesktopInteractiveTiming'
import { AppNavigationLink } from './AppNavigationLink'
import { AppleLogoIcon } from '@/components/common/appleLogoIcon'
import { AppearanceSettings } from '@/components/settings/AppearanceSettings'
import { useNotificationCount } from '@/features/notifications/hooks'
import { useAccountUsage } from '@/components/settings/useAccountUsage'
import { SETTINGS_PAGES } from '@/components/layout/settingsNavigation'
import { ChatGPTMigrationAnnouncement } from '@/components/codex/ChatGPTMigrationAnnouncement'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { PerformanceMonitor } from '@/components/dev/PerformanceMonitor'
import { SidebarDisclosure } from '@/components/layout/SidebarDisclosure'
import { FavoriteAccountsList, useSidebarFavoriteAccounts } from '@/components/layout/FavoriteAccounts'
import { resolveSidebarDestination, SidebarDestinationContext } from '@/components/layout/sidebarDestination'
import { HelpWhatsNew } from '@/components/layout/HelpWhatsNew'
import { TransactionEditorDialog } from '@/components/transactions/TransactionEditorDialog'
import { Button } from '@/components/ui/Button'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuCascade,
  VestrySelectionMenuNavRow,
  VestrySelectionMenuLabel,
  VestrySelectionMenuOption,
  VestrySelectionMenuSeparator,
} from '@/components/ui/vestry-selection-menu'
import { SiriWelcomeDialog } from '@/components/welcome/SiriWelcomeDialog'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useUnreadAutomationRunCount } from '@/features/automations/hooks'
import { useCategories } from '@/features/categories/hooks'
import { GettingStartedChecklist } from '@/features/guidance/GettingStartedChecklist'
import { usePrefersReducedMotion } from '@/hooks/usePrefersReducedMotion'
import { requestBetaFeedback } from '@/lib/betaFeedback'
import { cn } from '@/lib/utils'
import {
  CHAT_SESSION_TAG_FILTERS,
  type ChatSessionDateFilter,
  type ChatSessionGroupMode,
  ChatSessionSidebar,
} from '@/pages/ChatPage/ChatSessionSidebar'
import type { MarketDataResponse } from '@/shared/api/generated/model'
import { isLocalAppMode } from '@/shared/api/runtime'
import { hasSeenFirstEntryWelcome, markFirstEntryWelcomeSeen } from '@/shared/userStorage'
import {
  AddMoneyCircleIcon,
  BubbleChatIcon,
  HelpCircleIcon,
  SecurityCheckIcon,
  LogoutSquare01Icon,
  WorkflowCircle06Icon,
} from '@hugeicons/core-free-icons'
import { NavigationIcon } from '@/components/icons/NavigationIcon'
import { animate, motion, useMotionValue, useTransform } from 'framer-motion'
import type { CSSProperties, MouseEvent, MutableRefObject, ReactNode } from 'react'
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router'
import '@/components/ui/GlobalNav.css'
import { AppGlobalSearch } from '@/components/layout/AppGlobalSearch'
import { SidebarTitle } from '@/components/layout/SidebarTitle'
import { handleSidebarNavigationKey } from '@/components/layout/sidebarKeyboardNavigation'
import { useSidebarPreferences } from '@/components/layout/useSidebarPreferences'
import '@/components/layout/AppSidebar.css'
import { AppLayoutSpendToolbar } from '@/components/layout/AppLayoutSpendToolbar'
import { APP_LAYOUT_SURFACE_CLASS } from '@/components/layout/appLayoutSurface'
import { AppSidebarResizeHandle } from '@/components/layout/AppSidebarResizeHandle'
import { DesktopNavigationControls } from '@/components/layout/DesktopNavigationControls'
import { WorkspacePageBoundary } from './WorkspacePageBoundary'
import { WorkspaceTabStrip } from '@/components/layout/WorkspaceTabStrip'
import type {
  AppLayoutChatOutletContext,
  ChatSessionPanelApi,
} from '@/components/layout/appLayoutChatOutletContext'
import { setAppSidebarResizing } from '@/components/layout/appSidebarResizeLifecycle'
import {
  type ElectronTitlebarGeometry,
  type ElectronTitlebarRect,
  TITLEBAR_NAVIGATION_WIDTH_PX,
  TITLEBAR_TOGGLE_WIDTH_PX,
  TITLEBAR_TRAILING_GAP_PX,
  resolveElectronTitlebarGeometry,
} from '@/components/layout/electronTitlebarGeometry'
import { useWorkspaceTabs } from '@/components/layout/useWorkspaceTabs'
import { SettingsSidebar } from './SettingsSidebar'
import { isSettingsPath, workspaceChatHref } from '@/components/layout/workspaceTabs'

type SidebarIcon = import('@/components/icons/NavigationIcon').NavigationIconSource

/**
 * Keep the active route outside AppLayout's resize render cycle. The outlet
 * context is memoized, so shell-only state changes (including resize start and
 * stop) should not make a long chat transcript render again.
 */
const StableLayoutOutlet = memo(function StableLayoutOutlet({
  context,
}: {
  context: AppLayoutChatOutletContext
}) {
  return <Outlet context={context} />
})

const StableChatSessionSidebar = memo(ChatSessionSidebar)

type MenuItem = {
  text: string
  href: string
  comingSoon?: boolean
  /** Active only for exact `/chat` (not `/chat/reports`, etc.) */
  activeChatRoot?: boolean
  iconBadge?: boolean
  badgeCount?: number
  badgeTone?: 'blue'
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

const SIDEBAR_WIDTH_STORAGE_KEY = 'sidebar-width'
const SIDEBAR_DEFAULT_WIDTH = 275
const SIDEBAR_MIN_WIDTH = 240
const SIDEBAR_MAX_WIDTH = 520
const SIDEBAR_COLLAPSE_THRESHOLD = 120
const SIDEBAR_AUTO_COLLAPSE_WIDTH = 720
const SIDEBAR_PEEK_INTENT_MS = 100
/** Left-edge hit target width while the desktop sidebar is collapsed. */
const SIDEBAR_PEEK_EDGE_PX = 12
/** Matches Tailwind `pl-2` — desktop shell gutter when the sidebar is fully hidden. */
const DESKTOP_SHELL_GUTTER_PX = 8
const SIDEBAR_SPRING = { type: 'spring', duration: 0.5, bounce: 0.1 } as const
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

function clampSidebarWidth(width: number, shellWidth = Number.POSITIVE_INFINITY) {
  return Number.isFinite(width)
    ? Math.max(
        SIDEBAR_MIN_WIDTH,
        Math.min(width, SIDEBAR_MAX_WIDTH, shellWidth - SIDEBAR_MIN_WIDTH)
      )
    : SIDEBAR_DEFAULT_WIDTH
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
    return Number.isFinite(parsed)
      ? clampSidebarWidth(parsed, window.innerWidth)
      : SIDEBAR_DEFAULT_WIDTH
  } catch {
    return SIDEBAR_DEFAULT_WIDTH
  }
}

function ChatListControlsPopover({
  groupMode,
  dateFilter,
  tagFilter,
  onGroupModeChange,
  onDateFilterChange,
  onTagFilterChange,
  onOpenChange,
}: {
  groupMode: ChatSessionGroupMode
  dateFilter: ChatSessionDateFilter
  tagFilter: string
  onGroupModeChange: (value: ChatSessionGroupMode) => void
  onDateFilterChange: (value: ChatSessionDateFilter) => void
  onTagFilterChange: (value: string) => void
  onOpenChange?: (open: boolean) => void
}) {
  const [open, setOpen] = useState(false)
  const hasActiveFilter = dateFilter !== 'all' || tagFilter !== 'all' || groupMode !== 'date'
  const selectGroupMode = (value: ChatSessionGroupMode) => {
    onGroupModeChange(value)
    setOpen(false)
    onOpenChange?.(false)
  }
  const selectDateFilter = (value: ChatSessionDateFilter) => {
    onDateFilterChange(value)
    setOpen(false)
    onOpenChange?.(false)
  }
  const selectTagFilter = (value: string) => {
    onTagFilterChange(value)
    setOpen(false)
    onOpenChange?.(false)
  }

  const handleOpenChange = (nextOpen: boolean) => {
    setOpen(nextOpen)
    onOpenChange?.(nextOpen)
  }

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          aria-label="Chat list group and filter"
          className={cn(
            'size-6 shrink-0 bg-transparent text-muted-foreground opacity-0 transition-[color,opacity] hover:bg-transparent hover:text-foreground group-hover/chat-list:opacity-100 focus-visible:opacity-100 data-[state=open]:opacity-100',
            hasActiveFilter && 'text-foreground'
          )}
        >
          <NavigationIcon icon="ui_more" size={15} strokeWidth={1.7} />
        </Button>
      </PopoverTrigger>
      <VestrySelectionMenuContent align="end" side="bottom" sideOffset={6}>
        <div className="flex flex-col">
          <div className="flex flex-col">
            <VestrySelectionMenuLabel>Group</VestrySelectionMenuLabel>
            {(
              [
                { value: 'date', label: 'Date' },
                { value: 'tag', label: 'Tag' },
                { value: 'none', label: 'None' },
              ] as const
            ).map((option) => (
              <VestrySelectionMenuOption
                key={option.value}
                label={option.label}
                selected={groupMode === option.value}
                onSelect={() => selectGroupMode(option.value)}
              />
            ))}
          </div>

          <VestrySelectionMenuSeparator />

          <div className="flex flex-col">
            <VestrySelectionMenuLabel>Date range</VestrySelectionMenuLabel>
            {CHAT_HISTORY_DATE_FILTERS.map((option) => (
              <VestrySelectionMenuOption
                key={option.value}
                label={option.label}
                selected={dateFilter === option.value}
                onSelect={() => selectDateFilter(option.value)}
              />
            ))}
          </div>

          <VestrySelectionMenuSeparator />

          <div className="flex flex-col">
            <VestrySelectionMenuLabel>Tag</VestrySelectionMenuLabel>
            <VestrySelectionMenuOption
              label="All"
              selected={tagFilter === 'all'}
              onSelect={() => selectTagFilter('all')}
            />
            {CHAT_SESSION_TAG_FILTERS.map((option) => (
              <VestrySelectionMenuOption
                key={option.value}
                label={option.label}
                selected={tagFilter === option.value}
                onSelect={() => selectTagFilter(option.value)}
              />
            ))}
          </div>
        </div>
      </VestrySelectionMenuContent>
    </Popover>
  )
}

interface AppLayoutProps {
  marketData?: MarketDataResponse | null
  marketLoading?: boolean
}

/** Ask Vestry (no section label); Core Ledger */
function buildSidebarSections({
  unreadAutomationRuns,
  unreadNotifications,
}: {
  unreadAutomationRuns: number
  unreadNotifications: number
}): SidebarSection[] {
  return [
    {
      items: [
        {
          text: 'New chat',
          href: '/chat?new=1',
          icon: 'pencil',
          activeChatRoot: true,
        },
        {
          text: 'Notifications',
          href: '/notifications',
          icon: 'bell',
          badgeCount: unreadNotifications,
          badgeTone: 'blue',
        },
        {
          text: 'Automations',
          href: '/automations',
          icon: WorkflowCircle06Icon,
          badgeCount: unreadAutomationRuns,
        },
        {
          text: 'Plugins',
          href: '/plugins',
          icon: 'ui_plugins',
        },
        {
          text: 'Memory',
          href: '/memory',
          icon: 'ui_book_open',
        },
        { text: 'Mobile', href: '/mobile', icon: AppleLogoIcon },
      ],
    },
    {
      title: 'Core Ledger',
      items: [
        { text: 'Overview', href: '/overview', icon: 'housing' },
        { text: 'Transactions', href: '/transactions', icon: 'fin_exchange' },
        { text: 'Accounts', href: '/accounts', icon: 'wallet_horizontal_unified_stroke' },
        { text: 'Categories', href: '/categories', icon: 'ui_categories' },
        { text: 'Budgeting', href: '/budgeting', icon: 'ui_budget_gauge' },
        { text: 'Goals', href: '/goals', icon: 'fin_savings_goal' },
        { text: 'Subscriptions', href: '/subscriptions', icon: 'subscriptions' },
        { text: 'Installments', href: '/installments', icon: 'fin_installment_steps' },
      ],
    },
  ]
}

function AccountUsageRemaining({ used, limit }: { used?: number; limit?: number }) {
  const remaining =
    used == null || !limit
      ? null
      : Math.max(0, Math.min(100, (1 - used / limit) * 100))
  return (
    <span className="sidebar-account-usage ml-auto shrink-0 text-muted-foreground">
      {remaining === null ? '—' : `${Math.round(remaining)}% left`}
    </span>
  )
}

function SidebarAccountMenu({
  collapsed,
  usageTokens,
  usageLimit,
  onNavigate,
  onOpenChange,
}: {
  collapsed: boolean
  usageTokens?: number
  usageLimit?: number
  onNavigate: () => void
  onOpenChange?: (open: boolean) => void
}) {
  const { me, logout, status } = useUserAuth()
  const navigate = useNavigate()
  const [avatarFailed, setAvatarFailed] = useState(false)
  const [accountMenuOpen, setAccountMenuOpen] = useState(false)
  const [accountSubmenu, setAccountSubmenu] = useState<'appearance' | 'help' | null>(null)
  const helpTrigger = useRef<HTMLButtonElement>(null)

  const handleAccountMenuOpenChange = (nextOpen: boolean) => {
    setAccountMenuOpen(nextOpen)
    if (!nextOpen) setAccountSubmenu(null)
    onOpenChange?.(nextOpen)
  }

  const avatarUrl = me?.avatarUrl?.trim() ?? ''

  useEffect(() => {
    setAvatarFailed(false)
  }, [avatarUrl])

  if (status === 'loading' || !me?.authenticated) return null

  const primary = (me.displayName?.trim() || me.username || 'Account').slice(0, 120)
  const initial = (me.displayName?.trim() || me.username || '?').slice(0, 1).toUpperCase()

  const avatarFrameClass =
    'relative flex size-8 shrink-0 items-center justify-center overflow-hidden rounded-full'

  const avatarBody =
    avatarUrl && !avatarFailed ? (
      <img
        src={avatarUrl}
        alt=""
        className="size-full object-cover"
        onError={() => setAvatarFailed(true)}
      />
    ) : (
      <span className="text-[12px] font-semibold text-secondary-text" aria-hidden>
        {initial}
      </span>
    )

  async function handleLogout() {
    setAccountMenuOpen(false)
    onOpenChange?.(false)
    await logout()
    onNavigate()
    navigate('/login')
  }

  const accountMenuItemClass =
    'sidebar-menu-typography -mx-2 flex h-[26px] w-[calc(100%+1rem)] items-center gap-1.5 rounded-[10px] px-2 text-left text-foreground transition-colors hover:bg-accent/90 focus-visible:bg-accent/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong'

  const accountMenuBody = (
    <div className="relative flex flex-col">
      <AppNavigationLink
        to={SETTINGS_PAGES.plan.href}
        className={accountMenuItemClass}
        onMouseEnter={() => setAccountSubmenu(null)}
        onClick={() => {
          handleAccountMenuOpenChange(false)
          onNavigate()
        }}
      >
        <NavigationIcon icon="ui_budget_gauge" weight="light" size={15} strokeWidth={1.6} aria-hidden />
        <span>
          Usage
          <sup className="ml-1 text-[9px] font-medium tracking-wide text-muted-foreground">
            BETA
          </sup>
        </span>
        <AccountUsageRemaining used={usageTokens} limit={usageLimit} />
      </AppNavigationLink>
      <AppearanceSettings
        open={accountSubmenu === 'appearance'}
        onOpenChange={(open) => setAccountSubmenu(open ? 'appearance' : null)}
      />
      <AppNavigationLink
        to={SETTINGS_PAGES.profile.href}
        aria-keyshortcuts="Meta+, Control+,"
        className={accountMenuItemClass}
        onMouseEnter={() => setAccountSubmenu(null)}
        onClick={() => {
          setAccountMenuOpen(false)
          onOpenChange?.(false)
          onNavigate()
        }}
      >
        <NavigationIcon icon="settings" weight="light" size={15} strokeWidth={1.6} aria-hidden />
        Settings
        <kbd className="ml-auto font-sans text-[11px] text-muted-foreground" aria-hidden>
          ⌘,
        </kbd>
      </AppNavigationLink>
      <VestrySelectionMenuSeparator className="my-1.5" />
      <VestrySelectionMenuNavRow
        ref={helpTrigger}
        label="Help"
        value=""
        className="sidebar-menu-typography h-[26px] gap-1.5"
        icon={<NavigationIcon icon="status_unknown" weight="light" classicIcon={HelpCircleIcon} size={15} strokeWidth={1.6} aria-hidden />}
        active={accountSubmenu === 'help'}
        onHover={() => setAccountSubmenu('help')}
        onSelect={() => setAccountSubmenu((current) => current === 'help' ? null : 'help')}
      />
      {accountSubmenu === 'help' && (
        <VestrySelectionMenuCascade
          anchorElement={helpTrigger.current}
          aria-label="Help options"
          className="w-[360px] max-w-[calc(100vw-24px)] pt-1"
          onKeyDown={(event) => {
            if (event.key === 'ArrowLeft' || event.key === 'Escape') {
              event.preventDefault()
              event.stopPropagation()
              setAccountSubmenu(null)
              helpTrigger.current?.focus()
            }
          }}
        >
          {[
            { label: 'Docs', icon: 'ui_book_open' as const, classicIcon: undefined, action: () => window.open('https://vestry-docs.vercel.app/docs', '_blank', 'noopener,noreferrer') },
            { label: 'Contact us', icon: 'social' as const, classicIcon: BubbleChatIcon, action: () => requestBetaFeedback('help_menu') },
            { label: 'Privacy policy', icon: 'insurance' as const, classicIcon: SecurityCheckIcon, action: () => window.open('https://vestry-docs.vercel.app/docs/privacy/privacy-policy', '_blank', 'noopener,noreferrer') },
          ].map(({ label, icon, classicIcon, action }) => (
            <VestrySelectionMenuOption
              key={label}
              className="sidebar-menu-typography h-[26px] gap-1.5"
              label={label}
              icon={<NavigationIcon icon={icon} weight="light" classicIcon={classicIcon} size={15} strokeWidth={1.6} aria-hidden />}
              selected={false}
              showCheck={false}
              onSelect={() => {
                handleAccountMenuOpenChange(false)
                action()
              }}
            />
          ))}
          <VestrySelectionMenuSeparator className="mb-0 mt-1.5" />
          <HelpWhatsNew onSelect={() => handleAccountMenuOpenChange(false)} />
        </VestrySelectionMenuCascade>
      )}
      <button
        type="button"
        className={accountMenuItemClass}
        onMouseEnter={() => setAccountSubmenu(null)}
        onClick={() => {
          void handleLogout()
        }}
      >
        <NavigationIcon icon="ui_log_out" weight="light" classicIcon={LogoutSquare01Icon} size={15} strokeWidth={1.6} className="w-4" aria-hidden />
        Log out
      </button>
    </div>
  )

  if (collapsed) {
    return (
      <Popover open={accountMenuOpen} onOpenChange={handleAccountMenuOpenChange}>
        <PopoverTrigger asChild>
          <button
            type="button"
            className={cn(
              avatarFrameClass,
              'size-7 outline-none focus-visible:ring-2 focus-visible:ring-subtle'
            )}
            aria-label={`Account menu (${primary})`}
          >
            {avatarBody}
          </button>
        </PopoverTrigger>
        <VestrySelectionMenuContent
          align="start"
          side="right"
          sideOffset={8}
          className="w-52 pt-1 pb-1"
        >
          {accountMenuBody}
        </VestrySelectionMenuContent>
      </Popover>
    )
  }

  return (
    <Popover open={accountMenuOpen} onOpenChange={handleAccountMenuOpenChange}>
      <PopoverTrigger asChild>
        <button
          type="button"
          title="Account menu"
          aria-label={`Account menu (${primary})`}
          className="ml-[3px] flex h-7 w-fit min-w-0 max-w-[calc(100%_-_4rem)] items-center gap-1.5 rounded-[10px] bg-transparent px-[5px] py-0 text-foreground outline-none ring-offset-shell transition-colors hover:bg-surface-pressed/40 focus-visible:ring-2 focus-visible:ring-subtle data-[state=open]:bg-surface-pressed/50"
        >
          <span className={cn(avatarFrameClass, 'size-5')}>{avatarBody}</span>
          <span className="min-w-0 flex-1 truncate text-left text-[14px] font-medium leading-5 tracking-normal">
            {primary}
          </span>
          <NavigationIcon
            icon={ArrowDown01Icon}
            size={12}
            strokeWidth={1.7}
            className="shrink-0 text-subtle"
            aria-hidden
          />
        </button>
      </PopoverTrigger>
      <VestrySelectionMenuContent
        align="start"
        side="bottom"
        sideOffset={6}
        className="w-[var(--radix-popover-trigger-width)] min-w-52 pt-1 pb-1"
      >
        {accountMenuBody}
      </VestrySelectionMenuContent>
    </Popover>
  )
}

function SidebarHeader({
  collapsed,
  usageTokens,
  usageLimit,
  onNavigate,
  onAddTransaction,
  marketData,
  marketLoading,
  onDialogOpenChange,
  onPopupOpenChange,
}: {
  collapsed: boolean
  usageTokens?: number
  usageLimit?: number
  onNavigate: () => void
  onAddTransaction: () => void
  marketData?: MarketDataResponse | null
  marketLoading: boolean
  onDialogOpenChange?: (open: boolean) => void
  onPopupOpenChange?: (open: boolean) => void
}) {
  if (collapsed) {
    return (
      <div className="flex shrink-0 flex-col items-center gap-1 px-4 pt-3">
        <SidebarAccountMenu collapsed usageTokens={usageTokens} usageLimit={usageLimit} onNavigate={onNavigate} onOpenChange={onPopupOpenChange} />
        <AppGlobalSearch
          collapsed
          triggerAppearance="icon"
          marketData={marketData}
          marketLoading={marketLoading}
          onDialogOpenChange={onDialogOpenChange}
        />
        <button
          type="button"
          aria-label="Add transaction"
          onClick={() => {
            onNavigate()
            onAddTransaction()
          }}
          className="electron-no-drag flex size-7 items-center justify-center rounded-[10px] border border-border-soft bg-card text-muted-foreground shadow-control outline-none transition-colors hover:bg-surface-soft hover:text-foreground focus-visible:ring-2 focus-visible:ring-border-strong"
        >
          <NavigationIcon icon={AddMoneyCircleIcon} size={15} strokeWidth={1.8} aria-hidden />
        </button>
      </div>
    )
  }

  return (
    <div
      data-sidebar-account-header
      className="electron-no-drag flex h-10 shrink-0 items-center gap-1 px-2 pt-1"
    >
      <SidebarAccountMenu
        collapsed={false}
        usageTokens={usageTokens} usageLimit={usageLimit}
        onNavigate={onNavigate}
        onOpenChange={onPopupOpenChange}
      />
      <div className="ml-auto flex shrink-0 items-center gap-1">
        <AppGlobalSearch
          triggerAppearance="icon"
          marketData={marketData}
          marketLoading={marketLoading}
          onDialogOpenChange={onDialogOpenChange}
        />
        <button
          type="button"
          aria-label="Add transaction"
          onClick={() => {
            onNavigate()
            onAddTransaction()
          }}
          className="electron-no-drag flex size-7 shrink-0 items-center justify-center rounded-[10px] border border-border-soft bg-card text-muted-foreground shadow-control outline-none transition-colors hover:bg-surface-soft hover:text-foreground focus-visible:ring-2 focus-visible:ring-border-strong"
        >
          <NavigationIcon icon={AddMoneyCircleIcon} size={15} strokeWidth={1.8} aria-hidden />
        </button>
      </div>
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
            active ? 'bg-surface-pressed/80' : 'bg-muted/80'
          )}
        >
          <NavigationIcon icon={icon} weight="light" size={13} strokeWidth={1.8} className={className} />
        </span>
      </span>
    )
  }

  return (
    <span className="flex size-4 shrink-0 items-center justify-center" aria-hidden>
      <NavigationIcon icon={icon} weight="light" size={15} strokeWidth={1.6} className={className} />
    </span>
  )
}

function getMenuItemPath(item: MenuItem) {
  return item.href.split('?')[0]
}

function handleSidebarItemClick({
  event,
  item,
  onNavigate,
}: {
  event: MouseEvent<HTMLAnchorElement>
  item: MenuItem
  onNavigate: () => void
}) {
  if (item.comingSoon) {
    event.preventDefault()
    return
  }
  onNavigate()
}

function SidebarNavSections({
  pathname,
  onNavigate,
  sections,
  collapsed = false,
  currentSessionId = '',
  selectedPath,
  ledgerCollapsed = false,
  onLedgerToggle,
  className,
}: {
  pathname: string
  onNavigate: () => void
  sections: SidebarSection[]
  collapsed?: boolean
  currentSessionId?: string
  selectedPath?: string | null
  ledgerCollapsed?: boolean
  onLedgerToggle?: () => void
  className?: string
}) {
  const activePath = selectedPath === undefined
    ? resolveSidebarDestination(pathname, sections.flatMap((section) => section.items), currentSessionId)
    : selectedPath
  return (
    <div
      className={cn(
        'flex min-h-0 max-h-[55vh] shrink-0 flex-col gap-3 overflow-y-auto scrollbar-hide pb-1 pt-3',
        collapsed ? 'px-4' : 'px-2',
        className
      )}
    >
      {sections.map((section, sectionIndex) => (
        <div
          key={section.title ?? `sidebar-block-${sectionIndex}-${section.items[0]?.href}`}
          className="w-full"
        >
          {section.title ? (
            <div
              className={cn(
                'mb-1 flex h-7 items-center px-2.5',
                collapsed && 'w-9 justify-center px-0'
              )}
            >
              {collapsed ? (
                <span className="block h-px w-4 rounded-full bg-surface-strong/80" aria-hidden />
              ) : (
                <button
                  type="button"
                  className="sidebar-section-title sidebar-section-toggle flex h-full w-full items-center gap-1.5 rounded-lg text-left outline-none focus-visible:ring-2 focus-visible:ring-subtle"
                  aria-label={`${ledgerCollapsed ? 'Expand' : 'Collapse'} ${section.title}`}
                  aria-expanded={!ledgerCollapsed}
                  aria-controls="app-sidebar-ledger-links"
                  onClick={onLedgerToggle}
                >
                  <h3 className="min-w-0 flex-1 truncate">{section.title}</h3>
                  <NavigationIcon
                    icon={ArrowDown01Icon}
                    size={12}
                    strokeWidth={1.8}
                    className="sidebar-section-chevron shrink-0"
                    aria-hidden
                  />
                </button>
              )}
            </div>
          ) : null}
          <SidebarDisclosure
            id={section.title && !collapsed ? 'app-sidebar-ledger-links' : undefined}
            open={!section.title || collapsed || !ledgerCollapsed}
          >
            <ul className="flex flex-col gap-px">
              {section.items.map((item) => {
                const isActive = activePath === getMenuItemPath(item)
                return (
                  <li key={item.href} className="relative h-[30px]">
                    <AppNavigationLink
                      to={item.href}
                      title={collapsed ? item.text : undefined}
                      aria-label={collapsed ? item.text : undefined}
                      aria-current={isActive ? 'page' : undefined}
                      data-sidebar-destination
                      aria-disabled={item.comingSoon || undefined}
                      className={cn(
                        'sidebar-row group flex select-none items-center gap-2 py-1',
                        !collapsed && 'px-2.5',
                        collapsed && 'absolute -left-0.5 size-8 justify-center gap-0 px-0 py-0',
                        item.comingSoon && 'cursor-not-allowed opacity-40 hover:bg-transparent'
                      )}
                      onClick={(e) => {
                        handleSidebarItemClick({
                          event: e,
                          item,
                          onNavigate,
                        })
                      }}
                    >
                      <NavIcon
                        icon={item.icon}
                        badge={item.iconBadge}
                        active={isActive}
                        className="text-inherit"
                      />
                      {!collapsed ? <SidebarTitle>{item.text}</SidebarTitle> : null}
                      {!collapsed && item.badgeCount ? (
                        <span
                          className={cn(
                            'inline-flex h-5 items-center justify-center rounded-full text-center text-[10px] font-medium leading-none tabular-nums',
                            item.badgeTone === 'blue' ? 'bg-[#0047ab]/10 text-[#0047ab] dark:bg-[#668fff]/12 dark:text-[#668fff]' : 'bg-surface-pressed text-strong',
                            item.badgeCount < 10 ? 'w-5' : 'min-w-5 px-1.5'
                          )}
                        >
                          {item.badgeCount > 99 ? '99+' : item.badgeCount}
                        </span>
                      ) : null}
                    </AppNavigationLink>
                  </li>
                )
              })}
            </ul>
          </SidebarDisclosure>
        </div>
      ))}
    </div>
  )
}

type AppSidebarContentProps = {
  usageTokens?: number
  usageLimit?: number
  activeSessionId: string
  chatDateFilter: ChatSessionDateFilter
  chatGroupMode: ChatSessionGroupMode
  chatListCollapsed: boolean
  chatTagFilter: string
  ledgerCollapsed: boolean
  onLedgerToggle: () => void
  marketData?: MarketDataResponse | null
  marketLoading: boolean
  onAddTransaction: () => void
  onAutomationSelect: (automationId: string) => void
  onDateFilterChange: (value: ChatSessionDateFilter) => void
  onGroupModeChange: (value: ChatSessionGroupMode) => void
  onNavigate: () => void
  onNewSession: () => void
  onSessionDeleted: (sessionId: string) => void
  onSessionSelect: (sessionId: string) => void | Promise<void>
  onSessionTitleChange: (sessionId: string, title: string) => void
  onTagFilterChange: (value: string) => void
  pathname: string
  refreshTrigger: number
  sections: SidebarSection[]
  setChatListCollapsed: (value: boolean | ((current: boolean) => boolean)) => void
  userId: string
}

function AppSidebarContent({
  usageTokens,
  usageLimit,
  activeSessionId,
  chatDateFilter,
  chatGroupMode,
  chatListCollapsed,
  chatTagFilter,
  ledgerCollapsed,
  onLedgerToggle,
  marketData,
  marketLoading,
  onAddTransaction,
  onAutomationSelect,
  onBlockingDialogOpenChange,
  onDateFilterChange,
  onGroupModeChange,
  onNavigate,
  onNewSession,
  onPopupOpenChange,
  onSessionDeleted,
  onSessionSelect,
  onSessionTitleChange,
  onTagFilterChange,
  pathname,
  refreshTrigger,
  sections,
  setChatListCollapsed,
  userId,
}: AppSidebarContentProps & {
  onBlockingDialogOpenChange?: (open: boolean) => void
  onPopupOpenChange?: (open: boolean) => void
}) {
  const favoriteAccounts = useSidebarFavoriteAccounts(userId)
  const selectedPath = resolveSidebarDestination(pathname, [
    ...sections.flatMap((section) => section.items),
    ...favoriteAccounts.favorites.map((account) => ({ href: `/accounts/${account.id}` })),
  ], activeSessionId)
  const chatListHeader = (
    <div className="flex h-7 shrink-0 items-center gap-1 px-1.5" data-chat-list-header>
      <button
        type="button"
        className="flex min-w-0 flex-1 items-center gap-1.5 rounded-[8px] px-1 py-1 text-left outline-none transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-subtle"
        aria-label={chatListCollapsed ? 'Expand chats' : 'Collapse chats'}
        aria-controls="app-sidebar-chat-list"
        aria-expanded={!chatListCollapsed}
        onClick={() => setChatListCollapsed((collapsed) => !collapsed)}
      >
        <h3 className="sidebar-section-title overflow-hidden whitespace-nowrap">Recents</h3>
        <NavigationIcon
          icon={ArrowDown01Icon}
          size={12}
          strokeWidth={1.8}
          className={cn(
            'shrink-0 text-subtle opacity-0 transition-[transform,opacity] duration-150 group-hover/chat-list:opacity-100 group-focus-within/chat-list:opacity-100',
            chatListCollapsed && '-rotate-90 opacity-100'
          )}
          aria-hidden
        />
      </button>
      <ChatListControlsPopover
        groupMode={chatGroupMode}
        dateFilter={chatDateFilter}
        tagFilter={chatTagFilter}
        onGroupModeChange={onGroupModeChange}
        onDateFilterChange={onDateFilterChange}
        onTagFilterChange={onTagFilterChange}
        onOpenChange={onPopupOpenChange}
      />
      <button
        type="button"
        aria-label="Start new chat session"
        className="flex size-6 shrink-0 items-center justify-center bg-transparent text-muted-foreground opacity-0 outline-none transition-[color,opacity] hover:text-foreground focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-subtle group-hover/chat-list:opacity-100 group-focus-within/chat-list:opacity-100"
        onClick={onNewSession}
      >
        <NavigationIcon icon="pencil" size={15} strokeWidth={1.6} aria-hidden />
      </button>
    </div>
  )

  return (
    <SidebarDestinationContext.Provider value={selectedPath}>
      <div
        className="vestry-sidebar relative flex h-full min-h-0 w-full min-w-0 flex-col pb-1"
        onKeyDown={handleSidebarNavigationKey}
      >
        <SidebarHeader
          collapsed={false}
          usageTokens={usageTokens} usageLimit={usageLimit}
          onNavigate={onNavigate}
          onAddTransaction={onAddTransaction}
          marketData={marketData}
          marketLoading={marketLoading}
          onDialogOpenChange={onBlockingDialogOpenChange}
          onPopupOpenChange={onPopupOpenChange}
        />
        <SidebarNavSections
          pathname={pathname}
          onNavigate={onNavigate}
          sections={sections}
          collapsed={false}
          currentSessionId={activeSessionId}
          selectedPath={selectedPath}
          ledgerCollapsed={ledgerCollapsed}
          onLedgerToggle={onLedgerToggle}
          className="pt-2"
        />
        <FavoriteAccountsList state={favoriteAccounts} userId={userId} selectedPath={selectedPath} onNavigate={onNavigate} />
        <div className="group/chat-list flex min-h-0 flex-1 flex-col px-2">
          <StableChatSessionSidebar
            variant="embedded"
            groupMode={chatGroupMode}
            dateFilter={chatDateFilter}
            tagFilter={chatTagFilter}
            currentSessionId={activeSessionId}
            refreshTrigger={refreshTrigger}
            ordinaryListCollapsed={chatListCollapsed}
            ordinaryHeader={chatListHeader}
            preferenceScope={userId}
            onPopupOpenChange={onPopupOpenChange}
            onSessionSelect={onSessionSelect}
            onNewSession={onNewSession}
            onSessionDeleted={onSessionDeleted}
            onSessionArchived={onSessionDeleted}
            onAutomationSelect={onAutomationSelect}
            onSessionTitleChange={onSessionTitleChange}
          />
        </div>
        {userId ? (
          <GettingStartedChecklist
            key={userId}
            userId={userId}
            className="absolute inset-x-2 bottom-2 z-[120] w-auto"
          />
        ) : null}
      </div>
    </SidebarDestinationContext.Provider>
  )
}

type DesktopSidebarPeekApi = {
  close: () => void
  setTriggerHovered: (hovered: boolean) => void
}

function DesktopSidebarPeek({
  apiRef,
  contentProps,
  children,
  getCurrentSize,
  onResizeEnd,
  onResizingChange,
  postCollapseGuardRef,
  setSize,
}: {
  apiRef: MutableRefObject<DesktopSidebarPeekApi | null>
  contentProps: AppSidebarContentProps
  children?: ReactNode
  getCurrentSize: () => number
  onResizeEnd: (size: number) => void
  onResizingChange: (resizing: boolean) => void
  postCollapseGuardRef: MutableRefObject<boolean>
  setSize: (size: number) => void
}) {
  const [open, setOpen] = useState(false)
  const [portalActive, setPortalActive] = useState(false)
  const openRef = useRef(false)
  const pointerXRef = useRef<number | null>(null)
  const triggerHoveredRef = useRef(false)
  const triggerIntentRef = useRef(false)
  const popupOpenRef = useRef(false)
  const blockingDialogOpenRef = useRef(false)
  const resizingRef = useRef(false)
  const intentTimerRef = useRef<number | null>(null)
  const shouldReduceMotion = usePrefersReducedMotion()

  const updateOpenState = useCallback(() => {
    const pointerX = pointerXRef.current
    const atEdge = pointerX != null && pointerX >= 0 && pointerX <= SIDEBAR_PEEK_EDGE_PX
    const insidePanel = pointerX != null && pointerX >= 0 && pointerX <= getCurrentSize()

    const nextOpen = blockingDialogOpenRef.current
      ? false
      : openRef.current
        ? insidePanel || popupOpenRef.current || triggerIntentRef.current || resizingRef.current
        : !postCollapseGuardRef.current && (atEdge || triggerIntentRef.current)

    if (nextOpen === openRef.current) return
    openRef.current = nextOpen
    setOpen(nextOpen)
  }, [getCurrentSize, postCollapseGuardRef])

  const clearIntentTimer = useCallback(() => {
    if (intentTimerRef.current == null) return
    window.clearTimeout(intentTimerRef.current)
    intentTimerRef.current = null
  }, [])

  const setTriggerHovered = useCallback(
    (hovered: boolean) => {
      triggerHoveredRef.current = hovered
      clearIntentTimer()
      if (!hovered || openRef.current || postCollapseGuardRef.current) {
        triggerIntentRef.current = false
        updateOpenState()
        return
      }
      intentTimerRef.current = window.setTimeout(() => {
        intentTimerRef.current = null
        if (!triggerHoveredRef.current || blockingDialogOpenRef.current) return
        triggerIntentRef.current = true
        updateOpenState()
      }, SIDEBAR_PEEK_INTENT_MS)
    },
    [clearIntentTimer, postCollapseGuardRef, updateOpenState]
  )

  const close = useCallback(() => {
    clearIntentTimer()
    triggerIntentRef.current = false
    openRef.current = false
    setOpen(false)
  }, [clearIntentTimer])

  const handleBlockingDialogOpenChange = useCallback(
    (nextOpen: boolean) => {
      blockingDialogOpenRef.current = nextOpen
      setPortalActive(nextOpen)
      if (nextOpen) close()
      else updateOpenState()
    },
    [close, updateOpenState]
  )

  const handlePopupOpenChange = useCallback(
    (nextOpen: boolean) => {
      popupOpenRef.current = nextOpen
      setPortalActive(nextOpen)
      updateOpenState()
    },
    [updateOpenState]
  )

  const handleResizingChange = useCallback(
    (resizing: boolean) => {
      resizingRef.current = resizing
      onResizingChange(resizing)
      updateOpenState()
    },
    [onResizingChange, updateOpenState]
  )

  useEffect(() => {
    apiRef.current = { close, setTriggerHovered }
    return () => {
      apiRef.current = null
    }
  }, [apiRef, close, setTriggerHovered])

  useEffect(() => {
    const handlePointerMove = (event: globalThis.PointerEvent) => {
      pointerXRef.current = event.clientX
      if (postCollapseGuardRef.current) {
        const target = event.target
        const stillOnTrigger =
          target instanceof Element && target.closest('[data-app-shell-sidebar-trigger]') != null
        if (!stillOnTrigger) postCollapseGuardRef.current = false
      }
      updateOpenState()
    }
    window.addEventListener('pointermove', handlePointerMove, { capture: true, passive: true })
    return () => window.removeEventListener('pointermove', handlePointerMove, { capture: true })
  }, [postCollapseGuardRef, updateOpenState])

  useEffect(() => {
    if (!open) return
    const handleKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') close()
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [close, open])

  useEffect(() => () => clearIntentTimer(), [clearIntentTimer])

  return (
    <>
      <div
        aria-hidden
        data-app-sidebar-peek-trigger
        className="pointer-events-none fixed inset-y-0 left-0 hidden md:block"
        style={{ width: SIDEBAR_PEEK_EDGE_PX }}
      />
      <motion.div
        data-app-sidebar-peek-layer
        aria-hidden={!open}
        inert={open ? undefined : true}
        data-app-sidebar-peek-portal-active={portalActive || undefined}
        className={cn(
          'electron-no-drag fixed inset-y-0 left-0 hidden min-h-0 md:block',
          open && !portalActive ? 'z-[250]' : 'z-[40]',
          open ? 'pointer-events-auto' : 'pointer-events-none',
          resizingRef.current && 'cursor-col-resize'
        )}
        style={{ width: 'var(--app-sidebar-width)' }}
        initial={false}
        animate={{ opacity: open ? 1 : 0, x: open || shouldReduceMotion ? 0 : -8 }}
        transition={shouldReduceMotion ? { duration: 0 } : SIDEBAR_SPRING}
      >
        <aside
          data-app-sidebar-peek
          aria-label="Navigation"
          aria-hidden={!open}
          className="flex h-full min-h-0 flex-col overflow-hidden rounded-lg bg-shell shadow-[0.5px_0_0_0_rgb(var(--surface-edge-rgb)/0.08),0_20px_25px_-5px_rgba(0,0,0,calc(0.10*var(--shadow-strength))),0_8px_10px_-6px_rgba(0,0,0,calc(0.10*var(--shadow-strength)))]"
        >
          <motion.div
            className="electron-titlebar-h shrink-0"
            initial={false}
            animate={{ x: open || shouldReduceMotion ? 0 : 8 }}
            transition={shouldReduceMotion ? { duration: 0 } : SIDEBAR_SPRING}
          />
          <div className="min-h-0 flex-1 overflow-hidden">
            {children ?? (
              <AppSidebarContent
                {...contentProps}
                onBlockingDialogOpenChange={handleBlockingDialogOpenChange}
                onPopupOpenChange={handlePopupOpenChange}
              />
            )}
          </div>
        </aside>
        <AppSidebarResizeHandle
          defaultSize={SIDEBAR_DEFAULT_WIDTH}
          getCurrentSize={getCurrentSize}
          setSize={setSize}
          onResizeEnd={onResizeEnd}
          onResizingChange={handleResizingChange}
        />
      </motion.div>
    </>
  )
}

// Temporary presentation switch; keep the original announcement available for rollback.
const USE_SIRI_WELCOME = true

export function AppLayout({ marketData, marketLoading = false }: AppLayoutProps) {
  const { me } = useUserAuth()
  const accountUsage = useAccountUsage()
  const userId = me?.id ?? ''
  const [dismissedWelcomeUserId, setDismissedWelcomeUserId] = useState<string | null>(null)
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [dockedSidebarContentMounted, setDockedSidebarContentMounted] = useState(true)
  const [sidebarWidth, setSidebarWidth] = useState(readStoredSidebarWidth)
  const [sidebarResizing, setSidebarResizing] = useState(false)
  const [chatSessionApi, setChatSessionApi] = useState<ChatSessionPanelApi | null>(null)
  const [sidebarPreferences, updateSidebarPreferences] = useSidebarPreferences(userId)
  const {
    groupMode: chatGroupMode,
    dateFilter: chatDateFilter,
    tagFilter: chatTagFilter,
    chatsCollapsed: chatListCollapsed,
    ledgerCollapsed,
  } = sidebarPreferences
  const setChatListCollapsed = useCallback(
    (value: boolean | ((current: boolean) => boolean)) =>
      updateSidebarPreferences((current) => ({
        chatsCollapsed: typeof value === 'function' ? value(current.chatsCollapsed) : value,
      })),
    [updateSidebarPreferences]
  )
  const [createTransactionOpen, setCreateTransactionOpen] = useState(false)
  /** Live width during drag — updated without React so Outlet does not re-render. */
  const liveSidebarWidthRef = useRef(sidebarWidth)
  const appliedSidebarWidthRef = useRef(sidebarWidth)
  const appShellRef = useRef<HTMLDivElement | null>(null)
  const sidebarPeekApiRef = useRef<DesktopSidebarPeekApi | null>(null)
  const sidebarPostCollapseGuardRef = useRef(false)
  const sidebarAutomaticRef = useRef(true)
  const sidebarCompactRef = useRef<boolean | null>(null)
  const location = useLocation()
  const navigate = useNavigate()
  const workspaceTabs = useWorkspaceTabs(chatSessionApi?.sessionId)
  const isDesktopShell =
    isLocalAppMode() || (typeof window !== 'undefined' && Boolean(window.vestryDesktop))
  const shouldReduceMotion = usePrefersReducedMotion()
  const showFirstEntryWelcome = Boolean(
    userId && dismissedWelcomeUserId !== userId && !hasSeenFirstEntryWelcome(userId)
  )
  const titlebarGeometry = useElectronTitlebarGeometry(isDesktopShell)
  const preferredSidebarWidthMotion = useMotionValue(sidebarWidth)
  const dockedSidebarVisibility = useMotionValue(sidebarCollapsed ? 0 : 1)
  const dockedSidebarAnimatedWidth = useTransform(
    [preferredSidebarWidthMotion, dockedSidebarVisibility],
    ([preferredWidth, visibility]) => Number(preferredWidth) * Number(visibility)
  )
  const mainColumnPaddingLeft = useTransform(
    dockedSidebarVisibility,
    [0, 1],
    [DESKTOP_SHELL_GUTTER_PX, 0]
  )
  const toolbarPaddingLeft = useTransform(
    dockedSidebarVisibility,
    [0, 1],
    [titlebarGeometry.toolbarClearPx, 0]
  )
  const titlebarLeftChromeWidth = useTransform(
    [preferredSidebarWidthMotion, dockedSidebarVisibility],
    ([preferredWidth, visibility]) =>
      titlebarGeometry.toolbarClearPx +
      (Number(preferredWidth) - titlebarGeometry.toolbarClearPx) * Number(visibility)
  )
  const notificationCount = useNotificationCount()
  const unreadNotifications = notificationCount.data ?? 0
  const unreadAutomationRunCountQuery = useUnreadAutomationRunCount()
  const categoriesQuery = useCategories()
  const unreadAutomationRunCount = unreadAutomationRunCountQuery.data?.count ?? 0
  const sidebarSections = useMemo(
    () =>
      buildSidebarSections({
        unreadAutomationRuns: unreadAutomationRunCount,
        unreadNotifications,
      }),
    [unreadAutomationRunCount, unreadNotifications]
  )

  const toggleMobileMenu = useCallback(() => {
    setMobileMenuOpen((prev) => !prev)
  }, [])

  const closeMobileMenu = useCallback(() => {
    setMobileMenuOpen(false)
  }, [])

  const handlePrimaryNavigate = useCallback(() => {
    setMobileMenuOpen(false)
  }, [])

  const handleAddTransaction = useCallback(() => {
    setMobileMenuOpen(false)
    sidebarPeekApiRef.current?.close()
    setCreateTransactionOpen(true)
  }, [])

  const handleFirstEntryWelcomeDismissed = useCallback(() => {
    if (!userId) return
    markFirstEntryWelcomeSeen(userId)
    setDismissedWelcomeUserId(userId)
  }, [userId])

  const handleFallbackChatNavigate = useCallback(
    (to: string) => {
      navigate(to)
    },
    [navigate]
  )

  const handleSidebarAutomationSelect = useCallback(
    (automationId: string) => {
      handleFallbackChatNavigate(`/automations/${automationId}`)
    },
    [handleFallbackChatNavigate]
  )

  const handleSidebarSessionSelect = useCallback(
    (sessionId: string) => {
      setMobileMenuOpen(false)
      navigate(workspaceChatHref(sessionId))
    },
    [navigate]
  )

  const handleSidebarNewSession = useCallback(() => {
    setMobileMenuOpen(false)
    navigate(workspaceChatHref(crypto.randomUUID(), true))
  }, [navigate])

  const handleSidebarSessionDeleted = useCallback(
    (sessionId: string) => {
      chatSessionApi?.onSessionDeleted?.(sessionId)
    },
    [chatSessionApi]
  )

  // Close sheet on navigation (Biome’s deps rule misfires here: we intentionally key off pathname).
  // biome-ignore lint/correctness/useExhaustiveDependencies: sync drawer with route changes
  useEffect(() => {
    setMobileMenuOpen(false)
  }, [location.pathname])

  const layoutOutletContext = useMemo<AppLayoutChatOutletContext>(
    () => ({
      marketData,
      marketLoading,
      setChatSessionApi,
    }),
    [marketData, marketLoading]
  )

  const activeSidebarSessionId =
    location.pathname === '/chat' ? (chatSessionApi?.sessionId ?? '') : ''

  const toggleSidebarCollapsed = useCallback(() => {
    sidebarPeekApiRef.current?.close()
    sidebarAutomaticRef.current = false
    setSidebarCollapsed((collapsed) => {
      sidebarPostCollapseGuardRef.current = !collapsed
      return !collapsed
    })
  }, [])

  useEffect(() => {
    liveSidebarWidthRef.current = sidebarWidth
    appliedSidebarWidthRef.current = sidebarWidth
    preferredSidebarWidthMotion.set(sidebarWidth)
  }, [preferredSidebarWidthMotion, sidebarWidth])

  const applyPreferredSidebarWidth = useCallback((width: number) => {
    liveSidebarWidthRef.current = width
    if (appliedSidebarWidthRef.current === width) return
    appliedSidebarWidthRef.current = width
    appShellRef.current?.style.setProperty('--app-sidebar-width', `${width}px`)
  }, [])

  const getSidebarShellWidth = useCallback(() => {
    const measured = appShellRef.current?.getBoundingClientRect().width ?? 0
    return measured > 0 ? measured : window.innerWidth
  }, [])

  const setLiveDockedSidebarSize = useCallback(
    (size: number) => {
      const open = size >= SIDEBAR_COLLAPSE_THRESHOLD
      setSidebarCollapsed(!open)
      if (!open) return
      const width = clampSidebarWidth(size, getSidebarShellWidth())
      applyPreferredSidebarWidth(width)
      preferredSidebarWidthMotion.set(width)
    },
    [applyPreferredSidebarWidth, getSidebarShellWidth, preferredSidebarWidthMotion]
  )

  const setLiveFloatingSidebarSize = useCallback(
    (size: number) => {
      applyPreferredSidebarWidth(clampSidebarWidth(size, getSidebarShellWidth()))
    },
    [applyPreferredSidebarWidth, getSidebarShellWidth]
  )

  const commitSidebarSize = useCallback(
    (size: number) => {
      if (size < SIDEBAR_COLLAPSE_THRESHOLD) return
      const width = clampSidebarWidth(size, getSidebarShellWidth())
      applyPreferredSidebarWidth(width)
      setSidebarWidth(width)
      try {
        window.localStorage.setItem(SIDEBAR_WIDTH_STORAGE_KEY, String(width))
      } catch {
        /* Persistence is non-critical UI state. */
      }
    },
    [applyPreferredSidebarWidth, getSidebarShellWidth]
  )

  const handleSidebarResizingChange = useCallback((resizing: boolean) => {
    setAppSidebarResizing(resizing)
    setSidebarResizing(resizing)
  }, [])

  useEffect(() => () => setAppSidebarResizing(false), [])

  useEffect(() => {
    const visibility = sidebarCollapsed ? 0 : 1
    if (!sidebarCollapsed) setDockedSidebarContentMounted(true)
    if (shouldReduceMotion) {
      dockedSidebarVisibility.set(visibility)
      setDockedSidebarContentMounted(!sidebarCollapsed)
      return
    }
    const controls = animate(dockedSidebarVisibility, visibility, {
      type: 'spring', stiffness: 420, damping: 38, mass: 1,
    })
    if (sidebarCollapsed) {
      void controls.then(() => {
        if (dockedSidebarVisibility.get() <= 0.001) setDockedSidebarContentMounted(false)
      })
    }
    return () => controls.stop()
  }, [dockedSidebarVisibility, shouldReduceMotion, sidebarCollapsed])

  useEffect(() => {
    if (!isDesktopShell) return
    const shell = appShellRef.current
    if (!shell) return

    const syncWidth = (width: number) => {
      if (!(width > 0)) return
      const compact = width <= SIDEBAR_AUTO_COLLAPSE_WIDTH
      if (sidebarCompactRef.current === compact) return
      sidebarCompactRef.current = compact
      if (!sidebarAutomaticRef.current) return
      sidebarPostCollapseGuardRef.current = false
      sidebarPeekApiRef.current?.close()
      setSidebarCollapsed(compact)
    }

    const initialWidth = shell.getBoundingClientRect().width || window.innerWidth
    syncWidth(initialWidth)

    if (typeof ResizeObserver === 'undefined') {
      const handleWindowResize = () =>
        syncWidth(shell.getBoundingClientRect().width || window.innerWidth)
      window.addEventListener('resize', handleWindowResize)
      return () => window.removeEventListener('resize', handleWindowResize)
    }

    const observer = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width ?? shell.getBoundingClientRect().width
      syncWidth(width)
    })
    observer.observe(shell)
    return () => observer.disconnect()
  }, [isDesktopShell])

  // Prefer the live ref while dragging so incidental shell re-renders do not
  // snap width back to the pre-drag React state.
  const appShellStyle = {
    '--app-sidebar-width': `${sidebarResizing ? liveSidebarWidthRef.current : sidebarWidth}px`,
  } as CSSProperties

  const mainColumnStyle = isDesktopShell ? { paddingLeft: mainColumnPaddingLeft } : undefined
  const toolbarRowStyle = isDesktopShell ? { paddingLeft: toolbarPaddingLeft } : undefined

  const settingsSidebar = isSettingsPath(location.pathname) ? (
    <SettingsSidebar
      compact={!isDesktopShell && sidebarCollapsed}
      onNavigate={handlePrimaryNavigate}
      returnLocation={workspaceTabs.tabs.find((tab) => tab.id === workspaceTabs.activeTabId)?.lastAppLocation}
    />
  ) : null

  const sidebarContentProps: AppSidebarContentProps = {
    usageTokens: accountUsage.data?.total_tokens,
    usageLimit: accountUsage.data?.monthly_token_limit,
    activeSessionId: activeSidebarSessionId,
    chatDateFilter,
    chatGroupMode,
    chatListCollapsed,
    chatTagFilter,
    ledgerCollapsed,
    onLedgerToggle: () =>
      updateSidebarPreferences((current) => ({ ledgerCollapsed: !current.ledgerCollapsed })),
    marketData,
    marketLoading,
    onAddTransaction: handleAddTransaction,
    onAutomationSelect: handleSidebarAutomationSelect,
    onDateFilterChange: (dateFilter) => updateSidebarPreferences({ dateFilter }),
    onGroupModeChange: (groupMode) => updateSidebarPreferences({ groupMode }),
    onNavigate: handlePrimaryNavigate,
    onNewSession: handleSidebarNewSession,
    onSessionDeleted: handleSidebarSessionDeleted,
    onSessionSelect: handleSidebarSessionSelect,
    onSessionTitleChange: workspaceTabs.titleChatSession,
    onTagFilterChange: (tagFilter) => updateSidebarPreferences({ tagFilter }),
    pathname: location.pathname,
    refreshTrigger: chatSessionApi?.sessionRefreshTrigger ?? 0,
    sections: sidebarSections,
    setChatListCollapsed,
    userId: me?.id ?? '',
  }

  return (
    <div
      ref={appShellRef}
      data-app-shell
      style={appShellStyle}
      className="relative flex h-screen w-full overflow-hidden bg-shell text-foreground font-sans"
    >
      {isDesktopShell ? (
        /* Native drag regions must not overlap controls at all: Electron's
           titlebar hit test runs before ordinary DOM stacking. The three drag
           surfaces below cover only the unoccupied pixels around the toggle
           and navigation controls. */
        <motion.div
          className="electron-titlebar-h pointer-events-none absolute top-0 left-0 z-[400] hidden md:block"
          style={{ width: titlebarLeftChromeWidth }}
        >
          <div
            aria-hidden
            className="electron-drag-region pointer-events-auto absolute inset-y-0 left-0"
            data-electron-titlebar-drag-surface
            data-electron-titlebar-left-drag-surface="leading"
            style={{ width: titlebarGeometry.toggleLeftPx }}
          />
          <div
            aria-hidden
            className="electron-drag-region pointer-events-auto absolute inset-y-0"
            data-electron-titlebar-drag-surface
            data-electron-titlebar-left-drag-surface="between-controls"
            style={{
              left: titlebarGeometry.toggleLeftPx + TITLEBAR_TOGGLE_WIDTH_PX,
              width:
                titlebarGeometry.navigationLeftPx -
                titlebarGeometry.toggleLeftPx -
                TITLEBAR_TOGGLE_WIDTH_PX,
            }}
          />
          <div
            aria-hidden
            className="electron-drag-region pointer-events-auto absolute inset-y-0 right-0"
            data-electron-titlebar-drag-surface
            data-electron-titlebar-left-drag-surface="trailing"
            style={{
              left: titlebarGeometry.navigationLeftPx + TITLEBAR_NAVIGATION_WIDTH_PX,
              minWidth: TITLEBAR_TRAILING_GAP_PX,
            }}
          />
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-expanded={!sidebarCollapsed}
            data-app-shell-sidebar-trigger
            style={{ left: titlebarGeometry.toggleLeftPx }}
            onClick={toggleSidebarCollapsed}
            onPointerEnter={() => {
              if (sidebarCollapsed) sidebarPeekApiRef.current?.setTriggerHovered(true)
            }}
            onPointerLeave={() => {
              if (sidebarCollapsed) sidebarPeekApiRef.current?.setTriggerHovered(false)
            }}
            className="electron-no-drag electron-titlebar-control-pos electron-titlebar-toggle-pos pointer-events-auto absolute z-[1] size-8 rounded-[9px] supports-[corner-shape:squircle]:rounded-[calc(9px*1.8)] bg-transparent text-muted-foreground hover:bg-surface-pressed/50 hover:text-foreground aria-expanded:bg-transparent aria-expanded:text-muted-foreground"
          >
            <NavigationIcon
              icon={sidebarCollapsed ? 'ui_sidebar_expand' : 'ui_sidebar_collapse'}
              size={16}
              strokeWidth={1.6}
            />
          </Button>
          <div
            className="electron-titlebar-control-pos pointer-events-auto absolute z-[1]"
            style={{ left: titlebarGeometry.navigationLeftPx }}
          >
            <DesktopNavigationControls />
          </div>
        </motion.div>
      ) : null}
      {isDesktopShell && sidebarCollapsed && !dockedSidebarContentMounted ? (
        <DesktopSidebarPeek
          apiRef={sidebarPeekApiRef}
          contentProps={sidebarContentProps}
          getCurrentSize={() => liveSidebarWidthRef.current}
          setSize={setLiveFloatingSidebarSize}
          onResizeEnd={commitSidebarSize}
          onResizingChange={handleSidebarResizingChange}
          postCollapseGuardRef={sidebarPostCollapseGuardRef}
        >
          {settingsSidebar}
        </DesktopSidebarPeek>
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
        <motion.aside
          data-app-sidebar
          style={isDesktopShell ? { width: dockedSidebarAnimatedWidth } : undefined}
          className={cn(
            // z-50: mobile drawer above scrim; md:z-0: flex sibling must not stack above main (static flex items still use z-index)
            'vestry-sidebar fixed inset-y-0 left-0 z-50 flex w-[min(var(--app-sidebar-width),calc(100vw-28px))] flex-col overflow-hidden bg-shell transition-transform ease-in-out md:static md:z-0 md:translate-x-0 md:relative',
            isDesktopShell ? 'pt-14 md:pt-0' : 'pt-14',
            !isDesktopShell &&
              (sidebarCollapsed ? 'md:w-[65px]' : 'md:w-[var(--app-sidebar-width)]'),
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
              'electron-no-drag absolute z-[110] hidden bg-transparent text-muted-foreground hover:bg-transparent hover:text-foreground aria-expanded:bg-transparent aria-expanded:text-muted-foreground dark:hover:bg-transparent md:inline-flex',
              isDesktopShell && 'md:hidden',
              'left-3 top-2.5 size-10 rounded-[10px] supports-[corner-shape:squircle]:rounded-[calc(10px*1.8)]'
            )}
          >
            <NavigationIcon
              icon={sidebarCollapsed ? 'ui_sidebar_expand' : 'ui_sidebar_collapse'}
              size={16}
              strokeWidth={1.6}
            />
          </Button>
          <AppSidebarResizeHandle
            defaultSize={SIDEBAR_DEFAULT_WIDTH}
            disabled={sidebarCollapsed && !sidebarResizing}
            getCurrentSize={() => liveSidebarWidthRef.current}
            setSize={setLiveDockedSidebarSize}
            onResizeEnd={commitSidebarSize}
            onResizingChange={handleSidebarResizingChange}
          />
          <motion.div
            style={
              isDesktopShell
                ? {
                    minWidth: 'var(--app-sidebar-width)',
                    width: 'var(--app-sidebar-width)',
                    opacity: dockedSidebarVisibility,
                  }
                : undefined
            }
            className={cn(
              'flex h-full min-h-0 w-full min-w-0 flex-col pb-1',
              // Desktop shell: keep content at natural width so collapsing
              // clips it like a curtain instead of squishing labels.
              isDesktopShell &&
                'md:w-[var(--app-sidebar-width)] md:min-w-[var(--app-sidebar-width)]'
            )}
          >
            {/* The complete content slot lives in exactly one desktop container at a time. */}
            {!(isDesktopShell && !dockedSidebarContentMounted) ? (
              settingsSidebar ?? (sidebarCollapsed && !isDesktopShell ? (
                <>
                  <SidebarHeader
                    collapsed
                    usageTokens={accountUsage.data?.total_tokens} usageLimit={accountUsage.data?.monthly_token_limit}
                    onNavigate={handlePrimaryNavigate}
                    onAddTransaction={handleAddTransaction}
                    marketData={marketData}
                    marketLoading={marketLoading}
                  />
                  <SidebarNavSections
                    pathname={location.pathname}
                    onNavigate={handlePrimaryNavigate}
                    sections={sidebarSections}
                    collapsed
                    currentSessionId={activeSidebarSessionId}
                    className="pt-2"
                  />
                </>
              ) : (
                <AppSidebarContent {...sidebarContentProps} />
              ))
            ) : null}
          </motion.div>
        </motion.aside>

        {/* ==========================================
          MAIN CONTENT AREA (Outlet)
          ========================================== */}
        <motion.div
          data-app-shell-workspace
          style={mainColumnStyle}
          className="relative z-0 flex min-h-0 min-w-0 flex-1 flex-col bg-shell pr-2 pb-2 md:z-10"
        >
          {/* Toolbar below titlebar chrome (z-400). Do not make this full-width
              wrapper draggable: when the sidebar is collapsed it sits beneath
              the sidebar toggle. Each rendered toolbar surface owns its own
              drag/no-drag regions instead. */}
          <div
            data-app-shell-workspace-toolbar
            className={cn(
              'relative z-40 shrink-0 overflow-visible pb-0',
              isDesktopShell ? 'pointer-events-auto pt-[5px] md:z-[310]' : 'pt-2.5 md:z-[100]'
            )}
          >
            <motion.div
              style={toolbarRowStyle}
              className={cn(
                'flex w-full min-w-0 flex-row items-center',
                isDesktopShell ? 'h-9 mb-1' : 'mb-3.5'
              )}
            >
              <button
                type="button"
                className={cn(
                  'electron-no-drag pointer-events-auto ml-2 flex h-[34px] w-9 shrink-0 items-center justify-center text-secondary-text transition-colors hover:text-foreground md:hidden',
                  APP_LAYOUT_SURFACE_CLASS
                )}
                onClick={toggleMobileMenu}
                aria-label="Open navigation menu"
              >
                <NavigationIcon icon="ui_menu" size={15} strokeWidth={1.6} aria-hidden />
              </button>
              <WorkspaceTabStrip
                className="hidden md:flex"
                tabs={workspaceTabs.tabs}
                activeTabId={workspaceTabs.activeTabId}
                onSelectTab={workspaceTabs.selectTab}
                onCreateTab={workspaceTabs.createTab}
                onCloseTab={workspaceTabs.closeTab}
              />
              <div
                aria-hidden
                className="electron-drag-region pointer-events-auto hidden h-[34px] w-2 shrink-0 md:block"
                data-electron-toolbar-drag-gap
              />
              <AppLayoutSpendToolbar className="electron-drag-region pointer-events-auto relative ml-auto hidden w-fit max-w-full min-w-0 flex-none md:flex" />
            </motion.div>
          </div>

          <div
            className={cn(
              'flex min-h-0 min-w-0 flex-1 flex-col overflow-visible',
              sidebarResizing && 'pointer-events-none'
            )}
          >
            <main
              id="workspace-tab-panel"
              role="tabpanel"
              aria-labelledby={`workspace-tab-${workspaceTabs.activeTabId}`}
              className={cn(
                'relative flex min-h-0 flex-1 overflow-hidden',
                APP_LAYOUT_SURFACE_CLASS
              )}
            >
              <WorkspacePageBoundary>
                <StableLayoutOutlet key={workspaceTabs.activeTabId} context={layoutOutletContext} />
                <DesktopInteractiveTiming />
              </WorkspacePageBoundary>
            </main>
          </div>
          <PerformanceMonitor />
        </motion.div>
      </div>
      <TransactionEditorDialog
        open={createTransactionOpen}
        categories={categoriesQuery.data?.items ?? []}
        fxRates={marketData?.fx_rates}
        fxRatesLoading={marketLoading}
        onOpenChange={setCreateTransactionOpen}
      />
      {USE_SIRI_WELCOME ? (
        <SiriWelcomeDialog
          backdrop="app"
          open={showFirstEntryWelcome}
          onOpenChange={(open) => {
            if (!open && showFirstEntryWelcome) handleFirstEntryWelcomeDismissed()
          }}
        />
      ) : showFirstEntryWelcome ? (
        <div
          data-first-entry-welcome-modal
          className="electron-no-drag fixed inset-0 z-[500] bg-black/20 backdrop-blur-[6px]"
        >
          <ChatGPTMigrationAnnouncement
            className="absolute inset-0 h-full w-full border-0 bg-transparent"
            reduceMotion={shouldReduceMotion}
            onDismissed={handleFirstEntryWelcomeDismissed}
          />
        </div>
      ) : null}
    </div>
  )
}
