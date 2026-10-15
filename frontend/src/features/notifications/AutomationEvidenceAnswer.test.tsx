import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { expect, it, vi } from 'vitest'
import { parseAttributedAnswer } from '@vestry/runtime-contracts'
import fixture from '@/components/widgets/__fixtures__/money-presentation.json'
import type { AutomationAttempt, AutomationRunResult } from '@/features/automations/types'
import type { SessionHistoryItem } from '@/pages/ChatPage/chatStreamUtils'
import { automationAnswerFromHistory, AutomationEvidenceAnswer } from './AutomationEvidenceAnswer'

const { fetcher } = vi.hoisted(() => ({ fetcher: vi.fn() }))
vi.mock('@/shared/api', () => ({ customFetch: fetcher }))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'owner', authenticated: true } }),
}))
const answer = parseAttributedAnswer(fixture.monthly)
const row: SessionHistoryItem = {
  id: 'interaction',
  query: 'Report',
  created_at: '2026-10-01T00:00:00Z',
  success: true,
  ...answer,
}
const attempt = {
  session_id: answer.attribution.session_id,
  chat_run_id: answer.attribution.run_id,
} as AutomationAttempt
const result = {
  document_id: answer.document.document_id,
  document_digest: answer.document.digest,
} as AutomationRunResult

it('uses canonical Chat history conversion and rejects a different document or run', () => {
  const message = automationAnswerFromHistory([row], attempt, result)
  expect(message.document).toEqual(answer.document)
  expect(message.attribution).toEqual(answer.attribution)
  expect(message.interactionId).toBe('interaction')
  expect(() =>
    automationAnswerFromHistory([row], attempt, { ...result, document_digest: 'b'.repeat(64) })
  ).toThrow()
  expect(() =>
    automationAnswerFromHistory([row], { ...attempt, chat_run_id: 'other' }, result)
  ).toThrow()
  expect(() => automationAnswerFromHistory([], attempt, result)).toThrow()
})

it('renders the actual evidence-aware Chat component rather than a Markdown copy', async () => {
  fetcher.mockResolvedValue([row])
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const { container } = render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <AutomationEvidenceAnswer attempt={attempt} result={result} />
      </MemoryRouter>
    </QueryClientProvider>
  )
  await screen.findByText(/Expenses:/)
  expect(container.querySelector('[data-answer-surface="canonical"]')).not.toBeNull()
  expect(container.querySelector('[data-evidence-id]')).not.toBeNull()
  client.clear()
})
