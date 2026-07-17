import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { CsvImportAccountsConfirm } from './CsvImportAccountsConfirm'
import type { CsvImportSession } from './types'

function makeSession(overrides: Partial<CsvImportSession> = {}): CsvImportSession {
  return {
    id: 'import-1',
    status: 'ready',
    version: 4,
    ai_enabled: false,
    ai_used: false,
    filename: 'statement.csv',
    row_count: 2,
    currencies: ['HKD'],
    counts: {
      total: 2,
      importable: 2,
      included: 0,
      excluded: 0,
      duplicates: 0,
      exceptions: 0,
    },
    mapping: { fields: [], default_currency: 'HKD' },
    account_matches: [
      {
        source_value: 'HSBC Current',
        entity_name: 'HSBC Current',
        resolution: 'create',
        proposal_key: 'account:hsbc-current',
        confidence: 0.9,
      },
    ],
    entity_setup: {
      accounts_confirmed_at: null,
      categories_confirmed_at: null,
    },
    created_at: '2026-07-17T01:00:00Z',
    updated_at: '2026-07-17T01:01:00Z',
    ...overrides,
  }
}

describe('CsvImportAccountsConfirm', () => {
  it('renders one editable card per detected account with the name as the hero value', () => {
    render(
      <CsvImportAccountsConfirm
        session={makeSession()}
        pending={false}
        error={null}
        onConfirm={vi.fn()}
      />
    )

    expect(screen.getByTestId('csv-accounts-confirm')).toBeInTheDocument()
    const nameInput = screen.getByLabelText('Name for account HSBC Current')
    expect(nameInput).toHaveValue('HSBC Current')
    expect(nameInput).toHaveClass('text-[22px]')
    expect(screen.queryByText(/Detected as/)).not.toBeInTheDocument()
  })

  it('submits the edited account draft on confirm', () => {
    const onConfirm = vi.fn()
    render(
      <CsvImportAccountsConfirm
        session={makeSession()}
        pending={false}
        error={null}
        onConfirm={onConfirm}
      />
    )

    fireEvent.change(screen.getByLabelText('Name for account HSBC Current'), {
      target: { value: 'HSBC Everyday' },
    })
    fireEvent.change(screen.getByLabelText('Card last four digits for HSBC Current'), {
      target: { value: '9934' },
    })
    fireEvent.change(screen.getByLabelText('Card network for HSBC Current'), {
      target: { value: 'visa' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Confirm accounts' }))

    expect(onConfirm).toHaveBeenCalledWith([
      expect.objectContaining({
        source_value: 'HSBC Current',
        proposal_key: 'account:hsbc-current',
        name: 'HSBC Everyday',
        account_type: 'asset',
        currency: 'HKD',
        card_network: 'visa',
        card_last4: '9934',
      }),
    ])
  })

  it('pre-selects the dominant transaction currency inferred for each account', () => {
    const onConfirm = vi.fn()
    render(
      <CsvImportAccountsConfirm
        session={makeSession({
          account_matches: [
            {
              source_value: 'Sakura Card',
              entity_name: 'Sakura Card',
              resolution: 'create',
              proposal_key: 'account:sakura-card',
              confidence: 0.9,
              currency: 'JPY',
            },
          ],
        })}
        pending={false}
        error={null}
        onConfirm={onConfirm}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Confirm accounts' }))

    expect(onConfirm).toHaveBeenCalledWith([
      expect.objectContaining({ source_value: 'Sakura Card', currency: 'JPY' }),
    ])
  })

  it('shows linked ledger accounts as read-only cards', () => {
    render(
      <CsvImportAccountsConfirm
        session={makeSession({
          account_matches: [
            {
              source_value: 'HSBC Current',
              entity_id: 'account-1',
              entity_name: 'HSBC Checking',
              resolution: 'reuse',
              confidence: 0.99,
            },
          ],
        })}
        pending={false}
        error={null}
        onConfirm={vi.fn()}
      />
    )

    expect(screen.getByTestId('csv-account-card-linked')).toBeInTheDocument()
    expect(screen.getByText('HSBC Checking')).toBeInTheDocument()
    expect(screen.queryByLabelText('Name for account HSBC Current')).not.toBeInTheDocument()
  })
})
