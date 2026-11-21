import type { ChatFileAttachment, ChatImageAttachment } from '@/components/chat/chatTurnQueue'
import type { Meta, StoryObj } from '@storybook/react-vite'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'

import type { ChatQueueingPreference, ChatTurnQueueSnapshot } from '@/components/chat/chatTurnQueue'
import { ChatInput } from './ChatInput'
import type { ChatMention } from './mentions/types'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: false, staleTime: Number.POSITIVE_INFINITY },
  },
})

const initialQueue: ChatTurnQueueSnapshot = {
  activeTurnId: 'turn-active-storybook',
  startPending: false,
  pendingSteers: 1,
  queuedMessages: 1,
  interruptPending: false,
  queueingPreference: 'steer',
  pausedReason: null,
  supported: true,
  unsupportedReason: null,
  items: [
    {
      delivery: 'pendingSteer',
      pausedReason: null,
      submission: {
        clientUserMessageId: 'steer-pending',
        query: 'Use the latest account balances before you compare the scenarios.',
        mentions: [],
        model: 'glm-5.2',
        effort: 'medium',
        currentRoute: '/chat',
        createdAt: Date.parse('2026-08-09T10:20:00+08:00'),
      },
    },
    {
      delivery: 'queued',
      pausedReason: null,
      submission: {
        clientUserMessageId: 'follow-up-queued',
        query: 'Then show me the conservative case as a monthly plan.',
        mentions: [],
        model: 'glm-5.2',
        effort: 'medium',
        currentRoute: '/chat',
        createdAt: Date.parse('2026-08-09T10:20:08+08:00'),
      },
    },
  ],
}

function withQueueCounts(
  queue: ChatTurnQueueSnapshot,
  items: ChatTurnQueueSnapshot['items']
): ChatTurnQueueSnapshot {
  return {
    ...queue,
    items,
    pendingSteers: items.filter(
      (item) => item.delivery === 'pendingSteer' || item.delivery === 'acceptedSteer'
    ).length,
    queuedMessages: items.filter((item) => item.delivery === 'queued').length,
  }
}

function SteerComposerPreview() {
  const [input, setInput] = useState('Also account for the annual insurance renewal.')
  const [images, setImages] = useState<ChatImageAttachment[]>([])
  const [files, setFiles] = useState<ChatFileAttachment[]>([])
  const [mentions, setMentions] = useState<ChatMention[]>([])
  const [model, setModel] = useState('glm-5.2-effort-high')
  const [queue, setQueue] = useState<ChatTurnQueueSnapshot>(initialQueue)

  const removeItem = (clientUserMessageId: string) => {
    setQueue((current) =>
      withQueueCounts(
        current,
        current.items.filter((item) => item.submission.clientUserMessageId !== clientUserMessageId)
      )
    )
  }

  const steerItem = (clientUserMessageId: string) => {
    setQueue((current) =>
      withQueueCounts(
        current,
        current.items.map((item) =>
          item.submission.clientUserMessageId === clientUserMessageId
            ? { ...item, delivery: 'pendingSteer', pausedReason: null }
            : item
        )
      )
    )
  }

  const setPreference = (preference: ChatQueueingPreference) => {
    setQueue((current) => ({ ...current, queueingPreference: preference }))
  }

  return (
    <QueryClientProvider client={queryClient}>
      <div className="vestry-compact-typography vestry-chat-typography vestry-text-primary relative h-screen min-h-[720px] overflow-hidden bg-white [font-family:var(--font-family-sans)] selection:bg-zinc-900 selection:text-white">
        <div className="pointer-events-none absolute inset-x-0 bottom-0 z-50 isolate flex flex-col items-center px-8 pt-20 pb-4 md:px-16">
          <div
            className="pointer-events-none absolute inset-0 z-0 bg-gradient-to-t from-white via-white/95 to-transparent"
            aria-hidden
          />
          <div className="pointer-events-none relative z-[1] flex w-full max-w-3xl flex-col">
            <div className="pointer-events-auto relative z-[1] w-full">
              <ChatInput
                images={images}
                setImages={setImages}
                files={files}
                setFiles={setFiles}
                input={input}
                setInput={setInput}
                mentions={mentions}
                setMentions={setMentions}
                isProcessing
                handleSend={() => undefined}
                onStopGeneration={() =>
                  setQueue((current) => ({ ...current, interruptPending: true }))
                }
                turnQueue={queue}
                onSteerQueuedTurn={steerItem}
                onRetryQueuedTurn={steerItem}
                onDeleteQueuedTurn={removeItem}
                onEditQueuedTurn={(clientUserMessageId) => {
                  const item = queue.items.find(
                    (candidate) => candidate.submission.clientUserMessageId === clientUserMessageId
                  )
                  if (item) setInput(item.submission.query)
                  removeItem(clientUserMessageId)
                }}
                onOpenQueuedTurnInSideChat={() => undefined}
                onResumeQueuedTurns={() =>
                  setQueue((current) => ({ ...current, pausedReason: null }))
                }
                onReorderQueuedTurns={(orderedIds) =>
                  setQueue((current) => {
                    const byId = new Map(
                      current.items.map((item) => [item.submission.clientUserMessageId, item])
                    )
                    return withQueueCounts(
                      current,
                      orderedIds.flatMap((id) => {
                        const item = byId.get(id)
                        return item ? [item] : []
                      })
                    )
                  })
                }
                onQueueingPreferenceChange={setPreference}
                model={model}
                onModelChange={setModel}
                dropUp
                composerPlaceholderVariant="followUp"
              />
            </div>
          </div>
        </div>
      </div>
    </QueryClientProvider>
  )
}

const meta = {
  title: 'Chat/Composer/Steer',
  component: ChatInput,
  parameters: {
    layout: 'fullscreen',
  },
} satisfies Meta<typeof ChatInput>

export default meta

type Story = StoryObj<typeof meta>

export const ActiveTurnWithQueuedFollowUps: Story = {
  render: () => <SteerComposerPreview />,
}
