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
    ['AnimatePresence']: ({ children }: { children?: ReactNode }) => <>{children}</>,
  }
})

vi.mock('@/components/ui/GradualBlur', () => ({
  default: () => null,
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
        messagesEndRef: { current: null },
        scrollContainerRef: { current: null },
      }
    },
  }
})

import ChatPage from '../ChatPage'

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
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('injects the full analyst prompt when a suggested task is clicked', () => {
    render(<ChatPage />)

    fireEvent.click(screen.getByText('Can I Afford a Tokyo Trip?'))

    const input = screen.getByLabelText('chat-input') as HTMLInputElement
    expect(input.value).toContain('Model a one-off HKD 30,000 Tokyo trip next month.')
    expect(input.value).not.toBe('Can I Afford a Tokyo Trip?')
  })

  it('rotates to the next suggested task group on remount', () => {
    const { unmount } = render(<ChatPage />)

    expect(screen.getByText('Can I Afford a Tokyo Trip?')).toBeInTheDocument()
    expect(screen.getByText('Which Accounts Need Attention?')).toBeInTheDocument()
    expect(screen.getByText('Where Did Money Go Last Month?')).toBeInTheDocument()

    unmount()

    render(<ChatPage />)

    expect(screen.getByText('What Is My Runway Right Now?')).toBeInTheDocument()
    expect(screen.getByText('Any Abnormal Expenses This Month?')).toBeInTheDocument()
    expect(screen.getByText('How Is My Portfolio This Week?')).toBeInTheDocument()
    expect(screen.queryByText('Can I Afford a Tokyo Trip?')).not.toBeInTheDocument()
  })

  it('rotates to the next suggested task group when the refresh control is clicked', () => {
    render(<ChatPage />)

    expect(screen.getByText('Can I Afford a Tokyo Trip?')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Show next suggested queries' }))

    expect(screen.getByText('What Is My Runway Right Now?')).toBeInTheDocument()
    expect(screen.queryByText('Can I Afford a Tokyo Trip?')).not.toBeInTheDocument()
  })
})
