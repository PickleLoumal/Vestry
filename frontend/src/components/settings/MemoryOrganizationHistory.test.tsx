import type { FileDiffMetadata } from '@pierre/diffs'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { expect, it, vi } from 'vitest'
const api = vi.hoisted(() => vi.fn())
vi.mock('@/lib/userClient', () => ({ userClient: { get: api } }))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'isolated-memory-user' } }),
}))
vi.mock('@pierre/diffs/react', () => ({
  FileDiff: ({ fileDiff, options }: { fileDiff: FileDiffMetadata; options: object }) => (
    <div data-testid="memory-diff-renderer" data-options={JSON.stringify(options)}>
      {fileDiff.additionLines.join('')}
    </div>
  ),
}))
import { MemoryOrganizationHistory } from './MemoryOrganizationHistory'

const patch = [
  'diff --git a/knowledge/profile/writing.md b/knowledge/profile/writing.md',
  '--- a/knowledge/profile/writing.md',
  '+++ b/knowledge/profile/writing.md',
  '@@ -1 +1 @@',
  '-Short prose',
  '+Concise Chinese prose',
  '',
].join('\n')

it('shows each published topic change and its actual text difference', async () => {
  api.mockResolvedValue([
    {
      id: 'run-one',
      started_at: 1791700000,
      updated_at: 1791700100,
      stage: 'completed',
      detail: 'Memory organized',
      changes: [
        {
          id: 'profile/writing',
          title: 'Writing preferences',
          kind: 'updated',
          diff: patch,
          sources_added: 1,
          sources_removed: 0,
        },
      ],
    },
  ])
  render(
    <MemoryRouter>
      <QueryClientProvider client={new QueryClient()}>
        <MemoryOrganizationHistory updating={false} />
      </QueryClientProvider>
    </MemoryRouter>
  )
  const trigger = await screen.findByRole('button', { name: /1 file changed/ })
  expect(screen.queryByTestId('memory-diff-renderer')).not.toBeInTheDocument()
  const user = userEvent.setup()
  expect(trigger).toHaveAttribute('aria-expanded', 'false')
  await user.click(trigger)
  expect(trigger).toHaveAttribute('aria-expanded', 'true')
  const renderer = await screen.findByTestId('memory-diff-renderer')
  expect(renderer).toHaveTextContent('Concise Chinese prose')
  expect(JSON.parse(renderer.dataset.options ?? '{}')).toMatchObject({
    diffStyle: 'unified',
    diffIndicators: 'bars',
    disableFileHeader: true,
    overflow: 'scroll',
  })
  expect(within(trigger).getByText('+1')).toBeVisible()
  expect(within(trigger).getByText('−1')).toBeVisible()
  expect(screen.queryByText(/Sources:/)).not.toBeInTheDocument()
  const content = document.getElementById(trigger.getAttribute('aria-controls') ?? '')
  expect(content?.querySelectorAll('[aria-expanded]')).toHaveLength(0)
  expect(screen.getByRole('link', { name: 'Writing preferences' })).toHaveAttribute(
    'href',
    '/memory?topic=profile%2Fwriting'
  )
  const copy = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
  await user.click(screen.getByRole('button', { name: 'Copy changes for Writing preferences' }))
  expect(copy).toHaveBeenCalledWith(patch)
  await user.click(trigger)
  expect(trigger).toHaveAttribute('aria-expanded', 'false')
  expect(content).toHaveAttribute('inert')
  await waitFor(() => expect(screen.queryByTestId('memory-diff-renderer')).not.toBeInTheDocument())
})

it('shows recovered revisions with the same concise file summary', async () => {
  api.mockResolvedValue([
    {
      id: 'revision:previous-commit',
      origin: 'published_revision',
      started_at: 1791700000,
      updated_at: 1791700000,
      stage: 'completed',
      detail: 'Earlier published changes. Original update details were not saved.',
      changes: [
        {
          id: 'profile/writing',
          title: 'Writing preferences',
          kind: 'added',
          diff: patch,
        },
      ],
    },
  ])
  render(
    <MemoryRouter>
      <QueryClientProvider client={new QueryClient()}>
        <MemoryOrganizationHistory updating={false} />
      </QueryClientProvider>
    </MemoryRouter>
  )
  const result = await screen.findByRole('button', { name: /1 file changed/ })
  await userEvent.setup().click(result)
  expect(
    screen.queryByText('Earlier published changes. Original update details were not saved.')
  ).not.toBeInTheDocument()
  expect(screen.queryByText(/Published update/)).not.toBeInTheDocument()
  await waitFor(() =>
    expect(screen.getByRole('link', { name: 'Writing preferences' })).toBeVisible()
  )
})

it('keeps no-change records concise and retains failure reasons', async () => {
  api.mockResolvedValue([
    {
      id: 'unchanged',
      started_at: 1791700000,
      updated_at: 1791700100,
      stage: 'completed',
      detail: 'Memory is already up to date',
      changes: [],
    },
    {
      id: 'failed',
      started_at: 1791700200,
      updated_at: 1791700300,
      stage: 'failed',
      detail: 'The memory update could not finish',
      changes: [],
    },
  ])
  render(
    <MemoryRouter>
      <QueryClientProvider client={new QueryClient()}>
        <MemoryOrganizationHistory updating={false} />
      </QueryClientProvider>
    </MemoryRouter>
  )
  const user = userEvent.setup()
  expect(await screen.findAllByText('0 files changed')).toHaveLength(2)
  expect(screen.queryByText('Memory is already up to date')).not.toBeInTheDocument()
  expect(screen.queryByText('No topics were changed.')).not.toBeInTheDocument()
  await user.click(screen.getByText('Failed'))
  await waitFor(() => expect(screen.getByText('The memory update could not finish')).toBeVisible())
})

it('expands every changed file directly and totals their actual patch lines', async () => {
  api.mockResolvedValue([
    {
      id: 'two-files',
      started_at: 1791700000,
      updated_at: 1791700100,
      stage: 'completed',
      changes: [
        { id: 'profile/writing', title: 'Writing preferences', kind: 'updated', diff: patch },
        {
          id: 'travel/plans',
          title: 'Travel plans',
          kind: 'updated',
          diff: patch.replaceAll('profile/writing', 'travel/plans'),
        },
      ],
    },
  ])
  render(
    <MemoryRouter>
      <QueryClientProvider client={new QueryClient()}>
        <MemoryOrganizationHistory updating={false} />
      </QueryClientProvider>
    </MemoryRouter>
  )
  const trigger = await screen.findByRole('button', { name: /2 files changed/ })
  expect(within(trigger).getByText('+2')).toBeInTheDocument()
  expect(within(trigger).getByText('−2')).toBeInTheDocument()
  await userEvent.setup().click(trigger)
  expect(await screen.findAllByTestId('memory-diff-renderer')).toHaveLength(2)
  await waitFor(() => expect(screen.getByRole('link', { name: 'Travel plans' })).toBeVisible())
})

it('keeps expanded history mounted during organization and background refresh failures', async () => {
  const records = [
    {
      id: 'stable-run',
      started_at: 1791700000,
      updated_at: 1791700100,
      stage: 'completed',
      changes: [
        { id: 'profile/writing', title: 'Writing preferences', kind: 'updated', diff: patch },
      ],
    },
  ]
  api.mockResolvedValue(records)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = (updating: boolean) => (
    <MemoryRouter>
      <QueryClientProvider client={client}>
        <MemoryOrganizationHistory updating={updating} />
      </QueryClientProvider>
    </MemoryRouter>
  )
  const { rerender } = render(view(false))
  await userEvent.click(await screen.findByRole('button', { name: /1 file changed/ }))
  const renderer = await screen.findByTestId('memory-diff-renderer')
  let finish!: (value: unknown) => void
  api.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve
      })
  )
  rerender(view(true))
  expect(screen.getByTestId('memory-diff-renderer')).toBe(renderer)
  expect(screen.queryByText('Loading history…')).not.toBeInTheDocument()
  finish(records)
  await waitFor(() => expect(client.isFetching()).toBe(0))
  api.mockRejectedValueOnce(new Error('temporarily offline'))
  rerender(view(false))
  expect(await screen.findByRole('alert')).toHaveTextContent('Could not refresh')
  expect(screen.getByTestId('memory-diff-renderer')).toBe(renderer)
  expect(screen.getByRole('button', { name: /1 file changed/ })).toHaveAttribute(
    'aria-expanded',
    'true'
  )
})

it('shows the public model commentary while updating and omits an invented progress sentence', async () => {
  api.mockResolvedValue([
    {
      id: 'live',
      started_at: 1791700000,
      updated_at: 1791700100,
      stage: 'organizing',
      commentary: '正在核对预算变动与原始记录。',
      changes: [],
    },
    {
      id: 'not-speaking',
      started_at: 1791700000,
      updated_at: 1791700100,
      stage: 'reviewing',
      commentary: null,
      changes: [],
    },
  ])
  render(
    <MemoryRouter>
      <QueryClientProvider client={new QueryClient()}>
        <MemoryOrganizationHistory updating />
      </QueryClientProvider>
    </MemoryRouter>
  )
  expect(await screen.findByText('正在核对预算变动与原始记录。')).toBeVisible()
  expect(screen.queryByText('Updating')).not.toBeInTheDocument()
})
