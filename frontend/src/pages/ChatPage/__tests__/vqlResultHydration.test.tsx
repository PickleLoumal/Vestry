import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import { expect, it, vi } from 'vitest'
import { NativeVqlRow } from '../NativeVqlRow'
import type { ChatTranscriptStore } from '../chatTranscriptStore'
import type { ChatMessage } from '../types'
import { readVqlPages, useVqlEvidenceSource, VqlEvidenceReader } from '../vqlEvidence'

type Resolve = NonNullable<ChatTranscriptStore['resolveEvidence']>
type Evidence = Awaited<ReturnType<Resolve>>
const resultId = 'a'.repeat(32)
const sample = { result_id: resultId, columns: { name: {}, depth: {} }, row_count: { value: '1' } }
const fieldRef = (field: string) => `vql://results/${resultId}#/rows/0/${field}`
const value = (display: string) =>
  ({ item: { display_value: display } }) as MaterializedToolEvidence

function renderOpenResult(view: Parameters<typeof render>[0]) {
  const result = render(view)
  fireEvent.click(screen.getByRole('button', { name: /Queried/ }))
  return result
}

function Result({
  resolve,
  version,
  active = true,
  session = 'session',
  table = sample,
}: {
  resolve: Resolve
  version?: number
  active?: boolean
  session?: string
  table?: Record<string, unknown>
}) {
  const message: ChatMessage = {
    id: 1,
    role: 'strategist',
    timestamp: '',
    content: '',
    streamComplete: !active,
    ...(version !== undefined && { evidenceFrontier: { runId: 'run', version } }),
  }
  const source = useVqlEvidenceSource(resolve, session, message)
  return (
    <VqlEvidenceReader.Provider value={source}>
        <NativeVqlRow
          toolName="vql_query"
          metadata={{}}
          details={{
            status: 'success',
            arguments: { domain: 'category' },
            output: { items: { selected: table } },
          }}
        />
    </VqlEvidenceReader.Provider>
  )
}

it('keeps the same open result ready for its publication and reads only unproven cells at newer frontiers', async () => {
  const refs = [fieldRef('name'), fieldRef('depth')]
  const resolve = vi
    .fn<Resolve>()
    .mockResolvedValueOnce({})
    .mockResolvedValueOnce({ [refs[0]]: value('Museums') })
    .mockResolvedValueOnce({ [refs[1]]: value('0') })
  const { rerender } = renderOpenResult(<Result resolve={resolve} />)
  expect(screen.getByRole('status')).toHaveTextContent('Loading')
  expect(resolve).not.toHaveBeenCalled()
  await act(async () => rerender(<Result resolve={resolve} version={39} />))
  expect(screen.queryByText(/unavailable/i)).toBeNull()
  await act(async () => rerender(<Result resolve={resolve} version={63} />))
  expect(screen.getByText('Museums')).toBeVisible()
  await act(async () => rerender(<Result resolve={resolve} version={64} />))
  expect(screen.getByText('0')).toBeVisible()
  await act(async () => rerender(<Result resolve={resolve} version={100} active={false} />))
  expect(resolve.mock.calls.map((call) => call[3])).toEqual([refs, refs, [refs[1]]])
  expect(resolve.mock.calls.every((call) => call[0] === 'session' && call[1] === 'run')).toBe(true)
})

it('retains available values, separates a failed read from a missing value, and retries only missing coordinates', async () => {
  const refs = [fieldRef('name'), fieldRef('depth')]
  const resolve = vi
    .fn<Resolve>()
    .mockResolvedValueOnce({ [refs[0]]: value('Museums') })
    .mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValueOnce({ [refs[1]]: value('0') })
  renderOpenResult(<Result resolve={resolve} version={2} active={false} />)
  expect(await screen.findByText('Museums')).toBeVisible()
  expect(screen.getByText(/Some values unavailable/)).toBeVisible()
  await act(async () =>
    fireEvent.click(screen.getByRole('button', { name: 'Retry loading results' }))
  )
  expect(screen.getByText('Museums')).toBeVisible()
  await act(async () =>
    fireEvent.click(screen.getByRole('button', { name: 'Retry loading results' }))
  )
  expect(screen.getByText('0')).toBeVisible()
  expect(resolve.mock.calls.map((call) => call[3])).toEqual([refs, [refs[1]], [refs[1]]])
})

it('does not show a previous session’s delayed result or reuse its reader', async () => {
  let complete!: (found: Evidence) => void
  const resolve = vi
    .fn<Resolve>()
    .mockImplementationOnce(
      () =>
        new Promise((done) => {
          complete = done
        })
    )
    .mockResolvedValueOnce({})
  const { rerender } = renderOpenResult(<Result resolve={resolve} version={7} />)
  await waitFor(() => expect(resolve).toHaveBeenCalledTimes(1))
  await act(async () =>
    rerender(<Result resolve={resolve} version={7} session="other" active={false} />)
  )
  await act(async () => complete({ [fieldRef('name')]: value('Private to first session') }))
  expect(screen.queryByText('Private to first session')).toBeNull()
  expect(screen.getByText(/Values unavailable/)).toBeVisible()
  expect(resolve.mock.calls.map((call) => call[0])).toEqual(['session', 'other'])
})

it('preserves inline nulls, zero and false, quotes result field coordinates, and does not request a certified empty page', async () => {
  const ref = fieldRef('region~1district~0%21')
  const resolve = vi.fn<Resolve>().mockResolvedValue({ [ref]: value('Zone A') })
  const table = {
    result_id: resultId,
    columns: { name: {}, depth: {}, enabled: {}, 'region/district~!': {} },
    row_count: { value: '1' },
    rows: [{ name: { value: null }, depth: { value: 0 }, enabled: { value: false } }],
  }
  const { rerender } = renderOpenResult(<Result resolve={resolve} version={4} active={false} table={table} />)
  expect(await screen.findByText('Zone A')).toBeVisible()
  expect(screen.getByText('—')).toBeVisible()
  expect(screen.getByText('0')).toBeVisible()
  expect(screen.getByText('false')).toBeVisible()
  expect(resolve.mock.calls[0][3]).toEqual([ref])
  rerender(
    <Result
      resolve={resolve}
      version={4}
      active={false}
      table={{ ...sample, row_count: { value: '0' } }}
    />
  )
  expect(screen.getByText('No matches')).toBeVisible()
  expect(resolve).toHaveBeenCalledTimes(1)
})

it('shares overlapping in-flight pages within a frontier and limits each API call to 128 references', async () => {
  const releases: Array<() => void> = []
  const resolve = vi.fn(
    (refs: string[]) =>
      new Promise<Evidence>((done) =>
        releases.push(() => done(Object.fromEntries(refs.map((ref) => [ref, value('field')]))))
      )
  )
  const read = readVqlPages(resolve)
  const refs = Array.from({ length: 150 }, (_, i) => `v${i + 1}`)
  const pending = [read(refs.slice(0, 140)), read(refs.slice(125))]
  expect(resolve.mock.calls.map(([batch]) => batch.length)).toEqual([128, 12, 10])
  releases.forEach((release) => release())
  const [first, second] = await Promise.all(pending)
  expect(Object.keys(first)).toEqual(refs.slice(0, 140))
  expect(Object.keys(second)).toEqual(refs.slice(125))
})

it('keeps a successful batch on screen when another fails and retries the remaining field', async () => {
  const fields = Array.from({ length: 129 }, (_, i) => 'field_' + i)
  const table = { ...sample, columns: Object.fromEntries(fields.map((field) => [field, {}])) }
  const resolve = vi
    .fn<Resolve>()
    .mockImplementationOnce(async (_session, _run, _version, refs) =>
      Object.fromEntries(refs.map((ref) => [ref, value('already read')]))
    )
    .mockRejectedValueOnce(new Error('temporarily offline'))
    .mockResolvedValueOnce({ [fieldRef('field_128')]: value('recovered') })
  renderOpenResult(<Result resolve={resolve} version={5} active={false} table={table} />)
  expect(await screen.findAllByText('already read')).toHaveLength(128)
  expect(screen.queryByText(/No matches|Values unavailable/)).toBeNull()
  await act(async () =>
    fireEvent.click(screen.getByRole('button', { name: 'Retry loading results' }))
  )
  expect(screen.getByText('recovered')).toBeVisible()
  expect(resolve.mock.calls.map((call) => call[3].length)).toEqual([128, 1, 1])
})

it('cannot replace a newer result with a late empty response from the same turn', async () => {
  let finishOld!: (found: Evidence) => void
  const resolve = vi
    .fn<Resolve>()
    .mockImplementationOnce(
      () =>
        new Promise((done) => {
          finishOld = done
        })
    )
    .mockImplementationOnce(async (_s, _r, _v, refs) =>
      Object.fromEntries(refs.map((ref) => [ref, value('published')]))
    )
  const { rerender } = renderOpenResult(<Result resolve={resolve} version={39} />)
  await waitFor(() => expect(resolve).toHaveBeenCalledTimes(1))
  await act(async () => rerender(<Result resolve={resolve} version={63} />))
  expect(screen.getAllByText('published')).toHaveLength(2)
  await act(async () => finishOld({}))
  expect(screen.getAllByText('published')).toHaveLength(2)
  expect(screen.queryByText(/unavailable/i)).toBeNull()
})

it('shows the row period and amounts for cash flow and folds shared query dates out of every row', () => {
  const row = { window_start_date: '2025-12-01', window_end_date: '2026-12-05', currency: 'HKD', period: '2026-12', income: '100', expense: '25', net: '75', is_partial: true }
  const table = { relation: {domain: 'financial', view: 'cashflow'}, scope: {start_date: row.window_start_date, end_date: row.window_end_date}, columns: Object.fromEntries(Object.keys(row).map(field => [field, {}])), rows: [row, {...row, currency: 'USD', period: '2026-11', is_partial: false}] }
  renderOpenResult(<Result resolve={vi.fn()} table={table} />)
  expect(screen.getAllByRole('columnheader').map(node => node.textContent)).toEqual(['Period', 'Income', 'Expense', 'Net'])
  expect(screen.getByText('75 USD')).toBeVisible()
  expect(screen.getByText('75 HKD')).toBeVisible()
  expect(screen.getByRole('table').closest('.vcw-activity-detail-rail')).toBeNull()
})

it('shows shared financial coverage once and keeps distinct observed intervals and the native goal health indicators', () => {
  const states = ['critical', 'unknown', 'healthy', 'at_risk']
  const fields = ['health', 'observation.window_start', 'observation.window_end', 'observation.canonical_value', 'observation.unit', 'observation.availability']
  const table = { relation: {domain: 'goal', view: 'factors'}, columns: Object.fromEntries(fields.map(field => [field, {}])), rows: states.map((health, index) => ({
    health, 'observation.window_start': '2026-06-01', 'observation.window_end': index ? '2026-11-30' : '2026-10-31', 'observation.canonical_value': '8', 'observation.unit':'months', 'observation.availability':'available'
  })) }
  const {container, rerender} = renderOpenResult(<Result resolve={vi.fn()} table={table} />)
  expect(screen.getAllByRole('columnheader').map(node => node.textContent)).toEqual(['Health', 'Period range', 'Value'])
  expect([...container.querySelectorAll('[data-health-state]')].map(node => node.textContent)).toEqual(['Off track', 'No update', 'On track', 'At risk'])
  expect(screen.getAllByText(/Oct 31/)).toHaveLength(1)
  expect(screen.getAllByText(/Nov 30/)).toHaveLength(3)
  expect(screen.getAllByText('8 months')).toHaveLength(4)
  const row = {path:'Travel',amount:'205 HKD',currency:'HKD',window:'last_6_complete_months',window_start_date: '2026-06-01',window_end_date: '2026-11-30'}
  rerender(<Result resolve={vi.fn()} table={{relation:{domain:'financial',view:'expense_categories'}, scope:{start_date:row.window_start_date,end_date:row.window_end_date}, columns:Object.fromEntries(Object.keys(row).map(f=>[f,{}])), rows:[row,{...row, path:'Groceries'}]}} />)
  expect(screen.getAllByRole('columnheader').map(node => node.textContent)).toEqual(['Category','Amount'])
  expect(screen.getAllByText(/Period range.*Nov 30/)).toHaveLength(1)
  expect(screen.queryByText(row.window)).toBeNull()
})

it('shows direction on the native and reporting amounts of individual ledger transactions', () => {
  const columns = { amount: {}, currency: {}, entry_kind: {}, 'reporting_amount.amount': {}, 'reporting_amount.currency': {} }
  const rows = [
    { amount: '4,603.31 HKD', entry_kind: 'expense' },
    { amount: '+200', currency: 'CNY', entry_kind: 'income', 'reporting_amount.amount': '220 HKD' },
    { amount: '−19.00', currency: 'HKD', entry_kind: 'subscription_charge' },
    { amount: '800 HKD', entry_kind: 'transfer' },
  ]
  const table = { relation: { domain: 'transaction' }, grain: ['transaction_id'], columns, rows, row_count: rows.length }
  const resolve = vi.fn<Resolve>()
  const { rerender } = renderOpenResult(<Result table={table} resolve={resolve} />)
  expect(screen.queryByRole('columnheader', { name: 'Entry kind' })).toBeNull()
  for (const value of ['−4,603.31 HKD', '+200 CNY', '+220 HKD', '−19.00 HKD', '800 HKD']) {
    expect(screen.getByText(value)).toBeVisible()
  }

  // The filtered non-trip query only projects the amount. Its saved scope still
  // records that each result is an expense.
  const filtered = {
    ...table, columns: { amount: {}, currency: {} }, rows: [{ amount: '50.70', currency: 'HKD' }], row_count: 1,
    scope: { relational_predicates: [{ field: 'transaction_type', op: 'eq', value: 'expense', negate: false }] },
  }
  rerender(<Result table={filtered} resolve={resolve} />)
  expect(screen.getByText('−50.70 HKD')).toBeVisible()
  rerender(<Result table={{ ...filtered, grain: ['transaction_date'] }} resolve={resolve} />)
  expect(screen.getByText('50.70 HKD')).toBeVisible()
})
