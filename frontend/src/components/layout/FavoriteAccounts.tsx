import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { AccountTransactionsHoverContent } from '@/components/accounts/AccountTransactionsHoverContent'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { useListAccountsAccountsGet } from '@/shared/api/generated/endpoints/accounts/accounts'
import { HugeiconsIcon } from '@hugeicons/react'
import * as PopoverPrimitive from '@radix-ui/react-popover'
import { AnimatePresence } from 'motion/react'
import { useId } from 'react'
import { AnimatedSidebarGroup, AnimatedSidebarRow } from './AnimatedSidebarEntry'
import { AppNavigationLink } from './AppNavigationLink'
import { SidebarDisclosure } from './SidebarDisclosure'
import { resolveSidebarDestination, SidebarDestinationContext } from './sidebarDestination'
import { useSidebarPreferences } from './useSidebarPreferences'
import { SidebarHoverPreview } from './SidebarHoverPreview'
import { useSidebarHoverPreview } from './useSidebarHoverPreview'

export function FavoriteAccounts({
  userId,
  pathname,
  onNavigate,
}: {
  userId: string
  pathname: string
  onNavigate: () => void
}) {
  const state = useSidebarFavoriteAccounts(userId)
  const selectedPath = resolveSidebarDestination(
    pathname,
    state.favorites.map((account) => ({ href: `/accounts/${account.id}` }))
  )
  return (
    <SidebarDestinationContext.Provider value={selectedPath}>
      <FavoriteAccountsList
        state={state}
        userId={userId}
        selectedPath={selectedPath}
        onNavigate={onNavigate}
      />
    </SidebarDestinationContext.Provider>
  )
}

/** Share the same eligible destinations between navigation selection and rendering. */
export function useSidebarFavoriteAccounts(userId: string) {
  const [preferences, updatePreferences] = useSidebarPreferences(userId)
  const { data } = useListAccountsAccountsGet(undefined, {
    query: { enabled: Boolean(userId) && preferences.favoriteAccountIds.length > 0 },
  })
  const accounts = new Map((data?.data ?? []).map((account) => [account.id, account]))
  const favorites = preferences.favoriteAccountIds.flatMap((id) => {
    const account = accounts.get(id)
    return account && !account.archived_at ? [account] : []
  })
  const collapsed = preferences.collapsedGroups.includes('favorite-accounts')
  return { favorites, collapsed, updatePreferences }
}

export function FavoriteAccountsList({
  state,
  userId,
  selectedPath,
  onNavigate,
}: {
  state: ReturnType<typeof useSidebarFavoriteAccounts>
  userId: string
  selectedPath: string | null
  onNavigate: () => void
}) {
  const { favorites, collapsed, updatePreferences } = state
  const listId = useId()
  const hover = useSidebarHoverPreview()
  const previewAccount =
    !collapsed && userId ? favorites.find((account) => account.id === hover.hoveredId) : undefined

  return (
    <PopoverPrimitive.Root
      open={Boolean(previewAccount)}
      onOpenChange={(open) => {
        if (!open) hover.dismissHover()
      }}
    >
      <AnimatePresence initial={false}>
        {userId && favorites.length > 0 && (
          <AnimatedSidebarGroup key="favorite-accounts" className="shrink-0 px-2 pt-2">
            <button
              type="button"
              className="sidebar-section-toggle flex h-7 w-full items-center gap-1.5 rounded-[8px] px-2.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-subtle"
              aria-expanded={!collapsed}
              aria-controls={listId}
              onClick={() => {
                hover.dismissHover()
                updatePreferences((current) => ({
                  collapsedGroups: current.collapsedGroups.includes('favorite-accounts')
                    ? current.collapsedGroups.filter((group) => group !== 'favorite-accounts')
                    : [...current.collapsedGroups, 'favorite-accounts'],
                }))
              }}
            >
              <span className="sidebar-section-title">Favorites</span>
              <HugeiconsIcon
                icon={ArrowDown01Icon}
                size={12}
                strokeWidth={1.8}
                className="sidebar-section-chevron text-subtle"
                aria-hidden
              />
            </button>
            <SidebarDisclosure id={listId} open={!collapsed}>
              <div
                className="max-h-[30vh] overflow-y-auto"
                aria-label="Favorite accounts"
                onScroll={hover.dismissHoverForScroll}
                onWheelCapture={hover.dismissHoverForScroll}
              >
                <AnimatePresence initial={false}>
                  {favorites.map((account) => (
                    <AnimatedSidebarRow key={account.id}>
                      <AppNavigationLink
                        to={`/accounts/${account.id}`}
                        data-sidebar-destination
                        aria-current={
                          selectedPath === `/accounts/${account.id}` ? 'page' : undefined
                        }
                        className="sidebar-row flex items-center gap-2 px-2.5 py-1"
                        aria-describedby={
                          previewAccount?.id === account.id ? hover.hoverContentId : undefined
                        }
                        onPointerEnter={(event) => {
                          if (event.pointerType !== 'touch')
                            hover.beginHover(account.id, event.currentTarget)
                        }}
                        onPointerMove={(event) => {
                          if (event.pointerType !== 'touch')
                            hover.beginHover(account.id, event.currentTarget)
                        }}
                        onPointerLeave={() => hover.endHover(account.id)}
                        onFocus={(event) => {
                          if (event.target.matches(':focus-visible'))
                            hover.beginHover(account.id, event.currentTarget, true)
                        }}
                        onBlur={(event) => {
                          if (!hover.hoverContentRef.current?.contains(event.relatedTarget))
                            hover.endHover(account.id)
                        }}
                        onKeyDown={(event) => {
                          if (event.key === 'Escape') hover.dismissHover()
                        }}
                        onClick={() => {
                          hover.dismissHover()
                          onNavigate()
                        }}
                      >
                        <AccountCardThumbnail account={account} width={22} />
                        <span className="min-w-0 truncate">{account.name}</span>
                      </AppNavigationLink>
                    </AnimatedSidebarRow>
                  ))}
                </AnimatePresence>
              </div>
            </SidebarDisclosure>
          </AnimatedSidebarGroup>
        )}
      </AnimatePresence>
      {previewAccount && (
        <SidebarHoverPreview controller={hover} itemId={previewAccount.id}>
          <AccountTransactionsHoverContent
            account={previewAccount}
            loadData={hover.dataReadyId === previewAccount.id}
          />
        </SidebarHoverPreview>
      )}
    </PopoverPrimitive.Root>
  )
}
