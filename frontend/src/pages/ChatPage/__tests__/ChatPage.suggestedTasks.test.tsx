import { fireEvent, render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('react-router-dom', () => ({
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
    ['AnimatePresence']: ({ children }: { children: ReactNode }) => <>{children}</>,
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

vi.mock('../TranscriptRow', () => ({
  ['TranscriptRow']: () => null,
}))

vi.mock('../StructuredStrategistRow', () => ({
  ['StructuredStrategistRow']: () => null,
}))

vi.mock('../ChatInput', () => ({
  ['ChatInput']: ({
    input,
    setInput,
  }: {
    input: string
    setInput: (value: string) => void
  }) => (
    <input
      aria-label="chat-input"
      value={input}
      onChange={(event) => setInput((event.target as HTMLInputElement).value)}
    />
  ),
}))

vi.mock('../ChatPageSummary', () => ({
  ['ChatPageSummary']: () => null,
}))

vi.mock('../useChatPageController', async () => {
  const React = await import('react')

  return {
    useChatPageController: () => {
      const [input, setInput] = React.useState('')

      return {
        input,
        setInput,
        modelPreference: 'reasoning',
        setModelPreference: vi.fn(),
        sessionId: 'session-a',
        sessionRefreshTrigger: 0,
        chatHistory: [],
        isProcessing: false,
        isEmptySession: true,
        handleSend: vi.fn(),
        handleScroll: vi.fn(),
        handleSessionSelect: vi.fn(),
        handleNewSession: vi.fn(),
        handleSessionDeleted: vi.fn(),
        handleFactSelect: vi.fn(),
        handleApproveProposalGroup: vi.fn(),
        handleRejectProposalGroup: vi.fn(),
        handleEditProposalGroupItem: vi.fn(),
        handleToolPermissionDecision: vi.fn(),
        handleAskUserQuestionSubmit: vi.fn(),
        messagesEndRef: { current: null },
        tailSpacerRef: { current: null },
        scrollContainerRef: { current: null },
      }
    },
  }
})

vi.mock('../suggestedTasks', async (importOriginal) => {
  const mod = await importOriginal<typeof import('../suggestedTasks')>()
  return {
    ...mod,
    pickRandomSuggestedTasks: vi.fn(mod.pickRandomSuggestedTasks),
  }
})

import ChatPage from '../ChatPage'
import { ALL_SUGGESTED_TASKS, pickRandomSuggestedTasks } from '../suggestedTasks'

let storage: Record<string, string> = {}

describe('ChatPage Suggested Queries', () => {
  beforeEach(() => {
    storage = {}

    vi.stubGlobal('localStorage', {
      getItem: (key: string) => (Object.hasOwn(storage, key) ? storage[key] : null),
      setItem: (key: string, value: string) => {
        storage[key] = value
      },
      removeItem: (key: string) => {
        delete storage[key]
      },
      clear: () => {
        for (const key of Object.keys(storage)) {
          delete storage[key]
        }
      },
      key: () => null,
      get length() {
        return Object.keys(storage).length
      },
    } as Storage)

    let pickCall = 0
    const firstBatch = ALL_SUGGESTED_TASKS.slice(0, 5)
    const secondBatch = ALL_SUGGESTED_TASKS.slice(5, 10)
    vi.mocked(pickRandomSuggestedTasks).mockImplementation(() => {
      pickCall += 1
      const batch = pickCall % 2 === 1 ? firstBatch : secondBatch
      return batch.map((t) => ({ ...t }))
    })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('injects the full analyst prompt when a suggested task is clicked', () => {
    render(<ChatPage />)

    fireEvent.click(screen.getByText('Could I realistically afford a Tokyo trip next month?'))

    const input = screen.getByLabelText('chat-input') as HTMLInputElement
    expect(input.value).toContain('Model a one-off HKD 30,000 Tokyo trip next month.')
    expect(input.value).not.toBe('Could I realistically afford a Tokyo trip next month?')
  })

  it('shows another random batch on remount', () => {
    const { unmount } = render(<ChatPage />)

    expect(
      screen.getByText('Could I realistically afford a Tokyo trip next month?')
    ).toBeInTheDocument()

    unmount()

    render(<ChatPage />)

    expect(
      screen.getByText('Give me a plain-language read on how my portfolio did this week.')
    ).toBeInTheDocument()
    expect(
      screen.queryByText('Could I realistically afford a Tokyo trip next month?')
    ).not.toBeInTheDocument()
  })

  it('draws a fresh random batch when the refresh control is clicked', () => {
    render(<ChatPage />)

    expect(
      screen.getByText('Could I realistically afford a Tokyo trip next month?')
    ).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Show next suggested queries' }))

    expect(
      screen.getByText('Give me a plain-language read on how my portfolio did this week.')
    ).toBeInTheDocument()
    expect(
      screen.queryByText('Could I realistically afford a Tokyo trip next month?')
    ).not.toBeInTheDocument()
  })
})
