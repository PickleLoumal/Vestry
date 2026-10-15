import { render, screen, waitFor } from '@testing-library/react'
import { useEffect } from 'react'
import { expect, it, vi } from 'vitest'
import type { Notification } from '@/shared/api/generated/model'
import { ReadyNotificationPanel } from './ReadyNotificationPanel'

it('keeps the old page, discards superseded selections, and promotes without remounting', async () => {
  const mounts = vi.fn()
  const entries = [1, 2, 3].map(id => ({ id }) as Notification)
  const pending = new Set([2, 3])
  function Detail({ item }: { item: Notification }) {
    useEffect(() => { mounts(item.id) }, [item.id])
    return <div>{pending.has(item.id) && <span data-notification-detail-loading />}Page {item.id}</div>
  }
  const panel = (item: Notification) => (
    <ReadyNotificationPanel item={item}>{entry => <Detail item={entry} />}</ReadyNotificationPanel>
  )
  const view = render(panel(entries[0]))
  await waitFor(() => expect(screen.getByText('Page 1').parentElement).not.toHaveAttribute('aria-hidden'))
  view.rerender(panel(entries[1]))
  expect(screen.getByText('Page 1').parentElement).not.toHaveAttribute('aria-hidden')
  expect(screen.getByText('Page 2').parentElement).toHaveAttribute('aria-hidden', 'true')
  view.rerender(panel(entries[2]))
  expect(screen.queryByText('Page 2')).not.toBeInTheDocument()
  expect(screen.getByText('Page 1').parentElement).not.toHaveAttribute('aria-hidden')
  const prepared = screen.getByText('Page 3')
  pending.delete(3)
  view.rerender(panel(entries[2]))
  await waitFor(() => expect(screen.queryByText('Page 1')).not.toBeInTheDocument())
  expect(screen.getByText('Page 3')).toBe(prepared)
  expect(prepared.parentElement).not.toHaveAttribute('aria-hidden')
  expect(mounts.mock.calls.filter(([id]) => id === 3)).toHaveLength(1)
})
