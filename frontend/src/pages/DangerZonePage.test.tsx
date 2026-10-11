import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
const api = vi.hoisted(() => vi.fn())
vi.mock('@/shared/api', () => ({ customFetch: api }))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'isolated-settings-user' } }),
}))
vi.mock('@/components/accounts/AccountsWorkspaceHeader', () => ({
  AccountsWorkspaceHeader: () => null,
}))
import { DangerZonePage } from './DangerZonePage'

it('requires typed confirmation and keeps the dialog open when an active chat prevents reset', async () => {
  api.mockRejectedValue(new Error('Stop active chats before resetting your account.'))
  render(
    <QueryClientProvider client={new QueryClient()}>
      <DangerZonePage />
    </QueryClientProvider>
  )
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'Reset Vestry data' }))
  const dialog = within(screen.getByRole('alertdialog'))
  expect(dialog.getByRole('button', { name: 'Reset Vestry data' })).toBeDisabled()
  await user.type(dialog.getByLabelText('Type RESET to confirm'), 'RESET')
  await user.click(dialog.getByRole('button', { name: 'Reset Vestry data' }))
  await waitFor(() =>
    expect(api).toHaveBeenCalledWith('/account/reset', {
      method: 'POST',
      body: { confirmation: 'RESET' },
    })
  )
  expect(await dialog.findByRole('alert')).toHaveTextContent('Stop active chats')
})
