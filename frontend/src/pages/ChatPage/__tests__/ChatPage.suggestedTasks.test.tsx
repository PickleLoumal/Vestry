import { fireEvent, render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('react-router', () => ({
  useOutletContext: () => ({
    chatHistoryOpen: false,
    setChatHistoryOpen: vi.fn(),
    setChatSessionApi: vi.fn(),
  }),
}))

vi.mock('framer-motion', () => {
  const motion = new Proxy(
    {},
    {
      get:
        () =>
        ({ children, ...props }: { children?: ReactNode }) => <div {...props}>{children}</div>,
    }
  )

  return {
    motion,
    // biome-ignore lint/style/useNamingConvention: mock must match the framer-motion export.
    AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>,
    // biome-ignore lint/style/useNamingConvention: mock must match the framer-motion export.
    LayoutGroup: ({ children }: { children?: ReactNode }) => <>{children}</>,
    useReducedMotion: () => false,
  }
})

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

const suggestedTaskMocks = vi.hoisted(() => ({
  pickRandomSuggestedTasks: vi.fn(() => [
    {
      id: 'morning-brief',
      title: 'Generate a market brief for tomorrow morning.',
      prompt: 'Full analyst prompt for the morning brief.',
      nodes: 2,
    },
    {
      id: 'indicator-calculator',
      title: 'Build a reusable technical indicator calculator.',
      prompt: 'Full analyst prompt for the indicator calculator.',
      nodes: 2,
    },
    {
      id: 'trade-schema',
      title: 'Organize my trading journal fields.',
      prompt: 'Full analyst prompt for the trading schema.',
      nodes: 1,
    },
  ]),
}))

const controllerMocks = vi.hoisted(() => ({
  handleSend: vi.fn(async () => undefined),
}))

vi.mock('../suggestedTasks', () => ({
  pickRandomSuggestedTasks: suggestedTaskMocks.pickRandomSuggestedTasks,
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

  it('renders the muted Vestry logo and shuffled launch pills above the composer', () => {
    render(<ChatPage />)

    expect(screen.queryByText('Try asking something like…')).not.toBeInTheDocument()
    expect(screen.getByTestId('new-chat-logo')).toBeInTheDocument()
    expect(screen.getByText('Generate a market brief for tomorrow morning.')).toBeInTheDocument()
    expect(screen.getByText('Build a reusable technical indicator calculator.')).toBeInTheDocument()
    expect(screen.getByText('Organize my trading journal fields.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Shuffle' })).toBeInTheDocument()
    expect(suggestedTaskMocks.pickRandomSuggestedTasks).toHaveBeenCalledWith(4)
  })

  it('injects the suggested task prompt when a pill is clicked', () => {
    render(<ChatPage />)

    fireEvent.click(screen.getByText('Build a reusable technical indicator calculator.'))

    const input = screen.getByLabelText('chat-input') as HTMLInputElement
    expect(input.value).toBe('Full analyst prompt for the indicator calculator.')
  })

  it('sends an unchanged authored suggestion with explicit Financial Mission intent', () => {
    controllerMocks.handleSend.mockClear()
    render(<ChatPage />)

    fireEvent.click(screen.getByText('Build a reusable technical indicator calculator.'))
    fireEvent.click(screen.getByRole('button', { name: 'send' }))

    expect(controllerMocks.handleSend).toHaveBeenCalledWith({
      query: 'Full analyst prompt for the indicator calculator.',
      mentions: [],
      images: [],
      financialMissionIntent: {
        mode: 'required',
        sourceId: 'indicator-calculator',
        expectedNodes: 2,
      },
    })
  })

  it('does not send Mission intent after the authored suggestion is edited', () => {
    controllerMocks.handleSend.mockClear()
    render(<ChatPage />)

    fireEvent.click(screen.getByText('Build a reusable technical indicator calculator.'))
    fireEvent.change(screen.getByLabelText('chat-input'), {
      target: { value: 'A changed prompt.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'send' }))

    expect(controllerMocks.handleSend).toHaveBeenCalledWith({
      query: 'A changed prompt.',
      mentions: [],
      images: [],
    })
  })

  it('clears an authored suggestion Mission without clearing its composer text', () => {
    controllerMocks.handleSend.mockClear()
    render(<ChatPage />)

    fireEvent.click(screen.getByText('Build a reusable technical indicator calculator.'))
    fireEvent.click(screen.getByRole('button', { name: 'Clear Mission' }))

    expect(screen.getByLabelText('chat-input')).toHaveValue(
      'Full analyst prompt for the indicator calculator.'
    )
    fireEvent.click(screen.getByRole('button', { name: 'send' }))
    expect(controllerMocks.handleSend).toHaveBeenCalledWith({
      query: 'Full analyst prompt for the indicator calculator.',
      mentions: [],
      images: [],
    })
  })
})
