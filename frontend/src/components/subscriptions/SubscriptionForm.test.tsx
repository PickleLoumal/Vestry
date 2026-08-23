import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { buildSubscriptionFixture } from './testFixtures'

const subscriptionMocks = vi.hoisted(() => ({
  create: vi.fn(),
  update: vi.fn(),
  useCreateSubscription: vi.fn(),
  useUpdateSubscription: vi.fn(),
}))

vi.mock('./api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./api')>()),
  useCreateSubscription: subscriptionMocks.useCreateSubscription,
  useUpdateSubscription: subscriptionMocks.useUpdateSubscription,
}))

vi.mock('@/components/transactions/api', () => ({
  useAccountsForType: () => ({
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
    render(
      <SubscriptionForm
        open
        editing={buildSubscriptionFixture({
          account_id: 'account-1',
          category_id: 'category-apps',
        })}
        onClose={vi.fn()}
      />
    )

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
})
