import { NavigationIcon } from '@/components/icons/NavigationIcon'
import { AppNavigationLink } from './AppNavigationLink'
import { useAppReturnLocation, useNavigationState } from './NavigationState'
import { ArrowLeft01Icon } from '@/components/common/sharpArrowIcons'
import {
  type SettingsNavItem,
  buildSettingsSections,
  searchSettings,
} from '@/components/layout/settingsNavigation'
import {
  MODEL_PREFERENCES_QUERY_KEY,
  fetchModelPreferences,
} from '@/components/settings/modelPreferences'
import { VestrySearchInput } from '@/components/ui/VestrySearchInput'
import { cn } from '@/lib/utils'
import { isLocalAppMode } from '@/shared/api/runtime'
import { useQuery } from '@tanstack/react-query'
import { Suspense, useEffect, useMemo, useRef } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router'
import '@/components/ui/GlobalNav.css'

const SETTINGS_SIDEBAR_WIDTH = 248

function isSettingsItemActive(item: SettingsNavItem, pathname: string) {
  return pathname === item.href || pathname.startsWith(`${item.href}/`)
}

/**
 * Independent settings chrome: same nav item styles as AppLayout sidebar,
 * replaces main app shell while on /settings/*.
 */
export function SettingsLayout() {
  const location = useLocation()
  const navigate = useNavigate()
  const returnLocation = useAppReturnLocation()
  const returnHref = returnLocation ? `${returnLocation.pathname}${returnLocation.search}${returnLocation.hash}` : '/chat'
  const hasDesktopApi = typeof window !== 'undefined' && Boolean(window.vestryDesktop)
  const [query, setQuery] = useNavigationState('settings:search', '')
  const models = useQuery({
    queryKey: MODEL_PREFERENCES_QUERY_KEY,
    queryFn: fetchModelPreferences,
    enabled: Boolean(query.trim()),
    staleTime: 30_000,
  })
  const sections = useMemo(
    () => buildSettingsSections(hasDesktopApi, models.data?.slots),
    [hasDesktopApi, models.data?.slots]
  )
  const searchInput = useRef<HTMLInputElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const searching = Boolean(query.trim())
  const results = useMemo(() => searchSettings(sections, query), [sections, query])
  const isDesktopShell = isLocalAppMode() || hasDesktopApi

  useEffect(() => {
    const root = content.current
    if (!root || !location.hash) return
    let id: string
    try {
      id = decodeURIComponent(location.hash.slice(1))
    } catch {
      return
    }
    let highlighted: HTMLElement | null = null
    let timer: ReturnType<typeof setTimeout> | undefined
    const reveal = () => {
      const node = document.getElementById(id)
      if (!node || !root.contains(node)) return false
      highlighted = node.closest<HTMLElement>('.settings-target') ?? node
      const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
      highlighted.scrollIntoView?.({ block: 'center', behavior: reduced ? 'instant' : 'smooth' })
      highlighted.setAttribute('data-settings-highlight', '')
      const control = node.matches('input,textarea,button')
        ? node
        : node.querySelector<HTMLElement>('input,textarea,button,[role="combobox"]')
      ;(control ?? highlighted).focus({ preventScroll: true })
      timer = setTimeout(() => highlighted?.removeAttribute('data-settings-highlight'), 2200)
      return true
    }
    const observer = new MutationObserver(() => {
      if (reveal()) observer.disconnect()
    })
    // Query-backed panes can mount their setting after navigation finishes.
    if (!reveal()) observer.observe(root, { childList: true, subtree: true })
    return () => {
      observer.disconnect()
      clearTimeout(timer)
      highlighted?.removeAttribute('data-settings-highlight')
    }
  }, [location.hash, location.key])

  return (
    <div
      className="vestry-type-normal relative flex h-screen w-full select-none overflow-hidden bg-shell-muted font-sans text-foreground [&_[contenteditable=true]]:select-text [&_input]:select-text [&_textarea]:select-text"
      data-settings-layout
    >
      <div className="flex min-h-0 min-w-0 flex-1">
        <aside
          className={cn(
            'flex w-[min(100%,var(--settings-sidebar-width))] shrink-0 flex-col overflow-hidden bg-shell-muted',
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
              onClick={() => navigate(returnHref, { state: returnLocation?.state })}
              className={cn(
                'flex min-h-8 select-none items-center gap-2 rounded-[10px] py-1 text-[13px] font-medium transition-colors duration-150',
                '-ml-0.5 pr-2 pl-2.5 text-secondary-text hover:bg-surface-pressed/30 hover:text-foreground'
              )}
            >
              <span className="flex size-4 shrink-0 items-center justify-center" aria-hidden>
                <NavigationIcon
                  icon="ui_back"
                  weight="light"
                  classicIcon={ArrowLeft01Icon}
                  size={15}
                  strokeWidth={1.6}
                  className="text-secondary-text"
                />
              </span>
              <span className="min-w-0 flex-1 truncate text-left">Back to app</span>
            </button>
            <VestrySearchInput
              ref={searchInput}
              label="Search settings"
              iconLibrary="vestry"
              placeholder="Search settings"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              onClear={() => {
                setQuery('')
                searchInput.current?.focus()
              }}
              onKeyDown={(event) => {
                if (event.key === 'Escape') setQuery('')
              }}
              className="border-transparent bg-surface-pressed/50"
              containerClassName="mt-1"
            />
          </div>

          <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-2 pb-3 pt-3">
            {searching ? (
              <nav aria-label="Settings search results">
                {results.length ? (
                  <ul className="flex flex-col gap-1">
                    {results.map((result) => (
                      <li key={`${result.href}:${result.text}`}>
                        <AppNavigationLink
                          to={result.href}
                          aria-label={result.page ? `${result.text} ${result.page}` : result.text}
                          className="flex min-h-8 items-start gap-2 rounded-[10px] px-2 py-2 text-[13px] text-secondary-text transition-colors hover:bg-surface-pressed/30 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
                        >
                          <NavigationIcon
                            icon={result.icon}
                            weight="light"
                            classicIcon={result.classicIcon}
                            size={15}
                            strokeWidth={1.6}
                            className="mt-0.5 shrink-0"
                            aria-hidden
                          />
                          <span className="min-w-0 flex-1">
                            <span className="block truncate font-medium">{result.text}</span>
                            {result.page && (
                              <span className="mt-1 block truncate text-subtle">{result.page}</span>
                            )}
                          </span>
                        </AppNavigationLink>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <output className="block px-2 py-3 text-[13px] text-subtle">
                    No settings found
                  </output>
                )}
              </nav>
            ) : (
              sections.map((section) => (
                <div key={section.title} className="w-full">
                  <div className="mb-2.5 flex h-4 items-center px-2">
                    <h3 className="globalnav-sidebar-section-title !mb-0 overflow-hidden whitespace-nowrap">
                      {section.title}
                    </h3>
                  </div>
                  <ul className="flex flex-col gap-px">
                    {section.items.map((item) => {
                      const isActive = isSettingsItemActive(item, location.pathname)
                      return (
                        <li key={item.href} className="relative h-8">
                          <AppNavigationLink
                            to={item.href}
                            aria-current={isActive ? 'page' : undefined}
                            className={cn(
                              'flex min-h-8 select-none items-center gap-2 rounded-[10px] py-1 text-[13px] font-medium transition-colors duration-150',
                              '-ml-0.5 pr-2 pl-2.5',
                              isActive
                                ? 'bg-surface-pressed/50 text-foreground'
                                : 'text-secondary-text hover:bg-surface-pressed/30 hover:text-foreground'
                            )}
                          >
                            <span
                              className="flex size-4 shrink-0 items-center justify-center"
                              aria-hidden
                            >
                              <NavigationIcon
                                icon={item.icon}
                                weight="light"
                                classicIcon={item.classicIcon}
                                size={15}
                                strokeWidth={1.6}
                                className={isActive ? 'text-foreground' : 'text-secondary-text'}
                              />
                            </span>
                            <span className="min-w-0 flex-1 truncate">{item.text}</span>
                          </AppNavigationLink>
                        </li>
                      )
                    })}
                  </ul>
                </div>
              ))
            )}
          </div>
        </aside>

        <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-background md:pl-0">
          {isDesktopShell && (
            <div
              className="electron-titlebar-h electron-drag-region hidden shrink-0 md:block"
              aria-hidden
            />
          )}
          <div ref={content} className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
            <Suspense fallback={<div className="min-h-0 flex-1 bg-background" aria-busy="true" />}>
              <Outlet />
            </Suspense>
          </div>
        </div>
      </div>
    </div>
  )
}
