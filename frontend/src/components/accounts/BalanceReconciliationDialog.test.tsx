import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { createRef } from 'react'
import { MemoryRouter } from 'react-router'
import { expect, it, vi } from 'vitest'
import { customFetch } from '@/shared/api'
import { BalanceReconciliationDialog } from './BalanceReconciliationDialog'
vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))
vi.mock('@/shared/api', () => ({ customFetch: vi.fn() }))
it('displays a backend correction preview without subtracting balances in the browser', async () => {
  vi.mocked(customFetch).mockResolvedValue({
    direction: 'increase',
    amount: '137.25',
    current_balance: '-937.25',
  })
  render(
    <MemoryRouter>
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <BalanceReconciliationDialog
          open
          account={{
            id: 'card',
            name: 'Visa',
            type: 'credit_card',
            currency_code: 'HKD',
            current_balance: -930,
          }}
          title="Adjust balance"
          description="Bank balance"
          currentBalance={-930}
          targetBalanceValue="-800"
          currency="HKD"
          inputStep="0.01"
          date="2026-09-28"
          note=""
          inputRef={createRef()}
          onOpenChange={vi.fn()}
          onTargetBalanceChange={vi.fn()}
          onDateChange={vi.fn()}
          onNoteChange={vi.fn()}
          onSubmit={vi.fn()}
        />
      </QueryClientProvider>
    </MemoryRouter>
  )
  expect(screen.getByRole('button', { name: 'Account Visa' })).toBeInTheDocument()
  expect(await screen.findByLabelText('Increase adjustment of 137.25 HKD')).toBeInTheDocument()
  expect(customFetch).toHaveBeenCalledWith(
    '/accounts/card/reconciliations/preview',
    expect.objectContaining({ body: { target_balance: '-800', as_of: '2026-09-28' } })
  )
})
