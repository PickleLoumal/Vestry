import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'
import { MemorySourceDialogView } from './MemorySourceDialogView'
const { fetcher } = vi.hoisted(() => ({ fetcher: vi.fn() }))
vi.mock('@/shared/api/fetcher', () => ({ customFetch: fetcher }))
afterEach(cleanup)

it('uses the session name and icon as its heading, with the reference label as supporting text', async () => {
  fetcher.mockResolvedValue({ titles: { discussion: '订阅与分期' } })
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  const { container } = render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <MemorySourceDialogView
          source={{
            path: 'sessions/discussion.jsonl',
            label: '助手对订阅分档的解释',
            line_start: 1,
            line_end: 1,
          }}
          content={JSON.stringify({
            payload: {
              role: 'assistant',
              content: '## 方案\n\n正文\n\n|项目|金额|\n|---|---|\n|订阅|20|',
            },
          })}
          isPending={false}
          isError={false}
          onClose={vi.fn()}
          onRetry={vi.fn()}
          errorMessage="Unavailable"
        />
      </MemoryRouter>
    </QueryClientProvider>
  )
  const heading = await screen.findByRole('heading', { name: '订阅与分期' })
  expect(within(heading).getByRole('link')).toHaveAttribute('href', '/chat?session=discussion')
  expect(heading.querySelector('svg')).not.toBeNull()
  expect(screen.getByText('助手对订阅分档的解释').tagName).toBe('P')
  expect(screen.getByRole('heading', { name: '方案' })).toHaveClass('vestry-markdown-heading')
  expect(screen.getByRole('table')).toHaveClass('vestry-data-table')
  expect(container.querySelector('.prose')).toBeNull()
})
