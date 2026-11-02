import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { MessagesPluginActions, type MessagesPreferences } from './MessagesPluginActions'

const api = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), post: vi.fn() }))
vi.mock('@/lib/userClient', () => ({ userClient: api }))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'messages-owner' } }),
}))
let preferences: MessagesPreferences
beforeEach(() => {
  preferences = {
    enabled: true,
    default_tools_approval_mode: 'writes',
    tools: { read_messages: { enabled: true, approval_mode: 'prompt' } },
    read_access_policy: 'askPerChat',
    read_decisions: { 'any;-;blocked': 'alwaysDeny' },
    send_allow_all_chats: false,
    send_approved_chats: ['any;-;bank'],
  }
  api.get.mockReset().mockImplementation(async (path: string) => {
    if (path.endsWith('/permissions')) return { contacts: 'unavailable', full_disk_access: true }
    if (path.endsWith('/settings'))
      return {
        preferences: structuredClone(preferences),
        tools: [
          {
            name: 'read_messages',
            description: 'Long schema description with chat_guid and local_ref',
            read_only: true,
          },
        ],
      }
    if (path.includes('/chats?'))
      return {
        chats: [
          { chat_guid: 'any;-;bank', display_name: 'Bank alerts' },
          { chat_guid: 'any;-;blocked', display_name: 'Blocked sender' },
        ],
      }
    return { available: true, status: 'ready', detail: null }
  })
  api.post.mockReset().mockResolvedValue({ status: 'denied' })
  api.put.mockReset().mockImplementation(async (_path: string, next: MessagesPreferences) => {
    preferences = structuredClone(next)
    return preferences
  })
})
async function setup(openPermissions = true) {
  const user = userEvent.setup()
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  render(
    <QueryClientProvider client={client}>
      <MessagesPluginActions onTry={vi.fn()} />
    </QueryClientProvider>
  )
  await waitFor(() => expect(screen.getByRole('button', { name: 'Try now' })).toBeEnabled())
  if (openPermissions) {
    await user.click(screen.getByRole('button', { name: 'More actions for Messages' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Permissions' }))
    await screen.findByRole('combobox', { name: 'Reading behavior' })
  }
  return user
}
async function choose(user: ReturnType<typeof userEvent.setup>, field: string, option: string) {
  await user.click(screen.getByRole('combobox', { name: field }))
  await user.click(await screen.findByRole('button', { name: option, exact: true }))
}
describe('Messages plugin settings', () => {
  it('requests optional Contacts access only from the explicit user action', async () => {
    const user = await setup()
    expect(api.post).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Allow Contacts access' }))
    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith('/plugins/messages/permissions/contacts')
    )
    await waitFor(() => expect(api.post).toHaveBeenCalledTimes(1))
    expect(preferences.read_access_policy).toBe('askPerChat')
  })

  it('switches all reading policies while preserving saved decisions and hidden tool preferences', async () => {
    const user = await setup()
    await choose(user, 'Reading behavior', 'Allow all chats')
    await waitFor(() => expect(preferences.read_access_policy).toBe('allowAllChats'))
    expect(screen.queryByRole('button', { name: 'Add conversation' })).not.toBeInTheDocument()
    expect(
      screen.queryByRole('combobox', { name: 'Read access for Blocked sender' })
    ).not.toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Remove send permission for Bank alerts' })
    ).toBeInTheDocument()
    await choose(user, 'Reading behavior', 'Allow by default')
    await waitFor(() => expect(preferences.read_access_policy).toBe('allowUnconfiguredChats'))
    await screen.findByRole('combobox', { name: 'Read access for Blocked sender' })
    await choose(user, 'Reading behavior', 'Ask by default')
    await waitFor(() => expect(preferences.read_access_policy).toBe('askPerChat'))
    expect(preferences.read_decisions).toEqual({ 'any;-;blocked': 'alwaysDeny' })
    expect(preferences.send_allow_all_chats).toBe(false)
    expect(preferences.default_tools_approval_mode).toBe('writes')
    expect(preferences.tools).toEqual({ read_messages: { enabled: true, approval_mode: 'prompt' } })
    const dialog = screen.getByRole('dialog')
    expect(
      within(dialog).queryByText('Long schema description with chat_guid and local_ref')
    ).not.toBeInTheDocument()
    expect(within(dialog).queryByText('Tool approval')).not.toBeInTheDocument()
    expect(within(dialog).queryByText('Enable plugin')).not.toBeInTheDocument()
  })

  it('searches, adds, edits and removes a conversation decision', async () => {
    const user = await setup()
    await user.click(screen.getByRole('button', { name: 'Add conversation' }))
    fireEvent.change(screen.getByRole('searchbox', { name: 'Find a conversation' }), {
      target: { value: 'Bank' },
    })
    await user.click(screen.getByRole('button', { name: 'Find', exact: true }))
    await waitFor(() =>
      expect(api.get).toHaveBeenCalledWith('/plugins/messages/chats?query=Bank', expect.anything())
    )
    await choose(user, 'Set read permission for Bank alerts', 'Always allow')
    await waitFor(() => expect(preferences.read_decisions['any;-;bank']).toBe('alwaysAllow'))
    await choose(user, 'Read access for Bank alerts', 'Always ask')
    await waitFor(() => expect(preferences.read_decisions['any;-;bank']).toBe('ask'))
    await user.click(screen.getByRole('button', { name: 'Remove read permission for Bank alerts' }))
    await waitFor(() => expect(preferences.read_decisions['any;-;bank']).toBeUndefined())
    expect(preferences.read_access_policy).toBe('askPerChat')
  })

  it('hides saved send approvals under global sending and restores them when turned off', async () => {
    const user = await setup()
    await screen.findByRole('button', { name: 'Remove send permission for Bank alerts' })
    await user.click(screen.getByRole('switch', { name: 'Always allow sending to all chats' }))
    await waitFor(() => expect(preferences.send_allow_all_chats).toBe(true))
    expect(
      screen.queryByRole('button', { name: 'Remove send permission for Bank alerts' })
    ).not.toBeInTheDocument()
    expect(preferences.send_approved_chats).toEqual(['any;-;bank'])
    await user.click(screen.getByRole('switch', { name: 'Always allow sending to all chats' }))
    await screen.findByRole('button', { name: 'Remove send permission for Bank alerts' })
    await user.click(screen.getByRole('button', { name: 'Remove send permission for Bank alerts' }))
    await waitFor(() => expect(preferences.send_approved_chats).toEqual([]))
    expect(preferences.send_allow_all_chats).toBe(false)
    expect(preferences.read_decisions).toEqual({ 'any;-;blocked': 'alwaysDeny' })
  })

  it('disables the plugin from its action menu without changing conversation permissions', async () => {
    const user = await setup(false)
    await user.click(screen.getByRole('button', { name: 'More actions for Messages' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Disable plugin' }))
    await waitFor(() => expect(preferences.enabled).toBe(false))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(preferences.read_decisions).toEqual({ 'any;-;blocked': 'alwaysDeny' })
    expect(preferences.send_approved_chats).toEqual(['any;-;bank'])
  })
})
