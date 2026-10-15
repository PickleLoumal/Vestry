import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import { ChatApprovalModeControl } from '../ChatApprovalModeControl'

const api = vi.hoisted(() => ({ fetch: vi.fn() }))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: 'owner' } }) }))
vi.mock('@/shared/api/fetcher', () => ({ customFetch: api.fetch }))

function mount() {
  return render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <ChatApprovalModeControl />
    </QueryClientProvider>
  )
}

beforeEach(() => api.fetch.mockReset())

it('uses the composer menu to enable and disable the persisted mode', async () => {
  api.fetch.mockResolvedValueOnce({ mode: 'manual', grant_id: null, updated_at: null })
  mount()
  const trigger = await screen.findByRole('button', { name: 'Approval mode: Ask for approval' })
  await userEvent.click(trigger)
  let complete!: (value: unknown) => void
  api.fetch.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        complete = resolve
      })
  )
  await userEvent.click(screen.getByRole('menuitem', { name: 'Approve for me' }))
  expect(trigger).toHaveTextContent('Ask for approval')
  expect(trigger).toBeDisabled()
  expect(trigger).toHaveAttribute('aria-busy', 'true')
  expect(screen.getByRole('menu')).toHaveAttribute('aria-busy', 'true')
  // A second selection during the pending request cannot start another write.
  await userEvent.click(screen.getByRole('menuitem', { name: 'Unlimited' }))
  expect(api.fetch).toHaveBeenCalledTimes(2)
  expect(api.fetch).toHaveBeenLastCalledWith('/agents/proposal-approval-preferences', {
    method: 'PUT',
    body: { mode: 'approve_for_me' },
  })
  complete({ mode: 'approve_for_me', grant_id: 'grant', updated_at: '2026-10-13T00:00:00Z' })
  await waitFor(() => expect(trigger).toHaveTextContent('Approve for me'))
  expect(trigger).toHaveAttribute('aria-busy', 'false')
  await userEvent.click(trigger)
  api.fetch.mockResolvedValueOnce({
    mode: 'manual',
    grant_id: 'off',
    updated_at: '2026-10-13T01:00:00Z',
  })
  await userEvent.click(screen.getByRole('menuitem', { name: 'Ask for approval' }))
  await waitFor(() => expect(trigger).toHaveTextContent('Ask for approval'))
})

it('shows save errors without claiming the mode changed', async () => {
  api.fetch.mockResolvedValueOnce({ mode: 'manual' }).mockRejectedValueOnce(new Error('offline'))
  mount()
  const trigger = await screen.findByRole('button', { name: 'Approval mode: Ask for approval' })
  await userEvent.click(trigger)
  await userEvent.click(screen.getByRole('menuitem', { name: 'Approve for me' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Could not save approval mode')
  expect(trigger).toHaveTextContent('Ask for approval')
  await waitFor(() => expect(trigger).toBeEnabled())
  expect(trigger).toHaveAttribute('aria-busy', 'false')
  expect(screen.getByRole('menu')).toHaveAttribute('aria-busy', 'false')
})

it('supports keyboard selection and returns focus without saving on Escape', async () => {
  api.fetch.mockResolvedValueOnce({ mode: 'manual' })
  mount()
  const trigger = await screen.findByRole('button', { name: 'Approval mode: Ask for approval' })
  trigger.focus()
  await userEvent.keyboard('{ArrowDown}')
  await waitFor(() =>
    expect(screen.getByRole('menuitem', { name: 'Ask for approval' })).toHaveFocus()
  )
  await userEvent.keyboard('{ArrowDown}')
  expect(screen.getByRole('menuitem', { name: 'Approve for me' })).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await waitFor(() => expect(trigger).toHaveFocus())
  expect(api.fetch).toHaveBeenCalledTimes(1)
  await userEvent.keyboard('{ArrowDown}{ArrowDown}')
  api.fetch.mockResolvedValueOnce({ mode: 'approve_for_me' })
  await userEvent.keyboard('{Enter}')
  await waitFor(() => expect(trigger).toHaveTextContent('Approve for me'))
  expect(api.fetch).toHaveBeenLastCalledWith('/agents/proposal-approval-preferences', {
    method: 'PUT',
    body: { mode: 'approve_for_me' },
  })
})

it('shows the shared permissions tooltip on hover and hides it while the menu is open', async () => {
  api.fetch.mockResolvedValueOnce({ mode: 'manual' })
  mount()
  const trigger = await screen.findByRole('button', { name: 'Approval mode: Ask for approval' })
  await userEvent.hover(trigger)
  expect(await screen.findByRole('tooltip')).toHaveTextContent('Change permissions')
  await userEvent.click(trigger)
  expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
  expect(screen.getByRole('menuitem', { name: 'Approve for me' })).toBeVisible()
})

it('saves Unlimited directly from the existing menu without another confirmation', async () => {
  api.fetch.mockResolvedValueOnce({ mode: 'manual' })
  mount()
  const trigger = await screen.findByRole('button', { name: 'Approval mode: Ask for approval' })
  await userEvent.click(trigger)
  api.fetch.mockResolvedValueOnce({ mode: 'unlimited', grant_id: 'sql', updated_at: '2026-10-13T00:00:00Z' })
  await userEvent.click(screen.getByRole('menuitem', { name: 'Unlimited' }))
  await waitFor(() => expect(trigger).toHaveTextContent('Unlimited'))
  expect(api.fetch).toHaveBeenLastCalledWith('/agents/proposal-approval-preferences', {
    method: 'PUT', body: { mode: 'unlimited' },
  })
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})
