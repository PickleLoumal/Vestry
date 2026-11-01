import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import { ChatModelEffortPicker } from './ChatModelEffortPicker'

const get = vi.hoisted(() => vi.fn())
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'owner-a' } }),
}))
vi.mock('@/lib/userClient', async (original) => ({
  ...(await original<typeof import('@/lib/userClient')>()),
  userClient: { get },
}))

it('allows selection before connection discovery and after the managed-mode response without a refresh', async () => {
  let finishDiscovery!: (value: unknown) => void
  get.mockImplementation(() => new Promise((resolve) => { finishDiscovery = resolve }))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const onModelChange = vi.fn()
  const user = userEvent.setup()
  const view = render(
    <QueryClientProvider client={client}>
      <ChatModelEffortPicker
        model="deepseek-flash-effort-high"
        onModelChange={onModelChange}
      />
    </QueryClientProvider>
  )
  try {
    await user.click(screen.getByRole('button', { name: 'Select model' }))
    await user.click(screen.getByRole('button', { name: 'ModelDeepSeek V4.1 Flash' }))
    await user.click(screen.getByRole('button', { name: 'GPT-6.1 Terra', exact: true }))
    expect(onModelChange).toHaveBeenLastCalledWith('openai:gpt-6.1-terra:effort:high')
    await act(async () => {
      // Real /chatgpt contract when inference is managed by Vestry.
      finishDiscovery({ available: false, active_profile_id: null, profiles: [] })
    })
    await waitFor(() => expect(client.isFetching()).toBe(0))
    await user.keyboard('{Escape}')
    await user.click(screen.getByRole('button', { name: 'Select model' }))
    await user.click(screen.getByRole('button', { name: 'ModelDeepSeek V4.1 Flash' }))
    await user.click(screen.getByRole('button', { name: 'DeepSeek V4 Pro', exact: true }))
    expect(onModelChange).toHaveBeenLastCalledWith('deepseek-v4-pro-effort-high')
    expect(get.mock.calls.map(([path]) => path)).toEqual(['/chatgpt'])
    expect(screen.queryByText('Using ChatGPT plan')).not.toBeInTheDocument()
  } finally {
    view.unmount()
    client.clear()
  }
})
