import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, expect, it, vi } from 'vitest'
import { AccountMentionPill } from '../AccountMentionPill'

const fetchMock = vi.hoisted(() => vi.fn())
vi.mock('@/shared/api/fetcher', () => ({ customFetch: fetchMock }))
beforeEach(() => fetchMock.mockReset())

function setup(disabled = false) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={['/chat']}>
        <Routes>
          <Route
            path="/chat"
            element={
              <AccountMentionPill
                mention={{ type: 'account', id: 'archived-card', label_snapshot: 'Visa Gold' }}
                disabled={disabled}
              />
            }
          />
          <Route path="/accounts/archived-card" element={<p>Account detail</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

it('opens detail directly without a preview request or quick dialog', () => {
  setup()
  fireEvent.click(screen.getByRole('button', { name: 'Account Visa Gold' }))
  expect(screen.getByText('Account detail')).toBeInTheDocument()
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(fetchMock).not.toHaveBeenCalled()
})

it('preserves explicitly disabled mention behavior', () => {
  setup(true)
  const mention = screen.getByRole('button', { name: 'Account Visa Gold' })
  expect(mention).toBeDisabled()
  fireEvent.click(mention)
  expect(screen.queryByText('Account detail')).not.toBeInTheDocument()
  expect(fetchMock).not.toHaveBeenCalled()
})
