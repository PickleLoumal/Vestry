import type { KeyboardEvent } from 'react'

/** Move between destinations without stealing keys from editors or row actions. */
export function handleSidebarNavigationKey(event: KeyboardEvent<HTMLElement>) {
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
  const target = event.target as HTMLElement
  const current = target.closest<HTMLElement>('[data-sidebar-destination]')
  if (!current) return
  const items = [
    ...event.currentTarget.querySelectorAll<HTMLElement>('[data-sidebar-destination]'),
  ].filter((item) => !item.closest('[hidden]') && item.getAttribute('aria-disabled') !== 'true')
  const index = items.indexOf(current)
  if (index < 0) return
  const next =
    event.key === 'Home'
      ? 0
      : event.key === 'End'
        ? items.length - 1
        : Math.max(0, Math.min(items.length - 1, index + (event.key === 'ArrowDown' ? 1 : -1)))
  event.preventDefault()
  items[next]?.focus()
}
