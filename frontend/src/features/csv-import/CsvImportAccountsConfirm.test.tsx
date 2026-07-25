import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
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
    expect(nameInput).toHaveClass('text-[18px]')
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
    fireEvent.click(screen.getByLabelText('Card network for HSBC Current'))
    fireEvent.click(
      within(screen.getByLabelText('Choose card network for HSBC Current')).getByRole('button', {
        name: 'Visa',
      })
    )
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

  it.each([
    ['liability', 'liability'],
    ['credit_card', 'credit_card'],
  ] as const)('preserves the detected %s primary account type', (entityType, accountType) => {
    const onConfirm = vi.fn()
    render(
      <CsvImportAccountsConfirm
        session={makeSession({
          account_matches: [
            {
              source_value: 'Imported account',
              entity_name: 'Imported account',
              entity_type: entityType,
              resolution: 'create',
              proposal_key: 'account:imported',
              confidence: 0.9,
            },
          ],
        })}
        pending={false}
        error={null}
        onConfirm={onConfirm}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Confirm accounts' }))

    expect(onConfirm).toHaveBeenCalledWith([expect.objectContaining({ account_type: accountType })])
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

  it('clears selection when clicking empty space outside cards', () => {
    render(
      <CsvImportAccountsConfirm
        session={makeSession({
          account_matches: [
            {
              source_value: 'HSBC Current',
              entity_name: 'HSBC Current',
              resolution: 'create',
              proposal_key: 'account:hsbc-current',
              confidence: 0.9,
            },
          ],
        })}
        pending={false}
        error={null}
        onConfirm={vi.fn()}
      />
    )

    fireEvent.pointerDown(screen.getByLabelText('Select HSBC Current for merge'), { button: 0 })
    fireEvent.pointerUp(screen.getByLabelText('Select HSBC Current for merge'))
    expect(screen.getByText('1 selected')).toBeInTheDocument()

    fireEvent.pointerDown(screen.getByTestId('csv-accounts-confirm'), { button: 0 })
    expect(screen.queryByText('1 selected')).not.toBeInTheDocument()
  })

  it('merges selected CSV account sources into the account chosen from Vestry Selection', async () => {
    const onConfirm = vi.fn()
    render(
      <CsvImportAccountsConfirm
        session={makeSession({
          account_matches: [
            {
              source_value: 'HSBC Current',
              entity_name: 'HSBC Current',
              resolution: 'create',
              proposal_key: 'account:hsbc-current',
              confidence: 0.9,
            },
            {
              source_value: 'Imported duplicate',
              entity_name: 'Imported duplicate',
              resolution: 'create',
              proposal_key: 'account:imported-duplicate',
              confidence: 0.8,
            },
          ],
        })}
        pending={false}
        error={null}
        onConfirm={onConfirm}
      />
    )

    fireEvent.pointerDown(screen.getByLabelText('Select HSBC Current for merge'), { button: 0 })
    fireEvent.pointerUp(screen.getByLabelText('Select HSBC Current for merge'))
    fireEvent.pointerDown(screen.getByLabelText('Select Imported duplicate for merge'), {
      button: 0,
    })
    fireEvent.pointerUp(screen.getByLabelText('Select Imported duplicate for merge'))
    expect(screen.getByText('2 selected')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Merge' }))
    fireEvent.click(
      within(screen.getByLabelText('Choose the CSV account to keep')).getByRole('button', {
        name: 'Imported duplicate',
      })
    )

    // Hold phase keeps a ghost slot briefly; wait for reflow + selection clear.
    expect(
      screen.getByRole('button', { name: 'Undo merge of 2 CSV sources' })
    ).toBeInTheDocument()
    await waitFor(
      () => {
        expect(screen.queryByLabelText('Name for account HSBC Current')).not.toBeInTheDocument()
        expect(screen.queryByText('2 selected')).not.toBeInTheDocument()
      },
      { timeout: 3000 }
    )
    fireEvent.click(screen.getByRole('button', { name: 'Confirm accounts' }))

    expect(onConfirm).toHaveBeenCalledOnce()
    const confirmations = onConfirm.mock.calls[0][0]
    expect(confirmations).toHaveLength(2)
    expect(confirmations[0].merge_key).toBeTruthy()
    expect(confirmations[0].merge_key).toBe(confirmations[1].merge_key)
    expect(confirmations).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          source_value: 'HSBC Current',
          name: 'Imported duplicate',
        }),
        expect.objectContaining({
          source_value: 'Imported duplicate',
          name: 'Imported duplicate',
        }),
      ])
    )
  })

})
