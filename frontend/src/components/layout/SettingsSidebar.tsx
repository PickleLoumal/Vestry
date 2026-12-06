import { useQuery } from '@tanstack/react-query'
import { useMemo, useRef } from 'react'
import { useLocation } from 'react-router'

import { ArrowLeft01Icon } from '@/components/common/sharpArrowIcons'
import { NavigationIcon } from '@/components/icons/NavigationIcon'
import {
  MODEL_PREFERENCES_QUERY_KEY,
  fetchModelPreferences,
} from '@/components/settings/modelPreferences'
import { VestrySearchInput } from '@/components/ui/VestrySearchInput'
import { cn } from '@/lib/utils'
import { AppNavigationLink } from './AppNavigationLink'
import { useNavigationState } from './NavigationState'
import { SidebarTitle } from './SidebarTitle'
import { buildSettingsSections, searchSettings } from './settingsNavigation'
import { resolveSidebarDestination } from './sidebarDestination'
import { handleSidebarNavigationKey } from './sidebarKeyboardNavigation'
import type { WorkspaceTab } from './workspaceTabs'

export function SettingsSidebar({
  compact = false,
  onNavigate,
  returnLocation,
}: {
  compact?: boolean
  onNavigate: () => void
  returnLocation?: WorkspaceTab['lastAppLocation']
}) {
  const { pathname } = useLocation()
  const [query, setQuery] = useNavigationState('settings:search', '')
  const searchInput = useRef<HTMLInputElement>(null)
  const searching = Boolean(query.trim())
  const models = useQuery({
    queryKey: MODEL_PREFERENCES_QUERY_KEY,
    queryFn: fetchModelPreferences,
    enabled: searching,
    staleTime: 30_000,
  })
  const hasDesktopApi = Boolean(window.vestryDesktop)
  const sections = useMemo(
    () => buildSettingsSections(hasDesktopApi, models.data?.slots),
    [hasDesktopApi, models.data?.slots]
  )
  const results = useMemo(() => searchSettings(sections, query), [sections, query])
  const selected = resolveSidebarDestination(
    pathname,
    sections.flatMap((section) => section.items)
  )
  const rowClass = cn(
    'sidebar-row group flex w-full select-none items-center gap-2 px-2.5',
    compact && 'md:justify-center md:px-0'
  )
  const labelClass = compact ? 'md:hidden' : undefined

  return (
    <div
      data-settings-sidebar
      className="vestry-sidebar flex h-full min-h-0 flex-col"
      onKeyDown={handleSidebarNavigationKey}
    >
      <div className="flex shrink-0 flex-col gap-1 px-2 pt-1">
        <AppNavigationLink
          to={returnLocation?.href ?? '/chat'}
          state={returnLocation?.state}
          aria-label="Back to app"
          title={compact ? 'Back to app' : undefined}
          onClick={onNavigate}
          data-sidebar-destination
          className={rowClass}
        >
          <NavigationIcon
            icon="ui_back"
            classicIcon={ArrowLeft01Icon}
            weight="light"
            size={15}
            strokeWidth={1.6}
            aria-hidden
          />
          <span className={labelClass}>Back to app</span>
        </AppNavigationLink>
        <VestrySearchInput
          ref={searchInput}
          label="Search settings"
          placeholder="Search settings"
          iconLibrary="vestry"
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
          containerClassName={cn('mt-1', labelClass)}
        />
      </div>

      <nav
        aria-label={searching ? 'Settings search results' : 'Settings'}
        className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-2 pb-3 pt-3"
      >
        {searching ? (
          results.length ? (
            <ul className="flex flex-col gap-px">
              {results.map((result) => {
                const name = result.page ? `${result.text} ${result.page}` : result.text
                return (
                  <li key={result.href}>
                    <AppNavigationLink
                      to={result.href}
                      aria-label={name}
                      title={compact ? name : undefined}
                      data-sidebar-destination
                      onClick={onNavigate}
                      className={cn(rowClass, result.page && 'min-h-[30px] items-start py-1.5 [--sidebar-row-height:auto]')}
                    >
                      <NavigationIcon
                        icon={result.icon}
                        classicIcon={result.classicIcon}
                        weight="light"
                        size={15}
                        strokeWidth={1.6}
                        className={cn('shrink-0', result.page && 'mt-0.5')}
                        aria-hidden
                      />
                      <span className={cn('flex min-w-0 flex-col gap-0.5', labelClass)}>
                        <span className="block truncate">{result.text}</span>
                        {result.page && (
                          <span className="block truncate text-xs leading-4 text-subtle">{result.page}</span>
                        )}
                      </span>
                    </AppNavigationLink>
                  </li>
                )
              })}
            </ul>
          ) : (
            <output className="px-2 py-3 text-subtle">No settings found</output>
          )
        ) : (
          sections.map((section) => (
            <section key={section.title}>
              <h3
                className={cn(
                  'sidebar-section-title mb-1 flex h-7 items-center px-2.5',
                  compact && 'md:sr-only'
                )}
              >
                {section.title}
              </h3>
              <ul className="flex flex-col gap-px">
                {section.items.map((item) => (
                  <li key={item.href}>
                    <AppNavigationLink
                      to={item.href}
                      aria-label={item.text}
                      title={compact ? item.text : undefined}
                      aria-current={selected === item.href ? 'page' : undefined}
                      data-sidebar-destination
                      onClick={onNavigate}
                      className={rowClass}
                    >
                      <NavigationIcon
                        icon={item.icon}
                        classicIcon={item.classicIcon}
                        weight="light"
                        size={15}
                        strokeWidth={1.6}
                        className="shrink-0"
                        aria-hidden
                      />
                      <SidebarTitle className={labelClass}>{item.text}</SidebarTitle>
                    </AppNavigationLink>
                  </li>
                ))}
              </ul>
            </section>
          ))
        )}
      </nav>
    </div>
  )
}
