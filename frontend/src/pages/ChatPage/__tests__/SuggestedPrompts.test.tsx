import type { ChatSuggestionsResponse } from '@/shared/api/generated/model'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { SuggestedPrompts, consumeSuggestedPrompt } from '../SuggestedPrompts'
import { FALLBACK_SUGGESTED_PROMPTS } from '../suggestedPromptFallbacks'

const mocks = vi.hoisted(() => ({ actor: 'alice', fetch: vi.fn() }))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: mocks.actor } }) }))
vi.mock('@/shared/api', () => ({ customFetch: mocks.fetch }))

function ready(prefix = 'Personal', count = 3): ChatSuggestionsResponse {
  return {
    status: 'ready',
    // biome-ignore lint/style/useNamingConvention: API wire field.
    expires_at: new Date(Date.now() + 3600000).toISOString(),
    items: Array.from({ length: count }, (_, i) => ({
      id: `${prefix}${i}`,
      title: `${prefix} question ${i}`,
      prompt: `${prefix} question ${i}`,
    })),
  }
}
function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const onSelect = vi.fn()
  const view = (paused = false, visible = true) => (
    <QueryClientProvider client={client}>
      <SuggestedPrompts onSelect={onSelect} paused={paused} visible={visible} />
    </QueryClientProvider>
  )
  return { client, onSelect, view, ...render(view()) }
}
beforeEach(() => {
  mocks.actor = 'alice'
  mocks.fetch.mockReset()
})

afterEach(() => vi.useRealTimers())

describe('Suggested prompts availability and ownership', () => {
  it('keeps the cached batch ready while hidden and restores the existing animated rows on intent', async () => {
    mocks.fetch.mockResolvedValue(ready())
    const { rerender, view, onSelect } = setup()
    await screen.findByText('Personal question 0')
    rerender(view(false, false))
    expect(screen.queryByLabelText('Suggested prompts')).not.toBeInTheDocument()
    rerender(view(false, true))
    fireEvent.click(screen.getByText('Personal question 0'))
    expect(onSelect).toHaveBeenCalledWith(ready().items?.[0])
    expect(mocks.fetch).toHaveBeenCalledTimes(1)
  })

  it('shows clearly labeled examples only for the first pending batch', async () => {
    const status = 'pending'
    mocks.fetch.mockResolvedValue({ status, items: [] })
    const { onSelect } = setup()
    fireEvent.click(await screen.findByText(FALLBACK_SUGGESTED_PROMPTS[0].title))
    expect(onSelect).toHaveBeenCalledWith(FALLBACK_SUGGESTED_PROMPTS[0])
    expect(screen.getByText('Try a question')).toBeInTheDocument()
    await waitFor(() => expect(mocks.fetch).toHaveBeenCalledTimes(1))
    expect(screen.queryByText(/Suggestions are unavailable/)).not.toBeInTheDocument()
    expect(mocks.fetch.mock.calls[0][1]).not.toHaveProperty('method', 'POST')
  })
  it('does not invent recommendations after an HTTP failure', async () => {
    mocks.fetch.mockRejectedValue(new Error('service offline'))
    const { client } = setup()
    await waitFor(() =>
      expect(client.getQueryState(['chat-suggestions', 'alice'])?.status).toBe('error')
    )
    expect(screen.queryByLabelText('Suggested prompts')).not.toBeInTheDocument()
  })
  it('replaces fallback after recovery, defers updates during interaction, and displays five', async () => {
    mocks.fetch.mockResolvedValue({ status: 'pending', items: [] })
    const { client, onSelect } = setup()
    await waitFor(() =>
      expect(client.getQueryState(['chat-suggestions', 'alice'])?.status).toBe('success')
    )
    act(() => client.setQueryData(['chat-suggestions', 'alice'], ready('Personal', 7)))
    expect(await screen.findByText('Personal question 0')).toBeInTheDocument()
    expect(screen.queryByText('Personal question 6')).not.toBeInTheDocument()
    expect(screen.queryByText('View all')).not.toBeInTheDocument()
    expect(screen.getAllByRole('button')).toHaveLength(5)
    fireEvent.click(screen.getByText('Personal question 4'))
    expect(onSelect).toHaveBeenCalledWith(ready('Personal', 7).items?.[4])
    fireEvent.mouseEnter(screen.getByLabelText('Suggested prompts'))
    act(() => client.setQueryData(['chat-suggestions', 'alice'], ready('New')))
    expect(screen.getByText('Personal question 0')).toBeInTheDocument()
    expect(screen.queryByText('New question 0')).not.toBeInTheDocument()
    fireEvent.mouseLeave(screen.getByLabelText('Suggested prompts'))
    expect(await screen.findByText('New question 0')).toBeInTheDocument()
  })
  it('rotates five at a time and pauses while pointing, focusing, or composing', async () => {
    mocks.fetch.mockResolvedValue(ready('Personal', 8))
    const { rerender, view } = setup()
    await screen.findByText('Personal question 0')
    vi.useFakeTimers()
    fireEvent.mouseEnter(screen.getByLabelText('Suggested prompts'))
    act(() => vi.advanceTimersByTime(20_000))
    expect(screen.queryByText('Personal question 5')).not.toBeInTheDocument()
    fireEvent.mouseLeave(screen.getByLabelText('Suggested prompts'))
    act(() => vi.advanceTimersByTime(20_000))
    expect(screen.getAllByRole('button').map((button) => button.textContent)).toEqual([
      'Personal question 5',
      'Personal question 6',
      'Personal question 7',
      'Personal question 0',
      'Personal question 1',
    ])
    fireEvent.focus(screen.getByText('Personal question 5'))
    act(() => vi.advanceTimersByTime(20_000))
    expect(screen.getAllByRole('button')[0]).toHaveTextContent('Personal question 5')
    fireEvent.blur(screen.getByText('Personal question 5'))
    rerender(view(true))
    act(() => vi.advanceTimersByTime(20_000))
    expect(screen.getAllByRole('button')[0]).toHaveTextContent('Personal question 5')
  })
  it.each(['ready', 'pending', 'unavailable'])(
    'uses the last saved batch after expiry while %s',
    async (status) => {
      const saved = ready()
      saved.expires_at = '2020-01-01T00:00:00Z'
      saved.status = status
      mocks.fetch.mockResolvedValue(saved)
      const { client, onSelect } = setup()
      fireEvent.click(await screen.findByText('Personal question 0'))
      expect(onSelect).toHaveBeenCalledWith(saved.items?.[0])
      expect(screen.queryByText(FALLBACK_SUGGESTED_PROMPTS[0].title)).not.toBeInTheDocument()
      mocks.fetch.mockRejectedValue(new Error('offline'))
      await act(async () => {
        await client.refetchQueries({ queryKey: ['chat-suggestions', 'alice'] })
      })
      expect(screen.getByText('Personal question 0')).toBeInTheDocument()
      expect(screen.queryByText(FALLBACK_SUGGESTED_PROMPTS[0].title)).not.toBeInTheDocument()
    }
  )
  it('replaces stale personalized topics after a successful empty research batch', async () => {
    mocks.fetch.mockResolvedValue(ready())
    const { client } = setup()
    expect(await screen.findByText('Personal question 0')).toBeInTheDocument()
    mocks.fetch.mockResolvedValue({ ...ready(), items: [], status: 'ready' })
    await act(async () => {
      await client.refetchQueries({ queryKey: ['chat-suggestions', 'alice'] })
    })
    await waitFor(() =>
      expect(screen.queryByLabelText('Suggested prompts')).not.toBeInTheDocument()
    )
    expect(screen.queryByText('Personal question 0')).not.toBeInTheDocument()
  })

  it.each(['pending', 'unavailable'])(
    'keeps an empty published batch empty while %s',
    async (status) => {
      mocks.fetch.mockResolvedValue({
        ...ready(),
        items: [],
        status,
        // biome-ignore lint/style/useNamingConvention: API wire field.
        generated_at: '2026-10-31T10:00:00Z',
      })
      const { client } = setup()
      await waitFor(() =>
        expect(client.getQueryState(['chat-suggestions', 'alice'])?.status).toBe('success')
      )
      expect(screen.queryByLabelText('Suggested prompts')).not.toBeInTheDocument()
    }
  )

  it('hides legacy long-request rows until their replacement is generated', async () => {
    const saved = ready()
    saved.items[0].title = 'Old short title'
    saved.items[0].prompt = 'The exact question that will be sent'
    mocks.fetch.mockResolvedValue(saved)
    const { onSelect } = setup()
    await screen.findByText(saved.items[1].prompt)
    expect(screen.queryByText(saved.items[0].prompt)).not.toBeInTheDocument()
    expect(screen.queryByText('Old short title')).not.toBeInTheDocument()
    expect(onSelect).not.toHaveBeenCalled()
  })

  it('reads the database before choosing generic prompts on a first visit', async () => {
    let resolve: (value: ChatSuggestionsResponse) => void = () => undefined
    mocks.fetch.mockReturnValue(
      new Promise<ChatSuggestionsResponse>((done) => {
        resolve = done
      })
    )
    setup()
    expect(screen.queryByText(FALLBACK_SUGGESTED_PROMPTS[0].title)).not.toBeInTheDocument()
    await act(async () => {
      resolve({ ...ready(), status: 'pending' })
    })
    expect(await screen.findByText('Personal question 0')).toBeInTheDocument()
  })
  it("never carries one user's frozen batch to another user", async () => {
    mocks.fetch.mockResolvedValue(ready('Alice'))
    const { rerender, view } = setup()
    await screen.findByText('Alice question 0')
    mocks.actor = 'bob'
    mocks.fetch.mockResolvedValue({ status: 'unavailable', items: [] })
    rerender(view())
    expect(screen.queryByText('Alice question 0')).not.toBeInTheDocument()
    await waitFor(() =>
      expect(screen.queryByLabelText('Suggested prompts')).not.toBeInTheDocument()
    )
  })
  it('honors disabling the feature rather than showing fallback', async () => {
    mocks.fetch.mockResolvedValue({ status: 'disabled', items: [] })
    setup()
    await waitFor(() =>
      expect(screen.queryByLabelText('Suggested prompts')).not.toBeInTheDocument()
    )
  })
  it('does not send synthetic fallback identifiers to the database', async () => {
    await consumeSuggestedPrompt(FALLBACK_SUGGESTED_PROMPTS[0])
    expect(mocks.fetch).not.toHaveBeenCalled()
    const item = ready().items[0]
    await consumeSuggestedPrompt(item)
    expect(mocks.fetch).toHaveBeenCalledWith('/chat-suggestions/consumed', {
      method: 'POST',
      body: item,
    })
  })
})
