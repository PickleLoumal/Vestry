import { createContext } from 'react'

// Keep exiting animated rows subscribed to the live selection too: their old
// React children can otherwise retain aria-current until the exit finishes.
export const SidebarDestinationContext = createContext<string | null | undefined>(undefined)

/** One selected destination: a concrete sidebar entry owns its route over an ancestor. */
export function resolveSidebarDestination(
  pathname: string,
  destinations: readonly { href: string; activeChatRoot?: boolean }[],
  currentSessionId = ''
): string | null {
  let selected: string | null = null
  for (const destination of destinations) {
    const path = destination.href.split('?')[0]
    if (destination.activeChatRoot && (pathname !== '/chat' || currentSessionId)) continue
    if (pathname !== path && !pathname.startsWith(`${path}/`)) continue
    if (selected === null || path.length > selected.length) selected = path
  }
  return selected
}
