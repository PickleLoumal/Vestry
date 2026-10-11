import { beforeEach, describe, expect, it, vi } from 'vitest'

const customFetch = vi.hoisted(() => vi.fn())

vi.mock('@/shared/api', () => ({ customFetch }))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: 'models-test-user' } }) }))

import { hasPersistedOverrides, modeIdForSlot, resetModelPreferences } from './AiModelsPage'

describe('AI model preference contracts', () => {
  beforeEach(() => {
    customFetch.mockReset()
  })

  it('resets persisted overrides with an empty slot payload', async () => {
    customFetch.mockResolvedValue({ version: 1, slots: [] })

    await resetModelPreferences(['csv_import'])

    expect(customFetch).toHaveBeenCalledWith('/agents/model-preferences', {
      method: 'PUT',
      body: { slots: [], scope: ['csv_import'] },
    })
  })

  it('only enables reset for persisted override sources', () => {
    expect(hasPersistedOverrides([{ source: 'catalog' }])).toBe(false)
    expect(hasPersistedOverrides([{ source: 'settings' }])).toBe(false)
    expect(hasPersistedOverrides([{ source: 'override' }])).toBe(true)
  })

  it('rejects a missing mode instead of inventing a runtime profile', () => {
    expect(() =>
      modeIdForSlot({
        provider: 'deepseek',
        model: 'deepseek-flash',
        mode: null,
      })
    ).toThrow('missing a matching runtime mode')
  })
})

it('omits fixed bindings and saves only the page-owned settings', async () => {
  const { render, screen, fireEvent, waitFor } = await import('@testing-library/react')
  const { createElement } = await import('react')
  const { MemoryRouter } = await import('react-router')
  const { QueryClient, QueryClientProvider } = await import('@tanstack/react-query')
  const { AiModelsPage } = await import('./AiModelsPage')
  const slots = [
    {
      slot: 'transaction_defaults',
      provider: 'typesafe',
      model: 'jev-1.13.0',
      mode: null,
      enabled: true,
      has_enable_flag: false,
      title: 'Quick suggestions',
      description: 'Suggest defaults',
      group: 'Transactions',
      allowed_keys: ['typesafe:jev-1.13.0'],
      source: 'catalog',
    },
    {
      slot: 'csv_import',
      provider: 'deepseek',
      model: 'deepseek-flash',
      mode: 'deepseek-flash-effort-low',
      enabled: true,
      has_enable_flag: true,
      title: 'CSV import',
      description: 'Import rows',
      group: 'Imports',
      allowed_keys: ['deepseek:deepseek-flash'],
      source: 'catalog',
    },
  ]
  customFetch.mockResolvedValue({ version: 1, slots })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    createElement(
      QueryClientProvider,
      { client },
      createElement(MemoryRouter, null, createElement(AiModelsPage))
    )
  )
  expect(await screen.findByText('CSV import')).toBeInTheDocument()
  expect(screen.queryByText('Quick suggestions')).not.toBeInTheDocument()
  expect(screen.queryByLabelText('Model for Quick suggestions')).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('switch', { name: 'Enable CSV import' }))
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
  await waitFor(() =>
    expect(customFetch).toHaveBeenCalledWith('/agents/model-preferences', {
      method: 'PUT',
      body: {
        scope: ['csv_import'],
        slots: [
          {
            slot: 'csv_import',
            provider: 'deepseek',
            model: 'deepseek-flash',
            mode: 'deepseek-flash-effort-low',
            enabled: false,
          },
        ],
      },
    })
  )
  view.unmount()
})
