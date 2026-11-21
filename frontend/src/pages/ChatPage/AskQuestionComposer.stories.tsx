import type { ChatFileAttachment, ChatImageAttachment } from '@/components/chat/chatTurnQueue'
import { DEMO_ASK_QUESTION } from '@/components/landing/mockData'
import { AskQuestionCard } from '@/components/tool-permission/AskQuestionCard'
import type { ToolPermissionState } from '@/components/tool-permission/types'
import type { Meta, StoryObj } from '@storybook/react-vite'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import { ChatInput } from './ChatInput'
import type { ChatMention } from './mentions/types'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
      staleTime: Number.POSITIVE_INFINITY,
    },
  },
})

function AskQuestionComposerPreview() {
  const [permission, setPermission] = useState<ToolPermissionState>(() => ({
    ...DEMO_ASK_QUESTION,
    arguments: { ...DEMO_ASK_QUESTION.arguments },
  }))
  const [input, setInput] = useState('')
  const [images, setImages] = useState<ChatImageAttachment[]>([])
  const [files, setFiles] = useState<ChatFileAttachment[]>([])
  const [mentions, setMentions] = useState<ChatMention[]>([])
  const [model, setModel] = useState('glm-5.2-effort-high')

  const resolveQuestion = (answers: Record<string, string>) => {
    setPermission((current) => ({
      ...current,
      decision: 'allow',
      status: 'allowed',
      arguments: {
        ...current.arguments,
        answers,
      },
    }))
  }

  return (
    <QueryClientProvider client={queryClient}>
      <div className="vestry-compact-typography vestry-chat-typography vestry-text-primary relative h-screen min-h-[720px] overflow-hidden bg-white [font-family:var(--font-family-sans)] selection:bg-zinc-900 selection:text-white">
        <div
          className="pointer-events-none absolute inset-x-0 bottom-0 z-50 isolate flex flex-col items-center px-8 pt-20 pb-4 md:px-16"
          data-testid="ask-question-composer-preview"
        >
          <div
            className="pointer-events-none absolute inset-0 z-0 bg-gradient-to-t from-white via-white/95 to-transparent"
            aria-hidden
          />
          <div className="pointer-events-none relative z-[1] flex w-full max-w-3xl flex-col">
            <div className="pointer-events-auto relative z-[1] w-full">
              <div
                data-testid="pending-question-dock"
                className="mx-auto mb-2 max-h-[min(34rem,calc(100vh-12rem))] w-full max-w-[700px] overflow-y-auto"
              >
                <AskQuestionCard
                  permission={permission}
                  className="w-full"
                  onSubmit={resolveQuestion}
                  onSkip={resolveQuestion}
                />
              </div>
              <ChatInput
                images={images}
                setImages={setImages}
                files={files}
                setFiles={setFiles}
                input={input}
                setInput={setInput}
                mentions={mentions}
                setMentions={setMentions}
                isProcessing={false}
                handleSend={() => undefined}
                onStopGeneration={() => undefined}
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
  title: 'Chat/Ask Question + Input',
  component: AskQuestionCard,
  parameters: {
    layout: 'fullscreen',
    controls: { disable: true },
  },
} satisfies Meta<typeof AskQuestionCard>

export default meta
type Story = StoryObj<typeof meta>

export const Pending: Story = {
  render: () => <AskQuestionComposerPreview />,
}
