import { NavigationStateProvider } from '@/components/layout/NavigationState'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => vi.fn())
vi.mock('@/shared/api', () => ({ customFetch: api }))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'isolated-settings-user' } }),
}))
vi.mock('@/components/accounts/AccountsWorkspaceHeader', () => ({
  AccountsWorkspaceHeader: () => null,
}))

import { SuggestedPromptsSettingsPage } from './SuggestedPromptsSettingsPage'

const initial = {
  prompt: 'Help me plan useful next conversations.',
  interval_hours: 24,
  sources: ['ledger', 'conversations', 'memory', 'web'],
  model_mode: 'deepseek-flash-effort-low',
  enabled: true,
}

describe('Suggested prompt settings', () => {
  beforeEach(() => {
    api.mockReset()
    api.mockImplementation(async (path, options) => {
      if (path === '/chat-suggestions/settings') return options?.body ?? initial
      return { status: 'ready' }
    })
  })

  it('saves the edited request, source switches and selected frequency before manual update', async () => {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    })
    render(
      <QueryClientProvider client={client}>
        <SuggestedPromptsSettingsPage />
      </QueryClientProvider>
    )
    const user = userEvent.setup()
    const prompt = await screen.findByLabelText('Prompt')
    await user.clear(prompt)
    await user.type(prompt, 'Find ways to plan a short trip.')
    await user.click(screen.getByRole('switch', { name: 'Memory' }))
    await user.click(screen.getByRole('combobox', { name: 'Update frequency' }))
    await user.click(screen.getByRole('button', { name: 'Manual only' }))
    await user.click(screen.getByRole('button', { name: 'Save and update' }))
    await waitFor(() =>
      expect(api).toHaveBeenCalledWith('/chat-suggestions/settings', {
        method: 'PUT',
        body: {
          ...initial,
          prompt: 'Find ways to plan a short trip.',
          interval_hours: 0,
          sources: ['ledger', 'conversations', 'web'],
        },
      })
    )

    await waitFor(() =>
      expect(api).toHaveBeenCalledWith('/chat-suggestions/refresh', { method: 'POST' })
    )
    const writes = api.mock.calls.filter(([, options]) => options?.method)
    expect(writes.map(([path]) => path)).toEqual([
      '/chat-suggestions/settings',
      '/chat-suggestions/refresh',
    ])
    expect(screen.getByText('Use saved knowledge and personal preferences.')).toBeVisible()
  })

  it('reflows hard-wrapped prompt paragraphs and saves the displayed text', async () => {
    api.mockImplementation(async (path, options) => {
      if (path === '/chat-suggestions/settings')
        return (
          options?.body ?? {
            ...initial,
            prompt: 'First line\r\ncontinues here.\r\n\r\nSecond paragraph\ncontinues too.',
          }
        )
      return { status: 'ready' }
    })
    render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <SuggestedPromptsSettingsPage />
      </QueryClientProvider>
    )
    const prompt = await screen.findByLabelText('Prompt')
    const expected = 'First line continues here.\n\nSecond paragraph continues too.'
    expect(prompt).toHaveValue(expected)
    expect(api.mock.calls.some(([, options]) => options?.method === 'PUT')).toBe(false)
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() =>
      expect(api).toHaveBeenCalledWith('/chat-suggestions/settings', {
        method: 'PUT',
        body: { ...initial, prompt: expected },
      })
    )
  })

  it('keeps the draft and never refreshes when saving fails', async () => {
    api.mockImplementation(async (path, options) => {
      if (options?.method === 'PUT') throw new Error('Could not save settings')
      if (path === '/chat-suggestions/settings') return initial
      return { status: 'ready' }
    })
    render(
      <QueryClientProvider
        client={
          new QueryClient({
            defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
          })
        }
      >
        <SuggestedPromptsSettingsPage />
      </QueryClientProvider>
    )
    const prompt = await screen.findByLabelText('Prompt')
    await userEvent.clear(prompt)
    await userEvent.type(prompt, 'Keep this unsaved draft')
    await userEvent.click(screen.getByRole('button', { name: 'Save and update' }))
    expect(await screen.findByText('Could not save settings')).toBeVisible()
    expect(prompt).toHaveValue('Keep this unsaved draft')
    expect(api.mock.calls.some(([path]) => path === '/chat-suggestions/refresh')).toBe(false)
  })

  it('retains unsaved edits across page unmount and a cache refresh', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const tree = (visible: boolean) => (
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <NavigationStateProvider>
            {visible ? <SuggestedPromptsSettingsPage /> : null}
          </NavigationStateProvider>
        </MemoryRouter>
      </QueryClientProvider>
    )
    const view = render(tree(true))
    const prompt = await screen.findByLabelText('Prompt')
    await userEvent.clear(prompt)
    await userEvent.type(prompt, 'Keep my draft')
    view.rerender(tree(false))
    await act(async () => {
      await client.invalidateQueries({
        queryKey: ['chat-suggestions', 'settings', 'isolated-settings-user'],
      })
    })
    view.rerender(tree(true))
    expect(screen.getByLabelText('Prompt')).toHaveValue('Keep my draft')
    expect(api.mock.calls.some(([, options]) => options?.method === 'PUT')).toBe(false)
  })
})
