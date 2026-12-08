import { Shimmer } from '@/components/ai-elements/shimmer'
import { LinearGoalHealthStatus } from '@/components/goals/LinearGoalHealthStatus'
import { BudgetHealthStatus } from '@/components/budgeting/BudgetHealthStatus'
import { GoalHealth } from '@/shared/api/generated/model/goalHealth'
import { BudgetForecastHealth } from '@/shared/api/generated/model/budgetForecastHealth'
import { workStatusLabels } from './workActivity'
import { CodexAnalysisShell } from '@/components/codex/CodexAnalysisShell'
import { VestryDataTable } from '@/components/ui/VestryDataTable'
import { ConfidenceMeter } from '@/components/common/ConfidenceMeter'
import { CommentaryBookIcon, CommentaryTerminalIcon } from '@/components/ui/Icons'
import { createLiveEvidenceIndex } from '@/components/widgets/liveEvidenceReferences'
import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import {
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { ActivityDisclosure } from './CommentaryDisclosure'
import { ToolActivityHost } from './ToolActivityHost'
import type { ToolActivityDetails } from './types'
import { nativeVqlPresentation, vqlMetricExpressions, vqlRowCount } from './vqlActivity'
import { IncompleteVqlPage, type ReadVqlEvidence, VqlEvidenceReader } from './vqlEvidence'

type Fields = Record<string, unknown>
type Evidence = Record<string, MaterializedToolEvidence>
const record = (value: unknown): Fields =>
  value !== null && typeof value === 'object' && !Array.isArray(value) ? (value as Fields) : {}
const text = (value: unknown) => (typeof value === 'string' ? value : '')
const cellText = (value: unknown): string =>
  value == null ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value)
const PAGE_SIZE = 10
const resultId = (table: Fields) =>
  typeof table.result_id === 'string' && /^[a-f0-9]{32}$/.test(table.result_id) ? table.result_id : null

const columnLabels: Record<string, string> = {
    amt: 'Amount', cnt: 'Count', n: 'Count', qty: 'Quantity', avg: 'Average',
    liab: 'Liabilities', asset_amount: 'Assets', liability_amount: 'Liabilities',
    position_kind: 'Position type', currency_code: 'Currency', category_path: 'Category',
    apr: 'Annual percentage rate', apy: 'Annual percentage yield',
    card_last4: 'Last four digits', card_network: 'Card network',
    transaction_id: 'Transaction', position_id: 'Position', account_id: 'Account',
    transaction_date: 'Date',
    source_account: 'Account',
    source_account_id: 'From account',
    destination_account_id: 'To account',
    category_id: 'Category',
    transaction_type: 'Type',
    'definition.title': 'Goal', 'definition.purpose': 'Purpose', 'assessment.health': 'Goal health',
    goal_title: 'Goal', lifecycle_state: 'Status', metric_key: 'Metric',
    'observation.canonical_value': 'Value', 'observation.unit': 'Unit',
    window_start_date: 'Start date', window_end_date: 'End date',
    'observation.window_start': 'Start date', 'observation.window_end': 'End date',
    path: 'Category', shortfall_to_healthy: 'Shortfall',
    'reporting_amount.amount': 'Reporting amount',
    'reporting_amount.currency': 'Reporting currency',
  }

function fieldLabel(field: string) {
  return (
    columnLabels[field] ??
    field
      .replaceAll('_', ' ')
      .replaceAll('.', ' ')
      .replace(/^./, (c) => c.toUpperCase())
  )
}

type EvidenceIndex = ReadonlyMap<string, MaterializedToolEvidence>
const noEvidence: Evidence = {}

function pageCells(
  table: Fields,
  fields: string[],
  start: number,
  length: number,
  evidence: EvidenceIndex
) {
  return Array.from({ length }, (_, offset) => {
    const index = start + offset
    const row = Array.isArray(table.rows) ? record(table.rows[index]) : {}
    return fields.map((field) => {
      const pointer = encodeURIComponent(field.replaceAll('~', '~0').replaceAll('/', '~1')).replace(
        /[!'()*]/g,
        (char) => `%${char.charCodeAt(0).toString(16).toUpperCase()}`
      )
      const ref = `vql://results/${table.result_id}#/rows/${index}/${pointer}`
      const cell = row[field]
      const value = Object.hasOwn(row, field)
        ? cellText(Object.hasOwn(record(cell), 'value') ? record(cell).value : cell)
        : evidence.get(ref)?.item.display_value
      return { ref, value }
    })
  })
}
const missingReferences = (cells: ReturnType<typeof pageCells>) =>
  cells
    .flat()
    .filter((cell) => cell.value === undefined)
    .map((cell) => cell.ref)

function usePage(
  table: Fields,
  fields: string[],
  start: number,
  length: number,
  evidence: EvidenceIndex
) {
  const { read, owner, version, awaitingFrontier } = useContext(VqlEvidenceReader)
  const id = resultId(table)
  const [attempt, setAttempt] = useState(0)
  const cells = useMemo(
    () => pageCells(table, fields, start, length, evidence),
    [table, fields, start, length, evidence]
  )
  const missingKey = useMemo(() => missingReferences(cells).join('\n'), [cells])
  const missing = useMemo(() => missingKey ? missingKey.split('\n') : [], [missingKey])
  const [response, setResponse] = useState<{
    owner: object | null
    version: number
    attempt: number
    values: Evidence
    missing: string
    failed?: boolean
  } | null>(null)
  const previous = response && response.owner === owner && response.version <= version
    ? response : null
  const values = previous?.values ?? noEvidence
  const unresolved = useMemo(() => missing.filter((ref) => !Object.hasOwn(values, ref)), [missing, values])
  // A newer frontier can only add to this run. Keep cells already proven on this
  // page while just the unresolved coordinates wait for the next publication.
  const pageKey = unresolved.join('\n')
  const current = previous?.version === version && previous.attempt === attempt && previous.missing === pageKey

  useEffect(() => {
    if (!read || !unresolved.length || !id || current) return
    let mounted = true
    const finish = (found: Evidence, failed = false) => {
      if (mounted) setResponse({
        owner, version, attempt, values: { ...values, ...found }, failed,
        missing: unresolved.filter((ref) => !Object.hasOwn(found, ref)).join('\n'),
      })
    }
    void read(unresolved).then(
      (found) => finish(found),
      (error) => finish(error instanceof IncompleteVqlPage ? error.values : noEvidence, true)
    )
    return () => {
      mounted = false
    }
  }, [read, owner, version, unresolved, values, current, attempt, id])

  const rows = cells.map((cells) =>
    Object.fromEntries(
      cells.map(({ ref, value }, index) => [
        fields[index],
        value ?? values[ref]?.item.display_value ?? '',
      ])
    )
  )
  const unavailable = unresolved.length > 0 && unresolved.length === length * fields.length
  const failed = current && previous?.failed
  const pending = Boolean(unresolved.length && id && !failed && (
    (read && !current) || awaitingFrontier
  ))
  return {
    rows,
    loading: unavailable && pending,
    pending,
    failed,
    unavailable,
    partial: Boolean(unresolved.length && !unavailable && !pending),
    retry: read && id ? () => setAttempt((n) => n + 1) : undefined,
  }
}

const meaningful = (value: string | undefined): value is string =>
  value != null && !['', 'null', '—'].includes(value)
const internalField = (field: string) =>
  /(^id$|_id$|_score$|^exclude_from_|^external_ref$|^recorded_at$|_is_system$|_system_purpose$|(?:^|\.)(?:is_partial|include_partial)$|(?:^|\.)(?:availability|completeness|period_state)$)/.test(
    field
  )
const identifier = (value: string) => /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i.test(value)
function resultColumnLabel(field: string, query: Fields) {
  const derive = (Array.isArray(query.derive) ? query.derive : []).map(record).find(value => value.name === field)
  if (derive?.op === 'date_bucket' && typeof derive.unit === 'string') return fieldLabel(derive.unit)
  const aggregate = (Array.isArray(query.aggregates) ? query.aggregates : []).map(record).find(value => value.name === field)
  if (!aggregate) return fieldLabel(field)
  const source = text(aggregate.field)
  const subject = fieldLabel(source)
  if (aggregate.op === 'count') {
    const noun = source.endsWith('_id') ? subject : fieldLabel(text(query.domain))
    return noun ? `${noun} count` : 'Count'
  }
  const prefix: Record<string, string> = { sum: 'Total', mean: 'Average', median: 'Median', min: 'Minimum', max: 'Maximum' }
  const operation = prefix[text(aggregate.op)]
  if (!operation || !source) return fieldLabel(field)
  if (aggregate.op === 'sum' && ['asset_amount', 'liability_amount'].includes(source)) return subject
  if (source === 'reporting_amount.amount') return `${operation} amount (reporting currency)`
  return `${operation} ${subject.toLowerCase()}`
}

function resultQuery(args: Fields, name: string): Fields {
  const program = record(args.program)
  const queries = Array.isArray(program.queries) ? program.queries.map(record) : []
  const views = Array.isArray(program.views) ? program.views.map(record) : []
  const view = views.find(view => view.name === name)
  const query = queries.find(query => query.name === (view?.source ?? name))
  return view ? { ...query, ...view } : query ?? args
}

// Search operands belong with the selected result, including an empty result.
function descriptionSearchTerms(predicates: unknown): string[] {
  if (!Array.isArray(predicates)) return []
  return predicates.flatMap(value => {
    const predicate = record(value)
    if (predicate.negate) return []
    if (predicate.predicates) return descriptionSearchTerms(predicate.predicates)
    return predicate.field === 'description' && predicate.op === 'contains' && typeof predicate.value === 'string'
      ? [predicate.value] : []
  })
}

const moneyFields = new Set([
  'amount', 'income', 'expense', 'net', 'spent', 'remaining', 'net_worth', 'total_assets',
  'total_liabilities', 'liquid_assets', 'installment_commitments', 'net_worth_contribution',
  'income_total', 'expense_total', 'net_total', 'avg_monthly_income', 'avg_monthly_expense',
  'avg_monthly_net_flow', 'monthly_average.income', 'monthly_average.expense', 'monthly_average.net',
])
const monetary = (field: string) => moneyFields.has(field) || field.endsWith('_amount')
const withUnit = (value?: string, unit?: string) => {
  if (!meaningful(value)) return ''
  if (!meaningful(unit) || !/^[+−-]?[\d,]+(?:\.\d+)?$/.test(value)) return value
  return unit === 'percent' || unit === '%' ? value + '%' : value + ' ' + unit
}
const dateFormat = new Intl.DateTimeFormat('en', {
  month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC',
})
function periodRange(start?: string, end?: string) {
  if (!meaningful(start)) return meaningful(end) ? 'Through ' + end : '—'
  if (!meaningful(end)) return 'From ' + start
  if (start === end) return start
  if (/^\d{4}-\d{2}-\d{2}$/.test(start) && /^\d{4}-\d{2}-\d{2}$/.test(end)) {
    const first = Date.parse(start), last = Date.parse(end)
    if (Number.isFinite(first) && Number.isFinite(last) && first <= last) {
      return dateFormat.formatRange(first, last)
    }
  }
  return start + ' – ' + end
}

// Only pair interval endpoints. Independent dates such as transaction and due dates
// keep their own meaning, even when both happen to be present.
function rangeEnd(field: string) {
  return /(?:^|\.)(?:start_date|(?:period|window|range)_start(?:_date)?)$/.test(field)
    ? field.replace(/start(_date)?$/, 'end$1')
    : undefined
}
// Journal amounts are magnitudes. Use the posted transaction direction for
// display, including queries that project the amount but filter out the type.
const expenseKinds = new Set(['expense', 'foreign_purchase', 'subscription_charge', 'installment_charge', 'adjustment'])
function displayTransactionAmount(amount: string, direction: string | undefined) {
  if (!amount || !direction) return amount
  const sign = direction === 'income' ? '+' : expenseKinds.has(direction) ? '−' : ''
  return sign && /^[+−-]?\d/.test(amount) ? sign + amount.replace(/^[+−-]/, '') : amount
}

type ResultColumn = { field: string; label: string; numeric: boolean; end?: string; transactionDirection?: string }
function resultLayout(table: Fields, selected: string[], query: Fields) {
  const fields = resultFields(table, selected)
  const relation = record(table.relation)
  const scope = record(table.scope)
  const parentWindow = relation.domain === 'financial' && fields.includes('window_start_date') &&
    fields.includes('window_end_date') && text(scope.start_date) && text(scope.end_date)
  const hasPeriod = fields.includes('period') || fields.includes('month')
  const hidden = new Set<string>()
  const paired = new Map<string, string>()
  if (parentWindow) {
    hidden.add('window_start_date')
    hidden.add('window_end_date')
  }
  if (relation.domain === 'financial' && (parentWindow || hasPeriod)) hidden.add('window')
  const readFields = fields.filter(field => !hidden.has(field))
  for (const field of readFields) {
    const end = rangeEnd(field)
    if (end && readFields.includes(end)) {
      paired.set(field, end)
      hidden.add(end)
    }
  }
  if (readFields.some(monetary)) hidden.add('currency')
  const domain = relation.domain ?? query.domain
  const individual = Array.isArray(table.grain)
    ? table.grain.includes('transaction_id')
    : !(Array.isArray(query.group_by) && query.group_by.length) &&
      !(Array.isArray(query.aggregates) && query.aggregates.length)
  const transaction = individual && (domain === 'transaction' ||
    (['subscription', 'installment'].includes(String(domain)) && relation.view === 'charges'))
  const predicates = scope.relational_predicates ?? query.where
  const queryDirection = Array.isArray(predicates) ? predicates.map(record).find(p =>
    p.op === 'eq' && !p.negate && (p.field === 'transaction_type' || p.field === 'entry_kind')
  )?.value : undefined
  const direction = text(queryDirection) || text(scope.entry_kind)
  const hasAmount = fields.includes('amount') || fields.includes('reporting_amount.amount')
  if (transaction && hasAmount) {
    hidden.add('entry_kind')
    if (!direction && !readFields.includes('transaction_type') && !readFields.includes('entry_kind')) {
      const columns = record(table.columns)
      const source = ['transaction_type', 'entry_kind'].find(field => Object.hasOwn(columns, field))
      if (source) {
        readFields.push(source)
        hidden.add(source)
      }
    }
  }
  if (readFields.includes('amount')) {
    hidden.add('reporting_amount.amount')
    hidden.add('reporting_amount.currency')
  }
  if (readFields.includes('observation.canonical_value')) hidden.add('observation.unit')
  const columns: ResultColumn[] = readFields.filter(field => !hidden.has(field)).map(field => ({
    field, end: paired.get(field),
    transactionDirection: transaction && (field === 'amount' || field === 'reporting_amount.amount')
      ? text(direction) : undefined,
    label: paired.has(field) ? 'Period range' : resultColumnLabel(field, query),
    numeric: record(record(table.columns)[field]).type === 'quantity',
  }))
  return {
    fields: transaction && hasAmount && direction ? readFields.filter(field => field !== 'entry_kind') : readFields, columns,
    sharedRange: parentWindow && !hasPeriod ? periodRange(text(scope.start_date), text(scope.end_date)) : null,
  }
}

function resultCell({field, end, transactionDirection}: ResultColumn, row: Record<string, string>, domain: unknown) {
  const value = row[field]
  if (end) return periodRange(value, row[end])
  const direction = transactionDirection === undefined ? undefined
    : row.transaction_type || row.entry_kind || transactionDirection
  if (field === 'amount') {
    const amount = displayTransactionAmount(withUnit(value, row.currency), direction)
    const reporting = displayTransactionAmount(withUnit(row['reporting_amount.amount'], row['reporting_amount.currency']), direction)
    return <>{amount || '—'}{reporting && reporting !== amount &&
      <span className="block text-muted-foreground" title="Reporting amount">{reporting}</span>}</>
  }
  if (!meaningful(value)) return '—'
  if (field === 'reporting_amount.amount' && transactionDirection !== undefined) {
    return displayTransactionAmount(withUnit(value, row['reporting_amount.currency']), direction)
  }
  if (field === 'health' || field === 'assessment.health') {
    if (domain === 'budget' && Object.hasOwn(BudgetForecastHealth, value))
      return <BudgetHealthStatus health={BudgetForecastHealth[value as keyof typeof BudgetForecastHealth]} />
    if (Object.hasOwn(GoalHealth, value))
      return <LinearGoalHealthStatus health={GoalHealth[value as keyof typeof GoalHealth]} />
  }
  if (field === 'observation.canonical_value') return withUnit(value, row['observation.unit'])
  if (monetary(field)) return withUnit(value, row.currency)
  if (['position_kind', 'type', 'transaction_type', 'frequency', 'status', 'lifecycle_state', 'metric_key'].includes(field)) {
    return fieldLabel(value)
  }
  if (field === 'card_last4') return `•••• ${value}`
  return value
}

function ResultPage({ table, fields, visibleColumns, start, length, evidence, more }: {
  table: Fields; fields: string[]; visibleColumns: ResultColumn[]; start: number; length: number; evidence: EvidenceIndex; more?: ReactNode
}) {
  const { rows, loading, failed, unavailable, partial, retry } = usePage(table, fields, start, length, evidence)
  const retryButton = retry && <button type="button" className="underline" onClick={retry}>Retry loading results</button>
  const notice = loading ? <output>Loading…</output> : unavailable ?
    (failed ? retryButton : <>Values unavailable {retryButton}</>) :
    partial ? <>Some values unavailable {retryButton}</> : null
  const domain = record(table.relation).domain
  return <tbody>
    {!loading && !unavailable && rows.map((row, index) => <tr key={start + index}>
      {visibleColumns.map(column => <td key={column.field} className={column.numeric ? 'whitespace-nowrap text-right tabular-nums' : undefined}>
        {resultCell(column, row, domain)}
      </td>)}
    </tr>)}
    {notice && <tr><td colSpan={visibleColumns.length}>{notice}</td></tr>}
    {more && <tr aria-hidden="true"><td colSpan={visibleColumns.length} style={{padding: 0}}>{more}</td></tr>}
  </tbody>
}

const TRANSACTION_FIELDS = [
  'description',
  'amount',
  'currency',
  'transaction_date',
  'source_account',
  'destination_account',
  'category',
  'reporting_amount.amount',
  'reporting_amount.currency',
]

function MoreRows({ show }: { show: () => void }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const end = ref.current
    if (!end) return
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          observer.disconnect()
          show()
        }
      },
      { root: end.closest('.vestry-data-table-shell') }
    )
    observer.observe(end)
    return () => observer.disconnect()
  }, [show])
  return <div ref={ref} aria-hidden="true" className="h-px" />
}

function resultFields(table: Fields, selected: string[]) {
  const columns = record(table.columns)
  const available = Object.keys(columns)
  const defaults = Array.isArray(table.default_columns)
    ? table.default_columns.filter(
        (f): f is string => typeof f === 'string' && Object.hasOwn(columns, f)
      )
    : []
  const specified = selected.filter((f) => Object.hasOwn(columns, f))
  if (specified.length) {
    const visible = specified.filter((field) => !internalField(field))
    return visible
  }
  if (
    Object.hasOwn(columns, 'description') &&
    Object.hasOwn(columns, 'amount') &&
    Object.hasOwn(columns, 'transaction_date')
  ) {
    return TRANSACTION_FIELDS.filter((f) => Object.hasOwn(columns, f))
  }
  const candidates = defaults.length ? defaults : available
  const visible = candidates.filter((field) => !internalField(field))
  return visible
}

function ResultTable({
  table,
  evidence,
  selected,
  query,
}: { table: Fields; evidence: EvidenceIndex; selected: string[]; query: Fields }) {
  const [pages, setPages] = useState(1)
  const count = vqlRowCount(table)
  const {fields, columns: visibleColumns, sharedRange} = useMemo(
    () => resultLayout(table, selected, query), [table, selected, query]
  )
  const hasMore = count != null && pages * PAGE_SIZE < count
  if (table.availability === 'unavailable') return <p>Result unavailable</p>
  const terms = [...new Set(descriptionSearchTerms(query.where))].join(' · ')
  if (count === 0) return <><p>No matches</p>{terms && <p>{terms}</p>}</>
  if (count == null || !Number.isSafeInteger(count) || count < 0) return <p>Result unavailable</p>
  if (!visibleColumns.length && !sharedRange) return null
  return (
    <VestryDataTable data-vql-scroll aria-label="Ledger query results" activity>
      {(terms || sharedRange) && <caption className="px-4 py-2 text-left text-muted-foreground">
        {[terms, sharedRange && `Period range · ${sharedRange}`].filter(Boolean).join(' · ')}
      </caption>}
      <thead><tr>{visibleColumns.map(column => <th key={column.field} scope="col"
        className={column.numeric ? 'text-right' : undefined}>
        {column.label}
      </th>)}</tr></thead>
      {Array.from({ length: pages }, (_, page) => (
        <ResultPage
          key={page}
          table={table}
          fields={fields}
          visibleColumns={visibleColumns}
          start={page * PAGE_SIZE}
          length={Math.min(PAGE_SIZE, count - page * PAGE_SIZE)}
          evidence={evidence}
          more={
            hasMore && page === pages - 1 ? <MoreRows show={() => setPages(pages + 1)} /> : null
          }
        />
      ))}
    </VestryDataTable>
  )
}

const suggestionFields = [
  'category_path',
  'category',
  'budget_tag',
  'top_category_confidence',
  'tag_confidence',
]

function BookingSuggestion({
  table,
  evidence,
  fields,
}: { table: Fields; evidence: EvidenceIndex; fields: string[] }) {
  const { rows, loading, pending, partial, failed, unavailable, retry } = usePage(table, fields, 0, 1, evidence)
  if (failed)
    return (
      <button type="button" onClick={retry}>
        Retry loading suggestions
      </button>
    )
  if (loading) return <output>Loading…</output>
  if (unavailable) return <p>Result unavailable</p>
  const row = rows[0]
  const category = [row.category_path, row.category].find(
    (value) => meaningful(value) && !identifier(value)
  )
  const matches = [
    ['Category', category, row.top_category_confidence],
    ['Budget tag', row.budget_tag, row.tag_confidence],
  ].filter(([, value]) => meaningful(value))
  if (!matches.length) return pending ? <output>Loading…</output>
    : <p>{partial ? 'Result unavailable' : 'No suggestions'}</p>
  return (
    <VestryDataTable activity aria-label="Booking suggestions">
      <tbody>
      {matches.map(([name, value, confidence]) => (
        <tr key={name}>
          <th scope="row">{name}</th>
          <td><span className="inline-flex items-baseline gap-1.5">
            {value}
            {(confidence === 'low' || confidence === 'medium' || confidence === 'high') && (
              <ConfidenceMeter
                level={confidence}
                percent={0}
                showPercent={false}
                title={`${confidence} confidence`}
                aria-label={`${confidence} confidence`}
              />
            )}
          </span></td>
        </tr>
      ))}
      </tbody>
    </VestryDataTable>
  )
}

const requestedColumns = (args: Fields): string[] => Array.isArray(args.columns)
  ? args.columns.filter((column): column is string => typeof column === 'string') : []
const matchingFields = (single: Fields | null) =>
  suggestionFields.filter((field) => Object.hasOwn(record(single?.columns), field))

/** The result header and the first group header warm the same cached evidence page. */
export function prepareNativeVqlPage(
  read: ReadVqlEvidence | null, presentation: ReturnType<typeof nativeVqlPresentation>,
  args: unknown, liveEvidence: MaterializedToolEvidence[] = []
) {
  if (!read || presentation.emptyInHeader) return
  const evidence = createLiveEvidenceIndex(liveEvidence)
  const selected = requestedColumns(record(args))
  const metricNames = new Set(vqlMetricExpressions(args).map(metric => metric.name))
  for (const [name, value] of presentation.items) {
    if (metricNames.size && !metricNames.has(name)) continue
    const table = record(value)
    if (!resultId(table)) continue
    const fields = metricNames.size ? scalarField : presentation.suggestion ? matchingFields(presentation.single) : resultLayout(table, selected, resultQuery(record(args), name)).fields
    const count = Math.min(metricNames.size || presentation.suggestion ? 1 : PAGE_SIZE, vqlRowCount(table) ?? 0)
    const refs = missingReferences(pageCells(table, fields, 0, count, evidence))
    if (refs.length) void read(refs).catch(() => {})
  }
}

const scalarField = ['value']

function MetricOutput({ name, table, evidence }: { name: string; table: Fields; evidence: EvidenceIndex }) {
  const { rows, pending, failed, retry } = usePage(table, scalarField, 0, 1, evidence)
  return <span className="block">{name} = {rows[0]?.value || (pending ? 'Loading…' : 'Result unavailable')}
    {failed && retry && <button type="button" onClick={retry}> Retry</button>}
  </span>
}

export function NativeVqlRow({
  toolName,
  metadata,
  details,
  timelineActive,
  isActive,
  activityTitle,
  leadingVisual,
  liveEvidence,
}: {
  toolName: string
  metadata: Fields
  details: ToolActivityDetails | null
  timelineActive?: boolean
  isActive?: boolean
  activityTitle?: string
  leadingVisual?: ReactNode
  liveEvidence?: MaterializedToolEvidence[]
}) {
  const output = record(details?.output ?? metadata.output)
  const args = record(details?.arguments ?? metadata.arguments)
  const selected = useMemo(() => requestedColumns(args), [args.columns])
  const failed = details?.status === 'error'
  const host = useContext(ToolActivityHost)
  const status = (timelineActive ?? host.timelineActive) === false && details?.status === 'inProgress' ? 'unknown' : details?.status
  const running = status === 'inProgress' && (isActive ?? host.foreground ?? true)
  const presentation = nativeVqlPresentation(toolName, args, output, status, details?.outcome ?? metadata.outcome)
  const { items, single, suggestion, emptyInHeader, label: operation } = presentation
  const label = status === 'inProgress' || status === 'success' ? activityTitle ?? operation : operation
  const fields = useMemo(() => matchingFields(single), [single])
  const evidence = useMemo(() => createLiveEvidenceIndex(liveEvidence ?? []), [liveEvidence])
  const { read } = useContext(VqlEvidenceReader)
  const error =
    failed &&
    (text(output.summary) ||
      text(details.summary) ||
      text(record(details.error).message) ||
      text(details.error))
  const metrics = toolName.split('.').pop() === 'vql_query' ? vqlMetricExpressions(args) : []
  const metricNames = new Set(metrics.map(metric => metric.name))
  const requested = record(args.program).outputs
  const order = Array.isArray(requested) ? requested : []
  const scalars = items.filter(([name]) => metricNames.has(name))
    .sort(([a], [b]) => order.indexOf(a) - order.indexOf(b))
  const Icon = metrics.length ? CommentaryTerminalIcon : CommentaryBookIcon
  const icon = leadingVisual ?? <Icon className="vcw-activity-icon" />
  const prepare = failed ? undefined : () => prepareNativeVqlPage(read, presentation, args, liveEvidence)
  const hasResultTable = !failed && !suggestion && items.some(([, value]) => {
    const table = record(value)
    return table.availability !== 'unavailable' && (vqlRowCount(table) ?? 0) > 0
  })
  return (
    <ActivityDisclosure
      className="vestry-type-normal min-w-0"
      detailRail={!metrics.length && !hasResultTable && !suggestion}
      data-vql-activity=""
      label={label}
      prepare={prepare}
      heading={
        <>
          {icon}
          <Shimmer as="span" className="min-w-0 break-words" cadenced active={running}>{label}</Shimmer>
        </>
      }
    >
      {metrics.length > 0 ? (
        <CodexAnalysisShell labels={workStatusLabels().table} prompt="VQL" command={metrics.map(m => `${m.name} = ${m.expression}`).join('\n')}
          status={failed ? 'failed' : status === 'success' ? 'succeeded' : status === 'inProgress' ? 'running' : 'unknown'}
          exitCode={null} validationMessage={failed ? 'Calculation failed' : undefined}
          output={failed ? error || '' : scalars.length ? scalars.map(([name, value]) =>
            <MetricOutput key={name} name={name} table={record(value)} evidence={evidence} />) : ''} />
      ) : failed ? (
        error && <p>{error}</p>
      ) : suggestion && single && !emptyInHeader ? (
        single.availability === 'unavailable' ? (
          <p>Result unavailable</p>
        ) : (
          <BookingSuggestion table={single} fields={fields} evidence={evidence} />
        )
      ) : (
        !emptyInHeader &&
        items.length > 0 &&
        items.map(([name, value]) => (
          <section key={text(record(value).result_id) || name} className="[&+section]:mt-3">
            <ResultTable table={record(value)} evidence={evidence} selected={selected} query={resultQuery(args, name)} />
          </section>
        ))
      )}
    </ActivityDisclosure>
  )
}
