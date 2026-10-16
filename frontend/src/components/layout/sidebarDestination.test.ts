import { expect, it } from 'vitest'
import { resolveSidebarDestination } from './sidebarDestination'

const destinations = [
  { href: '/accounts' },
  { href: '/transactions' },
  { href: '/chat', activeChatRoot: true },
  { href: '/accounts/card-1' },
]

it.each([
  ['/accounts/card-1', '/accounts/card-1'],
  ['/accounts/card-1/statements', '/accounts/card-1'],
  ['/accounts/card-10', '/accounts'],
  ['/accounts/unstarred', '/accounts'],
  ['/accounts', '/accounts'],
  ['/transactions', '/transactions'],
  ['/unknown', null],
])('selects exactly one destination for %s', (pathname, expected) => {
  expect(resolveSidebarDestination(pathname, destinations)).toBe(expected)
})

it('returns ownership to the account collection when a favorite is removed', () => {
  expect(resolveSidebarDestination('/accounts/card-1', destinations.slice(0, 3))).toBe('/accounts')
})

it('leaves an active chat session selected instead of the new-chat root', () => {
  expect(resolveSidebarDestination('/chat', destinations, 'session')).toBeNull()
  expect(resolveSidebarDestination('/chat', destinations)).toBe('/chat')
})
