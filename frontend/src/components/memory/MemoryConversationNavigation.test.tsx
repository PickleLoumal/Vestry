import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { expect, it, vi } from 'vitest'
import { MemoryContent } from './MemoryContent'
import { MemoryTopicBody } from './MemoryTopicView'

const sessionId = 'past-conversation'
// Recently updated topics store a source-file path with a line fragment.
const body = `[原始对话](sessions/${sessionId}.jsonl#L2-L3)`

function Conversation() {
  const location = useLocation()
  return (
    <output aria-label="Opened conversation">
      {new URLSearchParams(location.search).get('session')}
    </output>
  )
}

it.each(['topic', 'revision', 'preview'] as const)(
  'opens a stored conversation link through the Chat route from a Memory %s',
  (surface) => {
    render(
      <MemoryRouter initialEntries={['/memory?topic=finance/installments']}>
        <Routes>
          <Route
            path="/memory"
            element={
              surface === 'preview' ? (
                <MemoryContent content={body} path="knowledge/finance/installments.md" />
              ) : (
                <MemoryTopicBody
                  page={{ body, sources: [] }}
                  previousBody={surface === 'revision' ? `${body}\n\nOld detail.` : undefined}
                  pages={[]}
                  onOpenTopic={vi.fn()}
                  onOpenSource={vi.fn()}
                />
              )
            }
          />
          <Route path="/chat" element={<Conversation />} />
        </Routes>
      </MemoryRouter>
    )
    const link = screen.getByRole('link', { name: '原始对话' })
    expect(link).toHaveAttribute('href', `/chat?session=${sessionId}`)
    fireEvent.click(link)
    expect(screen.getByLabelText('Opened conversation')).toHaveTextContent(sessionId)
  }
)
