import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { NotificationGroupHeader, NotificationUnreadDot } from './NotificationMicrointeractions'

const preference = vi.hoisted(() => ({ reduced: false }))
vi.mock('@/hooks/usePrefersReducedMotion', () => ({
  usePrefersReducedMotion: () => preference.reduced,
}))
beforeEach(() => {
  preference.reduced = false
})

it('starts with a visible unread dot and keeps its exit mounted until animation completes', async () => {
  const { container, rerender } = render(<NotificationUnreadDot unread />)
  const dot = container.querySelector('[aria-hidden="true"]') as HTMLElement
  expect(dot.style.opacity).toBe('1')
  expect(dot.style.width).toBe('8px')
  rerender(<NotificationUnreadDot unread={false} />)
  expect(screen.getByText('Read')).toBeInTheDocument()
  expect(dot).toBeInTheDocument()
  await waitFor(() => expect(dot).not.toBeInTheDocument())
})

it('honors reduced motion and can reverse from read to unread', async () => {
  preference.reduced = true
  const { container, rerender } = render(<NotificationUnreadDot unread />)
  rerender(<NotificationUnreadDot unread={false} />)
  await waitFor(() => expect(container.querySelector('[aria-hidden="true"]')).toBeNull())
  rerender(<NotificationUnreadDot unread />)
  expect(screen.getByText('Unread')).toBeInTheDocument()
  await waitFor(() =>
    expect((container.querySelector('[aria-hidden="true"]') as HTMLElement).style.width).toBe('8px')
  )
})

it('shows the group count only when collapsed and retains it for the exit animation', async () => {
  const { rerender } = render(
    <NotificationGroupHeader label="Unread" count={12} collapsed={false} onToggle={vi.fn()} />
  )
  expect(screen.queryByText('12')).not.toBeInTheDocument()
  rerender(<NotificationGroupHeader label="Unread" count={12} collapsed onToggle={vi.fn()} />)
  expect(screen.getByRole('button', { name: 'Unread' })).toHaveAttribute('aria-expanded', 'false')
  const count = screen.getByText('12')
  await waitFor(() => expect(Number(count.parentElement?.style.opacity)).toBeGreaterThan(0))
  rerender(
    <NotificationGroupHeader label="Unread" count={12} collapsed={false} onToggle={vi.fn()} />
  )
  expect(count).toBeInTheDocument()
  await waitFor(() => expect(screen.queryByText('12')).not.toBeInTheDocument())
})
