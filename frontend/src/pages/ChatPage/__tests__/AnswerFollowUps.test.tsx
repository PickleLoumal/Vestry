import { act, fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { AnswerFollowUps, FollowUpContext } from '../AnswerFollowUps'
import type { AnswerDocument } from '@vestry/runtime-contracts'

const document: AnswerDocument = {
  schema_version: 2,
  document_id: 'answer-1',
  revision: 1,
  visibility: 'user',
  blocks: [],
  plain_text: 'Analysis',
  digest: 'a'.repeat(64),
  suggested_actions: [
    {
      kind: 'question',
      label: 'Which costs increased?',
      prompt: 'Compare the costs in this analysis.',
    },
    { kind: 'task', label: 'Build a dashboard', prompt: 'Build a dashboard from this analysis.' },
  ],
}

describe('answer follow-ups', () => {
  it('hides legacy tasks and submits a follow-up once while pending', async () => {
    let resolve!: () => void
    const send = vi.fn(
      () =>
        new Promise<void>((done) => {
          resolve = done
        })
    )
    render(
      <FollowUpContext.Provider value={{ send, disabled: false }}>
        <AnswerFollowUps document={document} complete />
      </FollowUpContext.Provider>
    )
    const buttons = screen.getAllByRole('button')
    expect(buttons).toHaveLength(1)
    expect(buttons[0]).toHaveTextContent('Which costs increased?')
    expect(screen.queryByText('Build a dashboard')).not.toBeInTheDocument()
    expect(screen.queryByText('Vestry')).not.toBeInTheDocument()
    fireEvent.click(buttons[0])
    fireEvent.click(buttons[0])
    expect(send).toHaveBeenCalledTimes(1)
    expect(send).toHaveBeenCalledWith(document.suggested_actions![0])
    expect(buttons[0]).toBeDisabled()
    await act(async () => resolve())
    expect(buttons[0]).not.toBeDisabled()
  })

  it('withholds suggestions until final completion', () => {
    render(
      <FollowUpContext.Provider value={{ send: vi.fn(), disabled: false }}>
        <AnswerFollowUps document={document} complete={false} />
      </FollowUpContext.Provider>
    )
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })
})
