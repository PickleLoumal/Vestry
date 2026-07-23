import { ArrowLeft01Icon } from '@/components/common/sharpArrowIcons'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { cn } from '@/lib/utils'
import { isLocalAppMode } from '@/shared/api/runtime'
import {
  AiBrowserIcon,
  Analytics01Icon,
  Archive03Icon,
  Book03Icon,
  ComputerIcon,
  DashboardSpeed01Icon,
  FileImportIcon,
  Key01Icon,
  Knowledge02Icon,
  Layers01Icon,
  LayoutAlignLeftIcon,
  SecurityCheckIcon,
  UserCircleIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMemo } from 'react'
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom'
import '@/components/ui/GlobalNav.css'

type SidebarIcon = typeof UserCircleIcon

type SettingsNavItem = {
  text: string
  href: string
  icon: SidebarIcon
  /** Prefix match for nested routes (e.g. /settings/memory/dream → Memory). */
  activePrefix?: string
}

type SettingsNavSection = {
  title: string
  items: SettingsNavItem[]
}

const SETTINGS_SIDEBAR_WIDTH = 248

function buildSettingsSections(
  showTools: boolean,
  showDesktopSettings: boolean
): SettingsNavSection[] {
  const aiItems: SettingsNavItem[] = [
    { text: 'AI models', href: '/settings/ai-models', icon: AiBrowserIcon },
    {
      text: 'API Keys',
      href: '/settings/ai-providers',
      icon: Key01Icon,
    },
    { text: 'AI usage', href: '/settings/ai-usage', icon: Analytics01Icon },
    { text: 'Skills', href: '/settings/skills', icon: Knowledge02Icon },
    {
      text: 'Memory',
      href: '/settings/memory',
      icon: Book03Icon,
      activePrefix: '/settings/memory',
    },
    ...(showTools
      ? [
          {
            text: 'Tools',
            href: '/settings/tools',
            icon: LayoutAlignLeftIcon,
          } satisfies SettingsNavItem,
        ]
      : []),
  ]

  return [
    ...(showDesktopSettings
      ? [
          {
            title: 'App',
            items: [
              {
                text: 'Desktop app',
                href: '/settings/desktop',
                icon: ComputerIcon,
              },
            ],
          } satisfies SettingsNavSection,
        ]
      : []),
    {
      title: 'Personal',
      items: [
        { text: 'Profile', href: '/settings/profile', icon: UserCircleIcon },
        { text: 'Privacy and diagnostics', href: '/settings/privacy', icon: SecurityCheckIcon },
      ],
    },
    {
      title: 'Finance',
      items: [
        { text: 'Categories', href: '/settings/categories', icon: Layers01Icon },
        { text: 'Budgeting', href: '/settings/budgeting', icon: DashboardSpeed01Icon },
        { text: 'CSV imports', href: '/settings/imports/csv', icon: FileImportIcon },
      ],
    },
    {
      title: 'AI',
      items: aiItems,
    },
    {
      title: 'Archived',
      items: [
        {
          text: 'Archived chats',
          href: '/settings/archived-chats',
          icon: Archive03Icon,
        },
      ],
    },
  ]
}

function isSettingsItemActive(item: SettingsNavItem, pathname: string) {
  if (item.activePrefix) {
    return pathname === item.activePrefix || pathname.startsWith(`${item.activePrefix}/`)
  }
  return pathname === item.href || pathname.startsWith(`${item.href}/`)
}

/**
 * Independent settings chrome: same nav item styles as AppLayout sidebar,
 * replaces main app shell while on /settings/*.
 */
export function SettingsLayout() {
  const location = useLocation()
  const navigate = useNavigate()
  const { me } = useUserAuth()
  const showTools = Boolean(me?.isAdmin)
  const hasDesktopApi = typeof window !== 'undefined' && Boolean(window.vestryDesktop)
  const sections = useMemo(
    () => buildSettingsSections(showTools, hasDesktopApi),
    [hasDesktopApi, showTools]
  )
  const isDesktopShell =
    isLocalAppMode() || hasDesktopApi

  return (
    <div
      className="relative flex h-screen w-full select-none overflow-hidden bg-[#F3F3F4] font-sans text-zinc-900 [&_[contenteditable=true]]:select-text [&_input]:select-text [&_textarea]:select-text"
      data-settings-layout
    >
      <div className="flex min-h-0 min-w-0 flex-1">
        <aside
          className={cn(
            'flex w-[min(100%,var(--settings-sidebar-width))] shrink-0 flex-col overflow-hidden bg-[#F3F3F4]',
            isDesktopShell ? 'pt-14 md:pt-0' : 'pt-0'
          )}
          style={{ ['--settings-sidebar-width' as string]: `${SETTINGS_SIDEBAR_WIDTH}px` }}
          data-settings-sidebar
        >
          {isDesktopShell ? (
            <div
              className="electron-titlebar-h electron-drag-region relative hidden w-full shrink-0 md:block"
              aria-hidden
            />
          ) : null}

          <div className="flex shrink-0 flex-col gap-1 px-2 pb-1 pt-3">
            <button
              type="button"
              onClick={() => navigate('/chat')}
              className={cn(
                'flex min-h-8 select-none items-center gap-2 rounded-[10px] py-1 text-[13px] font-medium transition-colors duration-150',
                '-ml-0.5 pr-2 pl-2.5 text-zinc-600 hover:bg-zinc-200/30 hover:text-zinc-900'
              )}
            >
              <span className="flex size-4 shrink-0 items-center justify-center" aria-hidden>
                <HugeiconsIcon
                  icon={ArrowLeft01Icon}
                  size={15}
                  strokeWidth={1.6}
                  className="text-zinc-600"
                />
              </span>
              <span className="min-w-0 flex-1 truncate text-left">Back to app</span>
            </button>
          </div>

          <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-2 pb-3 pt-3">
            {sections.map((section) => (
              <div key={section.title} className="w-full">
                <div className="mb-2.5 flex h-4 items-center px-2">
                  <h3 className="globalnav-sidebar-section-title !mb-0 overflow-hidden whitespace-nowrap">
                    {section.title}
                  </h3>
                </div>
                <ul className="flex flex-col gap-0">
                  {section.items.map((item) => {
                    const isActive = isSettingsItemActive(item, location.pathname)
                    return (
                      <li key={item.href} className="relative h-8">
                        <Link
                          to={item.href}
                          className={cn(
                            'flex min-h-8 select-none items-center gap-2 rounded-[10px] py-1 text-[13px] font-medium transition-colors duration-150',
                            '-ml-0.5 pr-2 pl-2.5',
                            isActive
                              ? 'bg-zinc-200/50 text-zinc-900'
                              : 'text-zinc-600 hover:bg-zinc-200/30 hover:text-zinc-900'
                          )}
                        >
                          <span
                            className="flex size-4 shrink-0 items-center justify-center"
                            aria-hidden
                          >
                            <HugeiconsIcon
                              icon={item.icon}
                              size={15}
                              strokeWidth={1.6}
                              className={isActive ? 'text-zinc-900' : 'text-zinc-600'}
                            />
                          </span>
                          <span className="min-w-0 flex-1 truncate">{item.text}</span>
                        </Link>
                      </li>
                    )
                  })}
                </ul>
              </div>
            ))}
          </div>
        </aside>

        <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-white md:pl-0">
          <main className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
            <Outlet />
          </main>
        </div>
      </div>
    </div>
  )
}
