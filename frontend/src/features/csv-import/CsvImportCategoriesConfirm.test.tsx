import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  CsvImportCategoriesConfirm,
  buildCsvCategoryTree,
  toCategoryRequestTree,
} from './CsvImportCategoriesConfirm'
import { listCsvImportCategoryStrategies } from './api'
import type { CsvImportSession } from './types'

vi.mock('./api', () => ({
  listCsvImportCategoryStrategies: vi.fn(),
}))

function makeSession(overrides: Partial<CsvImportSession> = {}): CsvImportSession {
  return {
    id: 'import-1',
    status: 'ready',
    version: 5,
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
    category_matches: [
      {
        source_value: 'Dining',
        path: ['Food & drink', 'Dining'],
        resolution: 'create',
        proposal_key: 'category:dining',
        entity_type: 'expense',
      },
    ],
    entity_setup: {
      accounts_confirmed_at: '2026-07-17T01:00:30Z',
      categories_confirmed_at: null,
    },
    created_at: '2026-07-17T01:00:00Z',
    updated_at: '2026-07-17T01:01:00Z',
    ...overrides,
  }
}

describe('CsvImportCategoriesConfirm helpers', () => {
  it('builds a nested CSV tree and clears entity_id after rename', () => {
    const tree = buildCsvCategoryTree([
      {
        source_value: 'Dining',
        path: ['Food & drink', 'Dining'],
        entity_id: 'category-1',
        resolution: 'reuse',
        entity_type: 'expense',
        transaction_count: 3,
      },
      {
        source_value: 'Food & drink',
        path: ['Food & drink'],
        resolution: 'create',
        entity_type: 'expense',
        transaction_count: 2,
      },
    ])
    expect(tree).toHaveLength(1)
    expect(tree[0]?.name).toBe('Food & drink')
    expect(tree[0]?.transactionCount).toBe(2)
    expect(tree[0]?.children[0]?.entityId).toBe('category-1')
    expect(tree[0]?.children[0]?.transactionCount).toBe(3)

    const renamed = structuredClone(tree)
    renamed[0]!.children[0]!.name = 'Restaurants'
    expect(toCategoryRequestTree(renamed)[0]?.children?.[0]).toEqual(
      expect.objectContaining({
        name: 'Restaurants',
        entity_id: null,
        source_values: ['Dining'],
      })
    )
  })
})

describe('CsvImportCategoriesConfirm', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('confirms the editable CSV category tree', () => {
    const onConfirm = vi.fn()
    render(
      <MemoryRouter>
        <CsvImportCategoriesConfirm
          session={makeSession()}
          pending={false}
          error={null}
          onConfirm={onConfirm}
        />
      </MemoryRouter>
    )

    expect(screen.getByTestId('csv-categories-confirm')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Confirm your category tree' })).toBeInTheDocument()
    // The real categories table renders per type, without the legacy per-row controls.
    expect(screen.getByRole('region', { name: 'Expense categories' })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Income categories' })).not.toBeInTheDocument()
    expect(screen.getByDisplayValue('Food & drink')).toBeInTheDocument()
    expect(screen.getByDisplayValue('Dining')).toBeInTheDocument()
    expect(screen.queryByText('Last applied')).not.toBeInTheDocument()
    expect(screen.queryByText('Created')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Actions for Dining' }))
    expect(screen.queryByRole('button', { name: 'View transactions' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Confirm categories' }))

    expect(onConfirm).toHaveBeenCalledWith({
      source: 'csv',
      strategyId: null,
      tree: [
        expect.objectContaining({
          name: 'Food & drink',
          category_type: 'expense',
          children: [
            expect.objectContaining({
              name: 'Dining',
              source_values: ['Dining'],
            }),
          ],
        }),
      ],
    })
  })

  it('previews onboarding templates on hover while confirming only the clicked selection', async () => {
    const onConfirm = vi.fn()
    render(
      <CsvImportCategoriesConfirm
        session={makeSession({ category_matches: [] })}
        appearance="onboarding"
        pending={false}
        error={null}
        onConfirm={onConfirm}
        strategiesOverride={[
          {
            id: 'first',
            name: 'First template',
            description: '',
            tree: [
              {
                name: 'Housing',
                category_type: 'expense',
                children: [{ name: 'Rent', category_type: 'expense', children: [] }],
              },
            ],
          },
          {
            id: 'second',
            name: 'Second template',
            description: '',
            tree: [
              {
                name: 'Income',
                category_type: 'income',
                children: [{ name: 'Salary', category_type: 'income', children: [] }],
              },
            ],
          },
        ]}
      />
    )
    const first = screen.getByRole('button', { name: /First template/ })
    const second = screen.getByRole('button', { name: /Second template/ })
    fireEvent.mouseEnter(first)
    const panel = await screen.findByRole('complementary', { name: 'Template preview' })
    await waitFor(() => expect(within(panel).getByText('Rent')).toBeVisible())
    expect(screen.getByTestId('csv-categories-confirm')).toContainElement(panel)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(first).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: 'Confirm categories' })).toBeDisabled()

    fireEvent.focus(first)
    fireEvent.click(first)
    fireEvent.mouseLeave(first)
    fireEvent.mouseEnter(second)
    await waitFor(() => expect(within(panel).getByText('Salary')).toBeVisible())
    expect(within(panel).queryByText('Rent')).not.toBeInTheDocument()
    const hoveredPreview = panel.firstElementChild
    fireEvent.blur(first)
    expect(within(panel).getByText('Salary')).toBeInTheDocument()
    expect(panel.firstElementChild).toBe(hoveredPreview)
    expect(first).toHaveAttribute('aria-pressed', 'true')
    expect(second).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(screen.getByRole('button', { name: 'Confirm categories' }))
    expect(onConfirm).toHaveBeenLastCalledWith(
      expect.objectContaining({
        strategyId: 'first',
        tree: [expect.objectContaining({ name: 'Housing' })],
      })
    )

    fireEvent.mouseLeave(second)
    await waitFor(() => expect(within(panel).getByText('Rent')).toBeVisible())
    fireEvent.focus(second)
    await waitFor(() => expect(within(panel).getByText('Salary')).toBeVisible())
    const selectedPreview = panel.firstElementChild
    fireEvent.click(second)
    fireEvent.blur(second)
    fireEvent.click(screen.getByRole('button', { name: 'Confirm categories' }))
    expect(panel.firstElementChild).toBe(selectedPreview)
    expect(onConfirm).toHaveBeenLastCalledWith(expect.objectContaining({ strategyId: 'second' }))
  })

  it('loads strategy presets when the file has no category column', async () => {
    vi.mocked(listCsvImportCategoryStrategies).mockResolvedValue([
      {
        id: 'essentials',
        name: 'Essentials',
        description: 'Compact starter tree.',
        tree: [
          {
            name: 'Food & drink',
            category_type: 'expense',
            children: [{ name: 'Dining', category_type: 'expense', children: [] }],
          },
        ],
      },
    ])
    const onConfirm = vi.fn()

    render(
      <MemoryRouter>
        <CsvImportCategoriesConfirm
          session={makeSession({ category_matches: [] })}
          pending={false}
          error={null}
          onConfirm={onConfirm}
        />
      </MemoryRouter>
    )

    expect(await screen.findByText('Essentials')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Essentials.*Compact starter/ }))
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Confirm categories' })).toBeEnabled()
    })
    fireEvent.click(screen.getByRole('button', { name: 'Confirm categories' }))

    expect(onConfirm).toHaveBeenCalledWith({
      source: 'strategy',
      strategyId: 'essentials',
      tree: [
        expect.objectContaining({
          name: 'Food & drink',
          children: [expect.objectContaining({ name: 'Dining' })],
        }),
      ],
    })
  })
})
