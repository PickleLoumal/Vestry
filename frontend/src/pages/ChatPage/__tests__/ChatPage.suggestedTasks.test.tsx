import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('react-router', () => ({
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

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    me: { authenticated: true, id: 'user-1', username: 'jiajun', displayName: 'Alex Chen' },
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
  }) => (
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
  ),
}))

vi.mock('../ChatPageSummary', () => ({
  // biome-ignore lint/style/useNamingConvention: mock must match the component export.
  ChatPageSummary: () => <p data-testid="chat-summary">summary text</p>,
}))

const controllerMocks = vi.hoisted(() => ({
  handleSend: vi.fn(async () => undefined),
  consume: vi.fn(async () => undefined),
}))
const suggestion = {
  id: 'sample',
  title: 'Review my current plan',
  prompt: 'Full personalized question with its context.',
}
vi.mock('../SuggestedPrompts', () => ({
  // biome-ignore lint/style/useNamingConvention: Component export.
  SuggestedPrompts: ({ onSelect }: { onSelect: (item: typeof suggestion) => void }) => (
    <button type="button" onClick={() => onSelect(suggestion)}>
      {suggestion.title}
    </button>
  ),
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
  it('renders the shared welcome composer without the finance summary', () => {
    render(<ChatPage />)

    const input = screen.getByLabelText('chat-input')

    expect(screen.queryByTestId('chat-summary')).not.toBeInTheDocument()
    expect(input).toHaveAttribute('data-placeholder-variant', 'welcome')
  })

  it('fills the entire prompt without submitting or arming a Mission', () => {
    controllerMocks.handleSend.mockClear()
    render(<ChatPage />)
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

  it('sends an edited prompt without marking the original recommendation used', async () => {
    controllerMocks.handleSend.mockClear()
    controllerMocks.consume.mockClear()
    render(<ChatPage />)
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
