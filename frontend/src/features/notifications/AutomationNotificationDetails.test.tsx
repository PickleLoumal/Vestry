import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { AutomationNotificationDetails } from './AutomationNotificationDetails'
import type { Notification } from '@/shared/api/generated/model'
const { listRuns } = vi.hoisted(() => ({ listRuns: vi.fn() }))
vi.mock('@/features/automations/api', () => ({ listAutomationRuns: listRuns }))
vi.mock('@/features/automations/hooks', () => ({
  automationKeys: { runs: (id: string) => ['automations', 'runs', id] },
  useAutomation: () => ({ data: { name: 'Weekly CFO' } }),
}))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: 'owner', authenticated: true } }) }))
it('renders the selected run result without a conversation link', async () => {
  listRuns.mockResolvedValue([{ id: 'run-older', trigger: 'scheduled', attempts: [{ session_id: 'session-older', started_at: '2026-10-01T00:00:00Z', completed_at: '2026-10-01T00:01:00Z' }], result: { title: 'October report', full_text: '## Spending\nDining decreased.' } }])
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><MemoryRouter><TooltipProvider><AutomationNotificationDetails item={{
    source_id: 'automation', event_key: 'automation:run-older:succeeded',
    title: 'Weekly CFO', body: 'Summary', severity: 'info', occurred_at: '2026-10-01T00:01:00Z',
  } as Notification} /></TooltipProvider></MemoryRouter></QueryClientProvider>)
  expect(await screen.findByRole('heading', { name: 'October report' })).toBeInTheDocument()
  expect(listRuns).toHaveBeenCalledWith('automation', 'run-older', expect.any(AbortSignal))
  expect(screen.queryByRole('link', { name: 'View conversation' })).not.toBeInTheDocument()
  client.clear()
})
