import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AppGlobalSearch } from './AppGlobalSearch'

const customFetch = vi.hoisted(() => vi.fn())

vi.mock('@/shared/api', () => ({ customFetch }))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { isAdmin: false } }),
}))
vi.mock('@/components/transactions/TransactionEditorDialog', () => ({
  TransactionEditorDialog: ({
    open,
    transaction,
  }: {
    open: boolean
    transaction?: { id: string } | null
  }) =>
    open ? (
      <dialog open>{transaction ? `Edit transaction ${transaction.id}` : 'New transaction'}</dialog>
    ) : null,
}))

function LocationProbe() {
  const location = useLocation()
  return <output data-testid="location">{`${location.pathname}${location.search}`}</output>
}

function renderSearch() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
    },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/quant']}>
        <AppGlobalSearch />
        <LocationProbe />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('AppGlobalSearch', () => {
  beforeEach(() => {
    customFetch.mockReset()
  })

  it('uses the global shortcut and navigates to the selected entity', async () => {
    customFetch.mockResolvedValue({
      query: 'Linear',
      groups: [
        {
          entity: 'subscription',
          items: [
            {
              entity: 'subscription',
              id: 'subscription-1',
              title: 'Linear',
              subtitle: '18 USD · Monthly · Active',
              score: 1,
            },
          ],
        },
      ],
      // biome-ignore lint/style/useNamingConvention: mirrors the generated API contract.
      unavailable_entities: [],
    })
    renderSearch()

    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    const input = screen.getByPlaceholderText('Search Vestry')
    expect(input).toHaveFocus()

    await userEvent.type(input, 'Linear')

    await waitFor(() => {
      expect(customFetch).toHaveBeenCalledWith(
        '/search/global?q=Linear&limit_per_entity=3',
        { method: 'GET' },
        expect.any(AbortSignal)
      )
    })

    await userEvent.click(await screen.findByText('Linear'))
    expect(screen.getByTestId('location')).toHaveTextContent('/subscriptions/subscription-1')
    expect(screen.queryByPlaceholderText('Search Vestry')).not.toBeInTheDocument()
  })

  it('loads recent content when opened without a query', async () => {
    customFetch.mockResolvedValue({
      query: '',
      groups: [
        {
          entity: 'chat_session',
          items: [
            {
              entity: 'chat_session',
              id: 'chat-1',
              title: 'Monthly review',
              subtitle: 'Conversation',
              score: 0,
            },
          ],
        },
      ],
      // biome-ignore lint/style/useNamingConvention: mirrors the generated API contract.
      unavailable_entities: [],
    })
    renderSearch()

    await userEvent.click(screen.getByRole('button', { name: 'Search Vestry' }))

    expect(await screen.findByText('Monthly review')).toBeInTheDocument()
    expect(customFetch).toHaveBeenCalledWith(
      '/search/global?limit_per_entity=3',
      { method: 'GET' },
      expect.any(AbortSignal)
    )
    expect(screen.queryByText(/Search chats, transactions/)).not.toBeInTheDocument()
  })

  it('shows and runs the New transaction command action from Suggested', async () => {
    customFetch.mockResolvedValue({
      query: '',
      groups: [],
      // biome-ignore lint/style/useNamingConvention: mirrors the generated API contract.
      unavailable_entities: [],
    })
    renderSearch()

    await userEvent.click(screen.getByRole('button', { name: 'Search Vestry' }))
    expect(await screen.findByText('⌘T')).toBeInTheDocument()
    await userEvent.click(screen.getByText('New transaction'))

    expect(screen.getByText('New transaction')).toBeInTheDocument()
    expect(screen.queryByPlaceholderText('Search Vestry')).not.toBeInTheDocument()
  })

  it('shows and runs the New chat command action from Suggested', async () => {
    customFetch.mockResolvedValue({
      query: '',
      groups: [],
      // biome-ignore lint/style/useNamingConvention: mirrors the generated API contract.
      unavailable_entities: [],
    })
    renderSearch()

    await userEvent.click(screen.getByRole('button', { name: 'Search Vestry' }))
    expect(await screen.findByText('⌘N')).toBeInTheDocument()
    await userEvent.click(await screen.findByText('New chat'))

    expect(screen.getByTestId('location')).toHaveTextContent('/chat?new=1')
    expect(screen.queryByPlaceholderText('Search Vestry')).not.toBeInTheDocument()
  })

  it('opens a new transaction with the global command shortcut', async () => {
    customFetch.mockResolvedValue({
      query: '',
      groups: [],
      // biome-ignore lint/style/useNamingConvention: mirrors the generated API contract.
      unavailable_entities: [],
    })
    renderSearch()

    fireEvent.keyDown(window, { key: 't', metaKey: true })

    expect(await screen.findByText('New transaction')).toBeInTheDocument()
  })

  it('starts a new chat with the global command shortcut', async () => {
    customFetch.mockResolvedValue({
      query: '',
      groups: [],
      // biome-ignore lint/style/useNamingConvention: mirrors the generated API contract.
      unavailable_entities: [],
    })
    renderSearch()

    fireEvent.keyDown(window, { key: 'n', metaKey: true })

    expect(screen.getByTestId('location')).toHaveTextContent('/chat?new=1')
  })

  it('keeps an explicit empty result message in the results area', async () => {
    customFetch.mockResolvedValue({
      query: 'unmatched',
      groups: [],
      // biome-ignore lint/style/useNamingConvention: mirrors the generated API contract.
      unavailable_entities: [],
    })
    renderSearch()

    await userEvent.click(screen.getByRole('button', { name: 'Search Vestry' }))
    await userEvent.type(screen.getByPlaceholderText('Search Vestry'), 'unmatched')

    expect(await screen.findByText('No results found.')).toBeInTheDocument()
  })

  it('searches settings from the shared settings navigation catalog', async () => {
    customFetch.mockResolvedValue({
      query: 'reporting currency',
      groups: [],
      // biome-ignore lint/style/useNamingConvention: mirrors the generated API contract.
      unavailable_entities: [],
    })
    renderSearch()

    await userEvent.click(screen.getByRole('button', { name: 'Search Vestry' }))
    await userEvent.type(screen.getByPlaceholderText('Search Vestry'), 'reporting currency')
    await userEvent.click(await screen.findByText('Profile'))

    expect(screen.getByTestId('location')).toHaveTextContent('/settings/profile')
  })
})
