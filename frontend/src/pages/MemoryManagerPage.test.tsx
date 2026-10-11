import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryManagerPage } from './MemoryManagerPage'
import { MemorySettingsPage } from './MemorySettingsPage'
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/lib/userClient', () => ({ userClient: { get: vi.fn().mockResolvedValue([]) } }))

const state = vi.hoisted(() => ({
  data: null as any,
  error: null as Error | null,
  mutate: vi.fn(),
  refetch: vi.fn(),
  pending: false,
  fetching: false,
  variables: undefined as { rebuild?: boolean } | undefined,
}))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: 'actor' } }) }))
vi.mock('@/components/memory/ConversationSourceLink', () => ({
  ConversationSourceLink: () => <a href="/chat?session=thread">Project discussion</a>,
}))
vi.mock('@/hooks/useMemoryFiles', () => ({
  useMemoryWiki: () => ({
    data: state.data,
    isPending: false,
    isFetching: state.fetching,
    error: state.error,
    refetch: state.refetch,
  }),
  useMemoryEdit: () => ({
    mutate: state.mutate,
    reset: vi.fn(),
    isPending: state.pending,
    variables: state.variables,
    error: null,
  }),
  useMemoryFile: () => ({
    data: { content: 'Original user statement' },
    isPending: false,
    error: null,
  }),
}))
const source = {
  path: 'sessions/thread.jsonl',
  line_start: 2,
  line_end: 2,
  label: 'Project discussion',
}
const topic = (
  id: string,
  title: string,
  body: string,
  links: string[] = [],
  backlinks: string[] = []
) => ({
  id,
  title,
  summary: `${title} overview`,
  body,
  aliases: [],
  links,
  backlinks,
  sources: [source],
  updated_at: '2026-10-03T00:00:00Z',
})
function mount() {
  return render(
    <MemoryRouter>
      <MemoryManagerPage />
    </MemoryRouter>
  )
}
beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({
      matches: false,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }))
  )
  Object.defineProperty(HTMLElement.prototype, 'animate', {
    configurable: true,
    value: vi.fn(() => ({ cancel: vi.fn() })),
  })
  state.error = null
  state.pending = false
  state.fetching = false
  state.variables = undefined
  state.data = {
    state: 'ready',
    learn_from_conversations: true,
    use_in_answers: true,
    pages: [
      topic('entities/person', 'A person', 'A researcher. [cite:1]', [], ['projects/research']),
      topic(
        'projects/research',
        'Research project',
        'Work with [[entities/person|A person]]. [cite:1]',
        ['entities/person']
      ),
      topic('industry-research/cycle', 'Industry cycle', 'Current cycle knowledge. [cite:1]'),
    ],
  }
})
afterEach(() => vi.unstubAllGlobals())
describe('Connected memory library', () => {
  it('refreshes memory without clearing search or starting an organization job', () => {
    const view = mount()
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search memory' }), {
      target: { value: 'Research project' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Refresh memory' }))
    expect(state.refetch).toHaveBeenCalledTimes(1)
    expect(state.mutate).not.toHaveBeenCalled()
    expect(screen.getByRole('searchbox', { name: 'Search memory' })).toHaveValue('Research project')
    state.fetching = true
    view.rerender(
      <MemoryRouter><MemoryManagerPage /></MemoryRouter>
    )
    expect(screen.getByRole('button', { name: 'Refresh memory' })).toBeDisabled()
    state.fetching = false
    view.rerender(
      <MemoryRouter><MemoryManagerPage /></MemoryRouter>
    )
    expect(screen.getByRole('button', { name: 'Refresh memory' })).toBeEnabled()
  })

  it('activates a related topic link when that page publishes later', () => {
    state.data.pages[1].body = 'Work with [[projects/later|Related project]]. [cite:1]'
    const view = mount()
    fireEvent.click(screen.getByRole('button', { name: /Research project overview/ }))
    expect(screen.getByText(/Work with Related project/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Related project' })).not.toBeInTheDocument()
    state.data = {
      ...state.data,
      state: 'updating',
      pages: [
        ...state.data.pages,
        topic('projects/later', 'Related project', 'Published later. [cite:1]'),
      ],
    }
    view.rerender(
      <MemoryRouter>
        <MemoryManagerPage />
      </MemoryRouter>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Related project' }))
    expect(screen.getByRole('heading', { name: 'Related project', level: 1 })).toBeInTheDocument()
  })

  it('opens the cited topic from a chat source link', () => {
    render(
      <MemoryRouter initialEntries={['/memory?topic=projects/research']}>
        <MemoryManagerPage />
      </MemoryRouter>
    )
    expect(screen.getByRole('heading', { name: 'Research project', level: 1 })).toBeInTheDocument()
    expect(screen.queryByText('Research project overview')).not.toBeInTheDocument()
    expect(
      within(screen.getByRole('complementary', { name: 'Memory connections' })).queryByText(/Updated/)
    ).not.toBeInTheDocument()
    expect(
      within(screen.getByRole('main', { name: 'Memory workspace' })).getByRole('link', {
        name: 'Memory',
        exact: true,
      })
    ).toBeInTheDocument()
    const breadcrumb = screen.getByRole('navigation', { name: 'Breadcrumb' })
    const memory = within(breadcrumb).getByRole('link', { name: 'Memory' })
    expect(memory).toHaveAttribute('href', '/memory')
    expect(screen.queryByRole('button', { name: 'All memory' })).not.toBeInTheDocument()
    fireEvent.click(memory)
    expect(screen.getByRole('heading', { name: 'Memory', level: 1 })).toBeInTheDocument()
  })
  it('shows multiple subjects and extensible groups without conversation cards', () => {
    mount()
    expect(screen.getByRole('button', { name: /Industry cycle/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Industry research' })).toBeInTheDocument()
    expect(screen.queryByText('Conversation memories')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Projects' }))
    expect(screen.queryByRole('button', { name: /Industry cycle/ })).not.toBeInTheDocument()
  })
  it('follows links and displays backlinks and exact source evidence', () => {
    mount()
    fireEvent.click(screen.getByRole('button', { name: /Research project overview/ }))
    fireEvent.click(screen.getAllByRole('button', { name: 'A person' })[0])
    expect(screen.getByRole('heading', { name: 'A person', level: 1 })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Linked from' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Open source 1' }))
    expect(screen.getByText('Original user statement')).toBeInTheDocument()
  })
  it('sends a direct topic edit and preserves readable content', () => {
    mount()
    fireEvent.click(screen.getByRole('button', { name: /Research project overview/ }))
    const actions = screen.getByRole('region', { name: 'Memory actions' })
    expect(within(actions).getByRole('button', { name: 'Edit' })).toBeInTheDocument()
    expect(within(actions).getByRole('button', { name: 'Delete' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
    fireEvent.change(screen.getByLabelText('Content'), {
      target: { value: 'Correct current understanding.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save memory' }))
    expect(state.mutate.mock.calls[0][0]).toMatchObject({
      id: 'projects/research',
      data: {
        body: 'Correct current understanding.',
        group: 'projects',
      },
    })
  })
  it('offers every existing group when editing and moves the topic to the chosen group', () => {
    mount()
    fireEvent.click(screen.getByRole('button', { name: /Research project overview/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
    fireEvent.click(screen.getByRole('combobox', { name: 'Group' }))
    const menu = document.getElementById('memory-group-menu')!
    expect(within(menu).getByRole('button', { name: 'People & organizations' })).toBeInTheDocument()
    expect(within(menu).getByRole('button', { name: 'Projects' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
    fireEvent.click(within(menu).getByRole('button', { name: 'Industry research' }))
    expect(screen.getByRole('combobox', { name: 'Group' })).toHaveTextContent('Industry research')
    fireEvent.click(screen.getByRole('button', { name: 'Save memory' }))
    expect(state.mutate.mock.calls[0][0]).toMatchObject({
      id: 'projects/research',
      data: { group: 'industry-research' },
    })
  })
  it('creates a custom group without restricting memory to existing categories', () => {
    mount()
    fireEvent.click(screen.getByRole('button', { name: /Research project overview/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
    fireEvent.click(screen.getByRole('combobox', { name: 'Group' }))
    fireEvent.click(screen.getByRole('button', { name: 'New group…' }))
    const name = screen.getByRole('textbox', { name: 'New group name' })
    expect(name).toBeRequired()
    fireEvent.change(name, { target: { value: 'travel-planning' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save memory' }))
    expect(state.mutate.mock.calls[0][0]).toMatchObject({
      id: 'projects/research',
      data: { group: 'travel-planning' },
    })
  })
  it('forgets only the selected topic after an explicit action', () => {
    mount()
    fireEvent.click(screen.getByRole('button', { name: /Research project overview/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    expect(state.mutate).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Delete memory' }))
    expect(state.mutate.mock.calls[0][0]).toEqual({
      id: 'projects/research',
    })
  })
  it('keeps memory preferences on the separate settings page', () => {
    mount()
    expect(screen.queryByRole('switch')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Organize memory' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Memory settings' })).toHaveAttribute(
      'href',
      '/settings/memory'
    )
  })
  it('shows search empty state without putting update settings in the library', () => {
    state.data.state = 'failed'
    mount()
    expect(screen.queryByText(/latest update could not finish/)).not.toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Search memory'), { target: { value: 'nonexistent' } })
    expect(screen.getByText('No matching topics')).toBeInTheDocument()
  })
})

describe('Memory settings', () => {
  const mountSettings = () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    return render(
      <MemoryRouter>
        <MemorySettingsPage />
      </MemoryRouter>,
      { wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider> }
    )
  }
  it.each([
    ['waiting', 'queued', 'Waiting to update', true],
    ['failed', 'failed', 'Update failed. You can try again.', false],
    ['failed', 'cancelled', 'Stopped', false],
    ['ready', 'completed', 'Up to date', false],
  ])('shows %s without an active progress indicator', (status, stage, label, disabled) => {
    state.data.state = status
    state.data.organization = { id: 'restored', stage }
    mountSettings()
    expect(screen.getByText(label as string)).toBeInTheDocument()
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    const button = screen.getByRole('button', { name: 'Organize memory' })
    expect(button).toHaveAttribute('aria-busy', 'false')
    if (disabled) expect(button).toBeDisabled()
    else expect(button).toBeEnabled()
  })
  it('shows real activity without inventing a completion percentage', () => {
    vi.useFakeTimers()
    try {
      vi.setSystemTime(new Date('2026-10-05T10:00:00Z'))
      state.data.state = 'updating'
      state.data.organization = {
        id: 'active',
        stage: 'organizing',
        progress: null,
        detail: 'Reading and updating memory files',
        model_responses: 12,
        tool_calls: 18,
        started_at: Date.now() / 1000 - 120,
        updated_at: Date.now() / 1000,
      }
      mountSettings()
      const activity = screen.getByTitle(/Reading and updating memory files/)
      expect(activity.title).toContain('18 tool calls · 2m 0s elapsed')
      expect(screen.queryByText(/12 model responses/)).not.toBeInTheDocument()
      act(() => vi.advanceTimersByTime(20000))
      expect(activity.title).toContain('2m 20s elapsed · Last activity 20s ago')
      expect(screen.getByRole('progressbar')).not.toHaveAttribute('aria-valuenow')
    } finally {
      vi.useRealTimers()
    }
  })
  it('does not label running work as waiting when detailed progress is unavailable', () => {
    state.data.state = 'updating'
    mountSettings()
    const progress = screen.getByRole('progressbar')
    expect(progress).toHaveAttribute('aria-valuetext', 'Organizing')
    expect(progress).not.toHaveAttribute('aria-valuenow')
    expect(progress).not.toHaveTextContent('Waiting')
  })
  it('controls learning independently from using memory', () => {
    mountSettings()
    fireEvent.click(screen.getByLabelText('Learn from conversations'))
    expect(state.mutate.mock.calls[0][0]).toEqual({
      preferences: { learn_from_conversations: false, use_in_answers: true },
    })
    fireEvent.click(screen.getByLabelText('Use memory in answers'))
    expect(state.mutate.mock.calls[1][0]).toEqual({
      preferences: { learn_from_conversations: true, use_in_answers: false },
    })
    expect(screen.queryByRole('link', { name: 'View memory' })).not.toBeInTheDocument()
  })
  it('retries a failed organization from settings', () => {
    state.data.state = 'failed'
    mountSettings()
    fireEvent.click(screen.getByRole('button', { name: 'Organize memory' }))
    expect(state.mutate.mock.calls[0][0]).toEqual({ rebuild: true })
  })
  it('shows the current stage and percentage through request and background work', () => {
    state.data.organization = {
      id: 'previous',
      stage: 'completed',
      progress: 100,
      started_at: Date.now() / 1000 - 300,
      updated_at: Date.now() / 1000,
      model_responses: 20,
      tool_calls: 25,
    }
    const { rerender } = mountSettings()
    fireEvent.click(screen.getByRole('button', { name: 'Organize memory' }))
    state.pending = true
    state.variables = { rebuild: true }
    rerender(
      <MemoryRouter>
        <MemorySettingsPage />
      </MemoryRouter>
    )
    const button = screen.getByRole('button', { name: 'Organize memory' })
    expect(button).toBeDisabled()
    expect(button).toHaveAttribute('aria-busy', 'false')
    expect(screen.getByText('Waiting to update')).toBeInTheDocument()
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    expect(screen.queryByText(/20 model responses/)).not.toBeInTheDocument()
    state.pending = false
    state.data.state = 'updating'
    state.data.organization = { id: 'run', progress: 50, stage: 'reviewing' }
    rerender(
      <MemoryRouter>
        <MemorySettingsPage />
      </MemoryRouter>
    )
    expect(
      screen.getByRole('progressbar', { name: 'Memory organization' }).closest('button')
    ).toBeDisabled()
    expect(screen.getByRole('progressbar', { name: 'Memory organization' })).toHaveAttribute(
      'aria-valuenow',
      '50'
    )
    expect(screen.getByText('Reviewing sources… 50%')).toBeInTheDocument()
    state.data.state = 'ready'
    rerender(
      <MemoryRouter>
        <MemorySettingsPage />
      </MemoryRouter>
    )
    expect(
      screen.queryByRole('progressbar', { name: 'Memory organization' })
    ).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Organize memory' })).toBeEnabled()
    state.pending = true
    state.variables = undefined
    rerender(
      <MemoryRouter>
        <MemorySettingsPage />
      </MemoryRouter>
    )
    expect(
      screen.queryByRole('progressbar', { name: 'Memory organization' })
    ).not.toBeInTheDocument()
  })
})
