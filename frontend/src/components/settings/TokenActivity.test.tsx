import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TokenActivity } from './TokenActivity'

const api = vi.hoisted(() => vi.fn())
vi.mock('@/shared/api', () => ({ customFetch: api }))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: 'owner' } }) }))
vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))
vi.mock('@/hooks/useLocalDateKey', () => ({ useLocalDateKey: () => '2026-10-11' }))

function renderActivity() {
  return render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <TokenActivity />
    </QueryClientProvider>
  )
}

describe('TokenActivity', () => {
  beforeEach(() => api.mockReset())

  it('uses canonical daily token totals for a full year and reuses them across views', async () => {
    api.mockResolvedValue({
      days: [
        {
          date: '2026-10-09',
          count: 1000,
          input_tokens: 800,
          cached_input_tokens: 700,
          output_tokens: 200,
          reasoning_tokens: 100,
        },
        { date: '2026-10-11', count: 2500 },
      ],
    })
    renderActivity()
    expect(await screen.findByLabelText('2.5K tokens · Oct 11, 2026')).toBeVisible()
    expect(api).toHaveBeenCalledWith(
      '/ai/usage/activity?start_date=2025-10-12&end_date=2026-10-11',
      {},
      expect.any(AbortSignal)
    )
    expect(screen.getByLabelText('1K tokens · Oct 9, 2026')).toBeInTheDocument()
    const zero = screen.getByLabelText('0 tokens · Oct 10, 2026')
    expect(zero.querySelector('[data-level]')).toHaveAttribute('data-level', '0')
    const peak = screen.getByLabelText('2.5K tokens · Oct 11, 2026')
    expect(peak.querySelector('[data-level]')).toHaveAttribute('data-level', '4')
    await userEvent.hover(peak)
    expect(await screen.findByRole('tooltip')).toHaveTextContent('2.5K tokens · Oct 11, 2026')
    await userEvent.unhover(peak)
    await userEvent.click(screen.getByRole('button', { name: 'Weekly' }))
    expect(screen.getByLabelText('2.5K tokens · Week of Oct 11, 2026')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Cumulative' }))
    expect(screen.getByLabelText('3.5K tokens · Through week of Oct 11, 2026')).toBeInTheDocument()
    expect(api).toHaveBeenCalledTimes(1)
  })

  it('keeps failed reads distinct from zero usage and supports retry', async () => {
    api.mockRejectedValueOnce(new Error('offline')).mockResolvedValue({ days: [] })
    renderActivity()
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Could not load token activity')
    expect(screen.queryByRole('img', { name: 'Token activity' })).not.toBeInTheDocument()
    await userEvent.click(within(alert).getByRole('button', { name: 'Retry' }))
    expect(await screen.findByLabelText('0 tokens · Oct 11, 2026')).toBeVisible()
  })
})
