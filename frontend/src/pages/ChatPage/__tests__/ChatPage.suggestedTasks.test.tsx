import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, screen, render as testingRender, waitFor } from '@testing-library/react'
import { type ReactNode, useState } from 'react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(() =>
    new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  )
  return (
    <QueryClientProvider client={client}>
      <MemoryRouter>{children}</MemoryRouter>
    </QueryClientProvider>
  )
}
const render = (ui: ReactNode) => testingRender(ui, { wrapper: Providers })

vi.mock('react-router', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react-router')>()),
  useNavigate: () => vi.fn(),
  useOutletContext: () => ({
    chatHistoryOpen: false,
    setChatHistoryOpen: vi.fn(),
    setChatSessionApi: vi.fn(),
  }),
}))

vi.mock('@/components/ui/GradualBlur', () => ({
  default: () => null,
}))

const composerState = vi.hoisted(() => ({
  missionsEnabled: false,
  onMissionArmedChange: undefined as ((armed: boolean) => void) | undefined,
}))

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    me: {
      authenticated: true,
      id: 'user-1',
      username: 'jiajun',
      displayName: 'Alex Chen',
      capabilities: { financialMissions: composerState.missionsEnabled },
    },
  }),
}))

vi.mock('@/features/missions', () => ({
  useFinancialMission: () => ({ mission: null }),
}))

vi.mock('../TranscriptRow', () => ({
  // biome-ignore lint/style/useNamingConvention: mock must match the component export.
  TranscriptRow: () => null,
}))

vi.mock('../StructuredStrategistRow', () => ({
  // biome-ignore lint/style/useNamingConvention: mock must match the component export.
  StructuredStrategistRow: () => null,
}))

vi.mock('../ChatInput', () => ({
  // biome-ignore lint/style/useNamingConvention: mock must match the component export.
  ChatInput: ({
    input,
    setInput,
    handleSend,
    composerPlaceholderVariant,
    missionArmed,
    onMissionArmedChange,
  }: {
    input: string
    setInput: (value: string) => void
    handleSend: (payload: { query: string; mentions: [] }) => void
    composerPlaceholderVariant?: string
    missionArmed?: boolean
    onMissionArmedChange?: (armed: boolean) => void
  }) => {
    composerState.onMissionArmedChange = onMissionArmedChange
    return (
      <>
        <input
          aria-label="chat-input"
          data-placeholder-variant={composerPlaceholderVariant}
          value={input}
          onChange={(event) => setInput((event.target as HTMLInputElement).value)}
        />
        <button
          type="button"
          aria-label="send"
          onClick={() => handleSend({ query: input, mentions: [] })}
        >
          send
        </button>
        {missionArmed ? (
          <button type="button" onClick={() => onMissionArmedChange?.(false)}>
            Clear Mission
          </button>
        ) : null}
      </>
    )
  },
}))

vi.mock('../ChatPageSummary', () => ({
  // biome-ignore lint/style/useNamingConvention: mock must match the component export.
  ChatPageSummary: () => <p data-testid="chat-summary">summary text</p>,
}))

const controllerMocks = vi.hoisted(() => ({
  handleSend: vi.fn(async () => true),
  consume: vi.fn(async () => undefined),
}))
const suggestion = {
  id: 'sample',
  title: 'Review my current plan',
  prompt: 'Full personalized question with its context.',
}
vi.mock('../SuggestedPrompts', () => ({
  // biome-ignore lint/style/useNamingConvention: Component export.
  SuggestedPrompts: ({ onSelect, visible }: { onSelect: (item: typeof suggestion) => void; visible: boolean }) => visible ? (
    <button type="button" onClick={() => onSelect(suggestion)}>
      {suggestion.title}
    </button>
  ) : null,
  consumeSuggestedPrompt: controllerMocks.consume,
}))

vi.mock('../useChatPageController', async () => {
  const React = await import('react')

  return {
    useChatPageController: () => {
      const [input, setInput] = React.useState('')

      return {
        input,
        setInput,
        mentions: [],
        setMentions: vi.fn(),
        modelPreference: 'reasoning',
        setModelPreference: vi.fn(),
        sessionId: 'session-a',
        sessionRefreshTrigger: 0,
        chatHistory: [],
        historyPagination: { hasMore: false, beforeSequence: null, isLoading: false, error: null },
        loadOlderHistory: vi.fn(),
        isProcessing: false,
        isEmptySession: true,
        isEditingMessage: false,
        composerFocusKey: 0,
        abortActiveStream: vi.fn(),
        handleSend: controllerMocks.handleSend,
        handleEditMessage: vi.fn(),
        handleCancelMessageEdit: vi.fn(),
        handleRegenerate: vi.fn(),
        handleScroll: vi.fn(),
        handleUserScrollIntent: vi.fn(),
        handleSessionSelect: vi.fn(),
        handleNewSession: vi.fn(),
        handleSessionDeleted: vi.fn(),
        handleFactSelect: vi.fn(),
        handleApproveProposalGroup: vi.fn(),
        handleApproveProposalGroupItem: vi.fn(),
        handleRejectProposalGroup: vi.fn(),
        handleRejectProposalGroupItem: vi.fn(),
        handleEditProposalGroupItem: vi.fn(),
        handleMessageFeedback: vi.fn(),
        handleToolPermissionDecision: vi.fn(),
        handleAskUserQuestionSubmit: vi.fn(),
        activeMessageRef: { current: null },
        messagesEndRef: { current: null },
        tailSpacerRef: { current: null },
        scrollContainerRef: { current: null },
        scrollContentRef: { current: null },
      }
    },
  }
})

import ChatPage from '../ChatPage'

describe('ChatPage empty state composer', () => {
  it('requires input intent, preserves suggestion clicks, and hides after leaving the composer', () => {
    render(<ChatPage />)
    const input = screen.getByLabelText('chat-input')
    expect(screen.queryByText(suggestion.title)).not.toBeInTheDocument()
    fireEvent.focus(input)
    expect(screen.queryByText(suggestion.title)).not.toBeInTheDocument()
    fireEvent.pointerDown(input, { button: 0 })
    const suggestionButton = screen.getByText(suggestion.title)
    fireEvent.blur(input, { relatedTarget: suggestionButton })
    expect(suggestionButton).toBeInTheDocument()
    fireEvent.click(suggestionButton)
    expect(input).toHaveValue(suggestion.prompt)
    fireEvent.blur(input, { relatedTarget: document.body })
    expect(screen.queryByText(suggestion.title)).not.toBeInTheDocument()
    fireEvent.keyUp(input, { key: 'Tab' })
    expect(screen.getByText(suggestion.title)).toBeInTheDocument()
  })

  it('shows suggestions when typing into the automatically focused editor', () => {
    render(<ChatPage />)
    fireEvent.keyDown(screen.getByLabelText('chat-input'), { key: 'a' })
    expect(screen.getByText(suggestion.title)).toBeInTheDocument()
  })

  it('recognizes input events from composition or paste without treating shortcuts as intent', () => {
    render(<ChatPage />)
    const input = screen.getByLabelText('chat-input')
    fireEvent.keyDown(input, { key: 'k', metaKey: true })
    expect(screen.queryByText(suggestion.title)).not.toBeInTheDocument()
    fireEvent.input(input, { target: { value: '整理我的账本' } })
    expect(screen.getByText(suggestion.title)).toBeInTheDocument()
  })

  it('keeps the mission action stable across parent updates and clears the selected suggestion', async () => {
    composerState.missionsEnabled = true
    controllerMocks.consume.mockClear()
    controllerMocks.handleSend.mockClear()
    try {
      const { rerender } = render(<ChatPage />)
      const toggle = composerState.onMissionArmedChange!
      expect(toggle).toBeTypeOf('function')
      fireEvent.pointerDown(screen.getByLabelText('chat-input'), { button: 0 })
      fireEvent.click(screen.getByText(suggestion.title))
      expect(composerState.onMissionArmedChange).toBe(toggle)
      rerender(<ChatPage onInteractionStateChange={vi.fn()} />)
      expect(composerState.onMissionArmedChange).toBe(toggle)
      act(() => toggle(true))
      expect(screen.getByRole('button', { name: 'Clear Mission' })).toBeInTheDocument()
      act(() => toggle(false))
      expect(screen.queryByRole('button', { name: 'Clear Mission' })).not.toBeInTheDocument()
      expect(composerState.onMissionArmedChange).toBe(toggle)
      fireEvent.click(screen.getByRole('button', { name: 'send' }))
      await waitFor(() => expect(controllerMocks.handleSend).toHaveBeenCalled())
      expect(controllerMocks.consume).not.toHaveBeenCalled()
    } finally {
      composerState.missionsEnabled = false
    }
  })

  it('renders the shared welcome composer without the finance summary', () => {
    render(<ChatPage />)

    const input = screen.getByLabelText('chat-input')

    expect(screen.queryByTestId('chat-summary')).not.toBeInTheDocument()
    expect(input).toHaveAttribute('data-placeholder-variant', 'welcome')
  })

  it('fills the entire prompt without submitting or arming a Mission', () => {
    controllerMocks.handleSend.mockClear()
    render(<ChatPage />)
    fireEvent.pointerDown(screen.getByLabelText('chat-input'), { button: 0 })
    fireEvent.click(screen.getByText(suggestion.title))
    expect(screen.getByLabelText('chat-input')).toHaveValue(suggestion.prompt)
    expect(controllerMocks.handleSend).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: 'Shuffle' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Clear Mission' })).not.toBeInTheDocument()
  })

  it('records the exact suggestion only after sending', async () => {
    controllerMocks.handleSend.mockClear()
    controllerMocks.consume.mockClear()
    render(<ChatPage />)
    fireEvent.pointerDown(screen.getByLabelText('chat-input'), { button: 0 })
    fireEvent.click(screen.getByText(suggestion.title))
    fireEvent.click(screen.getByRole('button', { name: 'send' }))
    expect(controllerMocks.handleSend).toHaveBeenCalledWith({
      query: suggestion.prompt,
      mentions: [],
      images: [],
      files: [],
    })
    await waitFor(() => expect(controllerMocks.consume).toHaveBeenCalledWith(suggestion))
  })

  it('retains the selected suggestion after failed admission so a retry can consume it', async () => {
    controllerMocks.handleSend.mockResolvedValueOnce(false)
    controllerMocks.consume.mockClear()
    render(<ChatPage />)
    fireEvent.pointerDown(screen.getByLabelText('chat-input'), { button: 0 })
    fireEvent.click(screen.getByText(suggestion.title))
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'send' })) })
    expect(controllerMocks.consume).not.toHaveBeenCalled()
    expect(screen.getByLabelText('chat-input')).toHaveValue(suggestion.prompt)
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'send' })) })
    expect(controllerMocks.consume).toHaveBeenCalledWith(suggestion)
  })

  it('sends an edited prompt without marking the original recommendation used', async () => {
    controllerMocks.handleSend.mockClear()
    controllerMocks.consume.mockClear()
    render(<ChatPage />)
    fireEvent.pointerDown(screen.getByLabelText('chat-input'), { button: 0 })
    fireEvent.click(screen.getByText(suggestion.title))
    fireEvent.change(screen.getByLabelText('chat-input'), {
      target: { value: 'A changed prompt.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'send' }))
    await waitFor(() =>
      expect(controllerMocks.handleSend).toHaveBeenCalledWith({
        query: 'A changed prompt.',
        mentions: [],
        images: [],
        files: [],
      })
    )
    expect(controllerMocks.consume).not.toHaveBeenCalled()
  })
})
