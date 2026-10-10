import { toastIcons } from '@/components/ui/toast-icons'
import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { ApiError } from '@/shared/api/fetcher'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { buildSubscriptionFixture } from './testFixtures'

const subscriptionMocks = vi.hoisted(() => ({
  create: vi.fn(),
  update: vi.fn(),
  useCreateSubscription: vi.fn(),
  useUpdateSubscription: vi.fn(),
  success: vi.fn(),
}))

vi.mock('./api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./api')>()),
  useCreateSubscription: subscriptionMocks.useCreateSubscription,
  useUpdateSubscription: subscriptionMocks.useUpdateSubscription,
}))

vi.mock('sonner', () => ({ toast: { success: subscriptionMocks.success } }))

vi.mock('@/components/transactions/api', () => ({
  useTransactionAccounts: () => ({
    data: {
      source_accounts: [{ id: 'account-1', name: 'HSBC', currency_code: 'HKD' }],
    },
  }),
}))

vi.mock('@/features/categories/hooks', () => ({
  useCategories: () => ({
    data: {
      items: [
        {
          id: 'category-apps',
          name: 'Apps',
          type: 'expense',
          full_path: 'Subscriptions / Apps',
          is_leaf: true,
        },
        {
          id: 'category-media',
          name: 'Media',
          type: 'expense',
          full_path: 'Subscriptions / Media',
          is_leaf: true,
        },
      ],
    },
  }),
}))

vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD' }),
}))

import { SubscriptionForm } from './SubscriptionForm'

function renderForm(props: React.ComponentProps<typeof SubscriptionForm>) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <SubscriptionForm {...props} />
    </QueryClientProvider>
  )
}

describe('SubscriptionForm', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    subscriptionMocks.useCreateSubscription.mockReturnValue({
      mutateAsync: subscriptionMocks.create,
      isPending: false,
    })
    subscriptionMocks.useUpdateSubscription.mockReturnValue({
      mutateAsync: subscriptionMocks.update,
      isPending: false,
    })
    subscriptionMocks.update.mockResolvedValue({})
  })

  it('edits and submits the subscription category', async () => {
    const user = userEvent.setup()
    renderForm({
      open: true,
      editing: buildSubscriptionFixture({
        account_id: 'account-1',
        category_id: 'category-apps',
      }),
      onClose: vi.fn(),
    })

    const category = screen.getByRole('combobox', { name: 'Category' })
    await user.click(category)
    await user.click(screen.getByText('Subscriptions / Media'))
    await user.click(screen.getByRole('button', { name: 'Save changes' }))

    await waitFor(() => expect(subscriptionMocks.update).toHaveBeenCalledTimes(1))
    expect(subscriptionMocks.update).toHaveBeenCalledWith(
      expect.objectContaining({
        id: 'sub_1',
        patch: expect.objectContaining({ category_id: 'category-media' }),
      })
    )
  })

  it('uses the subscription date as the monthly billing-day anchor', async () => {
    const user = userEvent.setup()
    renderForm({
      open: true,
      editing: buildSubscriptionFixture({ account_id: 'account-1' }),
      onClose: vi.fn(),
    })

    await user.clear(screen.getByLabelText('Subscription date'))
    await user.type(screen.getByLabelText('Subscription date'), '2026-12-12')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))

    await waitFor(() => expect(subscriptionMocks.update).toHaveBeenCalledTimes(1))
    const request = subscriptionMocks.update.mock.calls[0]?.[0]
    expect(request.schedule_change).toEqual({
      subscription_date: '2026-12-12',
      timezone: 'Asia/Hong_Kong',
      frequency: 'monthly',
    })
    expect(request.schedule_change).not.toHaveProperty('day_of_month')
  })

  it('uses the compact shared form controls without redundant explanatory chrome', () => {
    renderForm({ open: true, onClose: vi.fn() })

    const dialog = screen.getByRole('dialog', { name: 'Create subscription' })
    expect(screen.getByRole('heading', { name: 'Create subscription' })).toHaveClass('sr-only')
    expect(screen.queryByRole('button', { name: 'Close' })).not.toBeInTheDocument()
    expect(dialog.querySelector('[data-currency-picker]')).not.toBeNull()
    expect(screen.getByRole('combobox', { name: 'Currency' })).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Account' })).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Category' })).toBeInTheDocument()
    expect(
      screen.queryByText(
        'Configure the service identity, billing cadence, and optional automatic posting.'
      )
    ).not.toBeInTheDocument()
    expect(
      screen.queryByText(
        'Known services use curated app icons; service links fill in unknown brands.'
      )
    ).not.toBeInTheDocument()
    expect(screen.queryByText('Behavior')).not.toBeInTheDocument()
    expect(screen.queryByText('Billing day rule')).not.toBeInTheDocument()
    expect(screen.queryByText('Day of month')).not.toBeInTheDocument()
    expect(screen.queryByText('Rule effective from')).not.toBeInTheDocument()
    expect(screen.getByText('Subscription date')).toBeInTheDocument()
  })

  it('reveals required errors on submit without permanent red asterisks', async () => {
    const user = userEvent.setup()
    renderForm({ open: true, onClose: vi.fn() })

    expect(screen.getByText('Name')).toHaveTextContent(/^Name$/)
    expect(screen.getByText('Amount')).toHaveTextContent(/^Amount$/)
    expect(screen.getByText('Subscription date')).toHaveTextContent(/^Subscription date$/)
    expect(screen.getByText('Account')).toHaveTextContent(/^Account$/)

    await user.click(screen.getByRole('button', { name: 'Create subscription' }))

    expect(await screen.findByText('Required')).toBeInTheDocument()
    expect(screen.getByText('Enter an amount greater than zero')).toBeInTheDocument()

    const name = screen.getByLabelText('Name')
    const amount = screen.getByLabelText('Amount')
    expect(name).toHaveAttribute('aria-invalid', 'true')
    expect(name).toHaveClass(
      'border-destructive',
      'outline-2',
      'outline-destructive/20',
      'outline-offset-0'
    )
    expect(amount).toHaveAttribute('aria-invalid', 'true')
    expect(amount).toHaveClass(
      'border-destructive',
      'outline-2',
      'outline-destructive/20',
      'outline-offset-0'
    )
    await waitFor(() => expect(name).toHaveFocus())
  })

  it.each([true, false])(
    'saves active=%s and the explicitly selected date in one command',
    async (active) => {
      const user = userEvent.setup()
      const onClose = vi.fn()
      renderForm({ open: true, editing: buildSubscriptionFixture({ active, version: 7 }), onClose })
      await user.clear(screen.getByLabelText('Subscription date'))
      await user.type(screen.getByLabelText('Subscription date'), '2026-12-12')
      await user.click(
        screen.getByRole('button', { name: active ? 'Pause subscription' : 'Resume subscription' })
      )
      await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1))
      expect(subscriptionMocks.update).toHaveBeenCalledWith(
        expect.objectContaining({
          id: 'sub_1',
          active: !active,
          expected_version: 7,
          as_of: getLocalDateKey(new Date(), 'Asia/Hong_Kong'),
          schedule_change: {
            subscription_date: '2026-12-12',
            frequency: 'monthly',
            timezone: 'Asia/Hong_Kong',
          },
        })
      )
      expect(subscriptionMocks.success).toHaveBeenCalledWith(
        active ? 'Subscription paused' : 'Subscription resumed', { icon: active ? toastIcons.pause : toastIcons.resume }
      )
    }
  )

  it('loads the stored subscription date and does not rewrite it for a metadata edit', async () => {
    const user = userEvent.setup()
    renderForm({ open: true, editing: buildSubscriptionFixture(), onClose: vi.fn() })
    expect(screen.getByLabelText('Subscription date')).toHaveValue('2026-05-03')
    await user.clear(screen.getByLabelText('Name'))
    await user.type(screen.getByLabelText('Name'), 'Renamed')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(subscriptionMocks.update).toHaveBeenCalledTimes(1))
    expect(subscriptionMocks.update.mock.calls[0][0].schedule_change).toBeUndefined()
  })

  it('allows an explicitly selected past date when resuming', async () => {
    const user = userEvent.setup()
    renderForm({
      open: true,
      editing: buildSubscriptionFixture({ active: false }),
      onClose: vi.fn(),
    })
    const input = screen.getByLabelText('Subscription date')
    expect(input).not.toHaveAttribute('min')
    await user.clear(input)
    await user.type(input, '2026-09-08')
    await user.click(screen.getByRole('button', { name: 'Resume subscription' }))
    await waitFor(() => expect(subscriptionMocks.update).toHaveBeenCalledTimes(1))
    expect(subscriptionMocks.update.mock.calls[0][0]).toEqual(
      expect.objectContaining({
        active: true,
        schedule_change: {
          subscription_date: '2026-09-08',
          frequency: 'monthly',
          timezone: 'Asia/Hong_Kong',
        },
      })
    )
  })

  it('does not expose lifecycle actions for an unsaved subscription', () => {
    renderForm({ open: true, onClose: vi.fn() })
    expect(
      screen.queryByRole('button', { name: /Pause subscription|Resume subscription/ })
    ).not.toBeInTheDocument()
  })

  it.each([
    [new Error('offline'), 'Failed to pause subscription. Please try again.'],
    [new ApiError(409, 'stale'), 'Subscription changed. Close and reopen it, then try again.'],
  ])('keeps the form open on lifecycle failure: %s', async (error, message) => {
    const user = userEvent.setup()
    const onClose = vi.fn()
    subscriptionMocks.update.mockRejectedValue(error)
    renderForm({ open: true, editing: buildSubscriptionFixture(), onClose })
    await user.click(screen.getByRole('button', { name: 'Pause subscription' }))
    expect(await screen.findByText(message as string)).toBeInTheDocument()
    expect(onClose).not.toHaveBeenCalled()
    expect(subscriptionMocks.success).not.toHaveBeenCalled()
  })

  it('disables both save and lifecycle actions while a transition is pending', async () => {
    const user = userEvent.setup()
    subscriptionMocks.useUpdateSubscription.mockReturnValue({
      mutateAsync: () => new Promise(() => {}),
      isPending: false,
    })
    renderForm({ open: true, editing: buildSubscriptionFixture(), onClose: vi.fn() })
    await user.click(screen.getByRole('button', { name: 'Pause subscription' }))
    expect(screen.getByRole('button', { name: 'Pause subscription' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled()
  })
})
