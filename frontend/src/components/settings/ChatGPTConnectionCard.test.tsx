import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ChatGPTConnectionCard } from './ChatGPTConnectionCard'

const state = vi.hoisted(() => ({
  owner: 'owner-a',
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  delete: vi.fn(),
}))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: state.owner } }) }))
vi.mock('@/lib/userClient', async (original) => ({
  ...(await original<typeof import('@/lib/userClient')>()),
  userClient: { get: state.get, post: state.post, put: state.put, delete: state.delete },
}))

const profile = {
  id: 'profile-a',
  label: 'Person',
  email: 'person@example.test',
  status: 'connected',
  sharing: true,
  verification_pending: false,
}

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = () => (
    <QueryClientProvider client={client}>
      <ChatGPTConnectionCard />
    </QueryClientProvider>
  )
  return { ...render(view()), client, view }
}

describe('ChatGPT account lifecycle', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    localStorage.setItem('vestry:chatgpt-plan-welcome:owner-a', 'seen')
    state.owner = 'owner-a'
    state.get.mockResolvedValue({ available: true, active_profile_id: null, profiles: [] })
    state.delete.mockResolvedValue({ remote_revocation_confirmed: true })
  })

  it('confirms plan use once per Vestry user and keeps usage management accessible', async () => {
    localStorage.removeItem('vestry:chatgpt-plan-welcome:owner-a')
    state.get.mockResolvedValue({
      available: true,
      active_profile_id: profile.id,
      profiles: [profile],
    })
    const first = mount()
    expect(await screen.findByRole('dialog')).toHaveTextContent('You’re using your ChatGPT plan')
    expect(screen.getByRole('link', { name: 'Manage usage' })).toHaveAttribute(
      'href',
      'https://chatgpt.com/settings/usage'
    )
    await userEvent.click(screen.getByRole('button', { name: 'Got it' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    first.unmount()
    mount()
    await screen.findByText('Person · Active')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('starts a browser sign-in, offers cancellation, and never stores the URL in local storage', async () => {
    state.post.mockResolvedValue({
      id: 'login-a',
      authorization_url: 'https://auth.openai.com/authorize?state=test',
    })
    state.get.mockImplementation(async (url) =>
      url.includes('/login/')
        ? { id: 'login-a', status: 'pending', error: null }
        : { available: true, active_profile_id: null, profiles: [] }
    )
    const storage = vi.spyOn(Storage.prototype, 'setItem')
    const user = userEvent.setup()
    mount()
    await user.click(await screen.findByRole('button', { name: 'Continue with ChatGPT' }))
    const link = await screen.findByRole('link', { name: 'Continue in browser' })
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(state.post).toHaveBeenCalledWith('/chatgpt/login', {
      profile_id: null,
      reconsent: false,
    })
    expect(storage).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Cancel sign-in' }))
    await waitFor(() => expect(state.delete).toHaveBeenCalledWith('/chatgpt/login/login-a'))
    expect(await screen.findByRole('button', { name: 'Continue with ChatGPT' })).toBeEnabled()
    storage.mockRestore()
  })

  it('shows a safe failure from the sign-in attempt and permits restarting', async () => {
    state.post.mockResolvedValue({
      id: 'login-failed',
      authorization_url: 'https://auth.openai.com/authorize',
    })
    state.get.mockImplementation(async (url) =>
      url.includes('/login/')
        ? { id: 'login-failed', status: 'failed', error: 'access_denied' }
        : { available: true, active_profile_id: null, profiles: [] }
    )
    mount()
    await userEvent.click(await screen.findByRole('button', { name: 'Continue with ChatGPT' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Sign-in was declined')
    expect(screen.getByRole('button', { name: 'Continue with ChatGPT' })).toBeEnabled()
  })

  it('invalidates the account model catalog when switching and reports unconfirmed revocation', async () => {
    const data = { available: true, active_profile_id: 'profile-b', profiles: [profile] }
    state.get.mockImplementation(async () => data)
    state.put.mockImplementation(async () => {
      data.active_profile_id = profile.id
    })
    state.delete.mockResolvedValue({ remote_revocation_confirmed: false })
    const { client } = mount()
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Use account' }))
    await waitFor(() =>
      expect(state.put).toHaveBeenCalledWith('/chatgpt/accounts/profile-a/active')
    )
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['chatgpt', 'owner-a'] })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Disconnect' })).toBeEnabled())
    await user.click(screen.getByRole('button', { name: 'Disconnect' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Revocation could not be confirmed')
  })

  it('recovers pending identity verification and isolates data when the Vestry user changes', async () => {
    state.get.mockImplementation(async () => ({
      available: true,
      active_profile_id: null,
      profiles:
        state.owner === 'owner-a'
          ? [{ ...profile, status: 'pending', sharing: false, verification_pending: true }]
          : [],
    }))
    state.put.mockResolvedValue({})
    const { rerender, view } = mount()
    await userEvent.click(await screen.findByRole('button', { name: 'Verify connection' }))
    expect(state.put).toHaveBeenCalledWith('/chatgpt/accounts/profile-a/active')
    state.owner = 'owner-b'
    rerender(view())
    expect(await screen.findByRole('button', { name: 'Continue with ChatGPT' })).toBeEnabled()
    expect(screen.queryByText('Person')).not.toBeInTheDocument()
  })

  it('explains local availability without offering a nonfunctional login on hosted deployments', async () => {
    state.get.mockResolvedValue({ available: false, active_profile_id: null, profiles: [] })
    mount()
    expect(
      await screen.findByText('Connect your ChatGPT account in the Vestry desktop app.')
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Continue with ChatGPT' })).not.toBeInTheDocument()
  })
})
