import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AppNavigationLink } from './AppNavigationLink'

const preload = vi.hoisted(() => vi.fn().mockResolvedValue(undefined))
vi.mock('@/routePages', () => ({ preloadMenuPage: preload }))
const warm = vi.hoisted(() => vi.fn())
vi.mock('./navigationPrefetch', () => ({ usePrefetchNavigationData: () => warm }))
function Location() {
  return <output>{useLocation().pathname}</output>
}
function setup() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={['/chat']}>
        <AppNavigationLink to="/transactions">Transactions</AppNavigationLink>
        <Location />
      </MemoryRouter>
    </QueryClientProvider>
  )
  return screen.getByRole('link', { name: 'Transactions' })
}

afterEach(() => {
  vi.useRealTimers()
  preload.mockClear()
  warm.mockClear()
})
describe('navigation intent', () => {
  it('cancels a passing hover and warms a deliberate hover or keyboard focus', () => {
    vi.useFakeTimers()
    const link = setup()
    fireEvent.pointerEnter(link)
    act(() => vi.advanceTimersByTime(80))
    fireEvent.pointerLeave(link)
    act(() => vi.advanceTimersByTime(100))
    expect(preload).not.toHaveBeenCalled()
    expect(warm).not.toHaveBeenCalled()
    fireEvent.pointerEnter(link)
    act(() => vi.advanceTimersByTime(100))
    expect(preload).toHaveBeenCalledWith('/transactions')
    expect(warm).toHaveBeenCalledWith('/transactions')
    fireEvent.focus(link)
    expect(preload).toHaveBeenCalledTimes(2)
  })
  it('preserves modified-click semantics and normal navigation without extra UI', () => {
    const link = setup()
    fireEvent.click(link, { ctrlKey: true })
    expect(screen.getByText('/chat')).toBeInTheDocument()
    fireEvent.click(link)
    expect(screen.getByText('/transactions')).toBeInTheDocument()
    expect(link.textContent).toBe('Transactions')
  })
})
