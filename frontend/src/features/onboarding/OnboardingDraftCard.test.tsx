import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { OnboardingDraftCard } from './OnboardingDraftCard'

describe('OnboardingDraftCard', () => {
  it('edits an account row without dropping server-owned draft fields', () => {
    const onChange = vi.fn()
    render(
      <OnboardingDraftCard
        step="accounts"
        draft={{
          reporting_currency: 'HKD',
          future_server_field: { keep: true },
          accounts: [
            {
              draft_id: 'account-1',
              name: 'Everyday account',
              account_type: 'asset',
              subtype: 'checking',
              currency_code: 'HKD',
              opening_balance: 12_000,
              include_net_worth: true,
            },
          ],
        }}
        onChange={onChange}
      />
    )

    fireEvent.change(screen.getByLabelText('Account name 1'), {
      target: { value: 'Main account' },
    })

    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({
        future_server_field: { keep: true },
        accounts: [expect.objectContaining({ draft_id: 'account-1', name: 'Main account' })],
      })
    )
  })

  it('adds a new editable account row to the draft', () => {
    const onChange = vi.fn()
    render(
      <OnboardingDraftCard
        step="accounts"
        draft={{ reporting_currency: 'HKD', accounts: [] }}
        onChange={onChange}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Add account' }))

    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        accounts: [
          expect.objectContaining({
            name: 'New account',
            account_type: 'asset',
            currency_code: 'HKD',
          }),
        ],
      })
    )
  })

  it('removes an account row from the editable draft', () => {
    const onChange = vi.fn()
    render(
      <OnboardingDraftCard
        step="accounts"
        draft={{
          reporting_currency: 'HKD',
          accounts: [
            {
              draft_id: 'account-1',
              name: 'Old account',
              account_type: 'asset',
              currency_code: 'HKD',
              opening_balance: 0,
              include_net_worth: true,
            },
          ],
        }}
        onChange={onChange}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Delete account 1' }))

    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({ reporting_currency: 'HKD', accounts: [] })
    )
  })

  it('exposes editable credit-card details for a matched card account', () => {
    const onChange = vi.fn()
    render(
      <OnboardingDraftCard
        step="accounts"
        draft={{
          reporting_currency: 'HKD',
          accounts: [
            {
              draft_id: 'card-1',
              name: 'Travel card',
              account_type: 'liability',
              subtype: 'credit_card',
              currency_code: 'HKD',
              opening_balance: 2400,
              include_net_worth: true,
              card_network: 'visa',
              card_last4: '1234',
              credit_card: { issuer: 'Example Bank', credit_limit: 50_000 },
            },
          ],
        }}
        onChange={onChange}
      />
    )

    expect(screen.getByLabelText('Card last four 1')).toHaveValue('1234')
    fireEvent.change(screen.getByLabelText('Card issuer 1'), {
      target: { value: 'New Bank' },
    })

    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({
        accounts: [
          expect.objectContaining({
            credit_card: expect.objectContaining({ issuer: 'New Bank', credit_limit: 50_000 }),
          }),
        ],
      })
    )
  })

  it('edits collaboration preferences and quantified goals', () => {
    const onChange = vi.fn()
    render(
      <OnboardingDraftCard
        step="profile_goals"
        draft={{
          preferences: {
            language: 'English',
            tone: 'balanced',
            explanation_depth: 'standard',
            risk_posture: 'balanced',
          },
          goals: [
            {
              draft_id: 'goal-1',
              title: 'Emergency fund',
              priority: 'critical',
              primary_metric: {
                metric_id: 'cash_reserve',
                operator: 'gte',
                target_value: 100_000,
                unit: 'HKD',
              },
            },
          ],
        }}
        onChange={onChange}
      />
    )

    fireEvent.change(screen.getByLabelText('Conversation tone'), {
      target: { value: 'concise' },
    })

    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({
        preferences: expect.objectContaining({ tone: 'concise', language: 'English' }),
      })
    )
  })

  it('adds a quantified goal to the profile draft', () => {
    const onChange = vi.fn()
    render(
      <OnboardingDraftCard
        step="profile_goals"
        draft={{
          preferences: {
            language: 'English',
            tone: 'balanced',
            explanation_depth: 'standard',
            risk_posture: 'balanced',
          },
          goals: [],
        }}
        onChange={onChange}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Add goal' }))

    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        goals: [
          expect.objectContaining({
            title: 'New goal',
            priority: 'standard',
            primary_metric: expect.objectContaining({ operator: 'gte', target_value: 0 }),
          }),
        ],
      })
    )
  })

  it('renames a category while keeping its hierarchy identifier', () => {
    const onChange = vi.fn()
    render(
      <OnboardingDraftCard
        step="categories"
        draft={{
          categories: [
            {
              draft_id: 'food',
              name: 'Food',
              category_type: 'expense',
            },
            {
              draft_id: 'dining',
              name: 'Dining out',
              category_type: 'expense',
              parent_draft_id: 'food',
            },
          ],
        }}
        onChange={onChange}
      />
    )

    fireEvent.change(screen.getByLabelText('Category name 2'), {
      target: { value: 'Restaurants' },
    })

    expect(onChange).toHaveBeenLastCalledWith({
      categories: [
        expect.objectContaining({ draft_id: 'food', name: 'Food' }),
        expect.objectContaining({
          draft_id: 'dining',
          name: 'Restaurants',
          parent_draft_id: 'food',
        }),
      ],
    })
  })

  it('edits a monthly allocation without losing budget assumptions', () => {
    const onChange = vi.fn()
    render(
      <OnboardingDraftCard
        step="budget"
        draft={{
          month: '2026-07',
          scope: 'from_month',
          currency: 'HKD',
          net_monthly_income: 50_000,
          fixed_monthly_expenses: 18_000,
          total_amount: 35_000,
          allocations: [{ category_id: 'food', amount: 6_000 }],
          tag_allocations: [{ tag: 'Daily Expenses', amount: 12_000 }],
          future_assumption: 'preserve-me',
        }}
        onChange={onChange}
      />
    )

    fireEvent.change(screen.getByLabelText('Allocation amount 1'), {
      target: { value: '6500' },
    })

    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({
        future_assumption: 'preserve-me',
        allocations: [{ category_id: 'food', amount: 6500 }],
        tag_allocations: [{ tag: 'Daily Expenses', amount: 12_000 }],
      })
    )
  })

  it('renders budget category names instead of raw category identifiers', () => {
    render(
      <OnboardingDraftCard
        step="budget"
        draft={{
          month: '2026-07',
          scope: 'from_month',
          currency: 'HKD',
          allocations: [{ category_id: 'category-uuid-food', amount: 6000 }],
          tag_allocations: [{ tag: 'Daily Expenses', amount: 12_000 }],
        }}
        categoryOptions={[{ id: 'category-uuid-food', name: 'Food' }]}
        onChange={vi.fn()}
      />
    )

    expect(screen.getByRole('option', { name: 'Food' })).toBeInTheDocument()
    expect(screen.getByLabelText('Budget tag 1')).toHaveTextContent('Daily Expenses')
  })
})
