type Operation = 'catalog' | 'query' | 'write'
type QueryDescription = {
  subject: string
  periods: string[]
  qualifiers: string[]
  selection: string
  comparison: boolean
}
export type VqlActivity = {
  operation: Operation
  target: string
  running: string
  completed: string
  queries: QueryDescription[]
}

const record = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown> : {}
const list = (value: unknown): unknown[] => Array.isArray(value) ? value : []
const domains: Record<string, string> = {
  transaction: 'Transactions', account: 'Accounts', category: 'Categories',
  subscription: 'Subscriptions', installment: 'Installments', budget: 'Budgets',
  goal: 'Goals', payment: 'Payments', financial: 'Financial data', ledger: 'Ledger',
}
const targetName = (target: string): string => {
  const [domain, ...parts] = target.split('.')
  const view = parts.join(' ').replaceAll('_', ' ')
  if (!view || view === 'default') return domains[domain] ?? domain
  return `${domain === 'financial' ? '' : `${domains[domain] ?? domain} `}${view}`
    .replace(/^./, char => char.toUpperCase())
}

const month = new Intl.DateTimeFormat('en', { month: 'long', year: 'numeric', timeZone: 'UTC' })
const subjects: Record<string, string> = {
  'financial.expenses': 'expenses', 'financial.income': 'income',
  'financial.expense_categories': 'expenses by category',
  'financial.expense_trend': 'expense trend',
}
const periodName = (parameters: Record<string, unknown>): string => {
  const start = typeof parameters.start_date === 'string' ? parameters.start_date : ''
  const end = typeof parameters.end_date === 'string' ? parameters.end_date : ''
  if (start && end) {
    if (start === end) return start
    const date = new Date(`${start}T00:00:00Z`)
    if (Number.isFinite(date.getTime()) && start.endsWith('-01') &&
      new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 0)).toISOString().slice(0, 10) === end)
      return month.format(date)
    return `${start}–${end}`
  }
  if (start) return `since ${start}`
  if (end) return `through ${end}`
  return typeof parameters.period === 'string' && parameters.period !== 'custom'
    ? parameters.period.replaceAll('_', ' ') : ''
}
// Titles carry the selection's human names, not a dump of API flags, IDs or predicates.
const filterNames = (parameters: Record<string, unknown>): string[] => [...new Set(
  ['category', 'category_name', 'account', 'account_name', 'merchant', 'search', 'query', 'currency']
    .flatMap(key => typeof parameters[key] === 'string' && parameters[key]
      ? [String(parameters[key])] : [])
)]
const selectionKey = (parameters: Record<string, unknown>): string => JSON.stringify(
  Object.entries(parameters).filter(([key, value]) => value != null &&
    !['period', 'start_date', 'end_date', 'limit', 'offset', 'page', 'page_size', 'order_by', 'sort_by'].includes(key)
  ).sort(([a], [b]) => a.localeCompare(b))
)
const joinNames = (names: string[], separator: string): string => {
  // Factor a shared year out of month labels, without changing arbitrary date ranges.
  const year = names[0]?.match(/ (\d{4})$/)?.[1]
  return year && names.every(name => name.endsWith(` ${year}`))
    ? `${names.map(name => name.slice(0, -5)).join(separator)} ${year}` : names.join(separator)
}

function summarizeQueries(descriptions: QueryDescription[]): string {
  const unique = [...new Map(descriptions.map(item => [JSON.stringify(item), item])).values()]
  const remaining = unique.filter(item => item.comparison || !unique.some(other =>
    other.comparison && other.subject === item.subject && other.selection === item.selection &&
    item.periods.length > 0 && item.periods.every(period => other.periods.includes(period))))
  const groups = new Map<string, QueryDescription>()
  for (const item of remaining) {
    const key = JSON.stringify([item.subject, item.selection, item.comparison, item.periods.length > 0])
    const previous = groups.get(key)
    // Separate comparisons retain their own pairings.
    if (previous && !item.comparison)
      previous.periods = [...new Set([...previous.periods, ...item.periods])]
    else groups.set(item.comparison ? `${key}:${item.periods.join('|')}` : key,
      { ...item, periods: [...item.periods] })
  }
  const labels = [...groups.values()].map(item => {
    const period = joinNames(item.periods, item.comparison ? ' vs ' : ' and ')
    return `${period ? `${period} ` : ''}${item.subject}${item.qualifiers.length ? ` (${item.qualifiers.join(', ')})` : ''}`
  })
  return [...new Set(labels)].join('; ')
}

export function vqlGroupTarget(activities: VqlActivity[]): string {
  const queries = activities.flatMap(activity => activity.queries)
  return queries.length ? summarizeQueries(queries)
    : [...new Set(activities.map(activity => activity.target))].join('; ')
}

/** A comparison is named only when the executed plan actually joins the periods. */
function queryNames(operation: Record<string, unknown>): QueryDescription[] {
  const queries = list(operation.queries).map(record).filter(query =>
    typeof query.domain === 'string' && (query.view === undefined || typeof query.view === 'string'))
  const views = list(operation.views).map(record)
  const describe = (query: Record<string, unknown>) => {
    const parameters = record(query.parameters)
    const relation = [query.domain, query.view].filter(Boolean).join('.')
    const subject = query.domain === 'transaction' && ['expense', 'income'].includes(String(parameters.transaction_type))
      ? parameters.transaction_type === 'expense' ? 'expenses' : 'income'
      : subjects[relation] ?? targetName(relation)
    const period = periodName(parameters)
    return { subject, periods: period ? [period] : [], qualifiers: filterNames(parameters),
      selection: selectionKey(parameters), comparison: false }
  }
  const resolve = (name: unknown, seen = new Set<unknown>()): Record<string, unknown> | undefined => {
    if (seen.has(name)) return undefined
    seen.add(name)
    const query = queries.find(query => query.name === name)
    if (query) return query
    const view = views.find(view => view.name === name)
    // Filtering a join side changes its meaning; do not label it as the unfiltered period.
    return view && !list(view.where).length ? resolve(view.source, seen) : undefined
  }
  const consumed = new Set<unknown>()
  const labels: QueryDescription[] = []
  for (const join of list(operation.joins).map(record)) {
    if (join.how === 'semi' || join.how === 'anti') continue
    const left = resolve(join.left), right = resolve(join.right)
    if (!left || !right || left.domain !== right.domain || left.view !== right.view) continue
    const a = describe(left), b = describe(right)
    if (!a.periods.length || !b.periods.length || a.periods[0] === b.periods[0] || a.selection !== b.selection) continue
    const periods = [left, right].sort((a, b) => String(record(a.parameters).start_date ?? '').localeCompare(String(record(b.parameters).start_date ?? ''))).flatMap(query => describe(query).periods)
    labels.push({ ...a, periods, comparison: true })
    consumed.add(left.name)
    consumed.add(right.name)
  }
  for (const query of queries) {
    if (consumed.has(query.name)) continue
    const filtered = views.filter(view => view.source === query.name && list(view.where).length)
    if (!filtered.length || list(operation.outputs).includes(query.name)) labels.push(describe(query))
    for (const view of filtered) {
      const parameters = { ...record(query.parameters) }
      const apply = (value: unknown) => {
        const predicate = record(value)
        if (predicate.negate) return
        if (predicate.op === 'and') { list(predicate.predicates).forEach(apply); return }
        if (typeof predicate.value !== 'string') return
        const op = predicate.op ?? 'eq'
        if (predicate.field === 'transaction_date') {
          // Completed activity stores the authored predicate, including older transcripts.
          if (op === 'gte' || op === 'ge' || op === 'eq') parameters.start_date =
            typeof parameters.start_date === 'string' && parameters.start_date > predicate.value
              ? parameters.start_date : predicate.value
          if (op === 'lte' || op === 'le' || op === 'eq') parameters.end_date =
            typeof parameters.end_date === 'string' && parameters.end_date < predicate.value
              ? parameters.end_date : predicate.value
        } else if (op === 'eq' && ['transaction_type', 'category', 'category_name', 'account_name', 'merchant', 'currency'].includes(String(predicate.field))) {
          parameters[String(predicate.field)] = predicate.value
        }
      }
      list(view.where).forEach(apply)
      const description = describe({ ...query, parameters })
      // Unshown predicates still distinguish selections for comparison/deduplication.
      labels.push({ ...description, selection: JSON.stringify([description.selection, view.where]) })
    }
  }
  return labels
}

function vqlReceipts(output: Record<string, unknown>) {
  const results = output.protocol === 'vql/1' ? [output] : Array.isArray(output.results) ? output.results
    : list(output.ledger_results).map(receipt => record(receipt).result)
  return results.map(record).filter(result => result.protocol === 'vql/1')
}

export function committedVqlReceipts(value: unknown, callId: string): string[] {
  return vqlReceipts(record(value)).filter(result => result.committed === true).map(result => {
    const ids = Object.values(record(result.items)).map(item => record(item).result_id).filter(Boolean).sort()
    return ids.length ? JSON.stringify(ids) : callId
  })
}

export function nativeVqlActivity(name: string | null | undefined, args: unknown): VqlActivity | null {
  const tool = name?.split('.').pop()
  const input = record(args)
  if (tool === 'vql_query') {
    const plan = input.program ?? {
      queries: [{ ...input, name: 'source' }], views: [{ source: 'source', where: input.where }],
    }
    return summarizeOperations([{ ...record(plan), operation: 'query' }])
  }
  if (tool !== 'vql_write' && tool !== 'vql_describe') return null
  const selectors = Array.isArray(input.commands) ? input.commands.map(record) : [input]
  const targets = selectors.map(s => [s.domain, s.view ?? s.action].filter(Boolean).join('.')).filter(Boolean)
  if (input.program === true) targets.push('program')
  return summarizeOperations([{ operation: tool === 'vql_write' ? 'write' : 'catalog', targets }])
}

function receiptOperations(output: Record<string, unknown>) {
  return vqlReceipts(output).map(result => {
    const queries = Object.values(record(result.items)).map(record).flatMap(item => {
      const relation = record(item.relation)
      if (typeof relation.domain !== 'string' ||
          (relation.view != null && typeof relation.view !== 'string')) return []
      const scope = record(item.scope)
      return [{ name: item.result_id, domain: relation.domain, view: relation.view,
        parameters: {
          ...record(scope.parameters),
          ...(typeof scope.start_date === 'string' && { start_date: scope.start_date }),
          ...(typeof scope.end_date === 'string' && { end_date: scope.end_date }),
        },
      }]
    })
    return { operation: result.committed === true ? 'write' : 'query', queries,
      targets: queries.map(query => [query.domain, query.view].filter(Boolean).join('.')) }
  })
}

/** Labels come from native operations; older transcripts may retain only receipts. */
export function vqlActivity(value: unknown, confirmedOnly = false): VqlActivity | null {
  const output = record(value)
  const operations = list(output.vql_activity).map(record).filter(item => {
    if (!['catalog', 'query', 'write'].includes(String(item.operation))) return false
    if (item.completed != null) return item.completed === true
    return !confirmedOnly || (item.operation === 'query' && list(item.queries).length > 0)
  })
  if (!operations.length) operations.push(...receiptOperations(output))
  else if (operations.some(item => item.completed == null &&
    item.operation === 'query' && !list(item.queries).length)) {
    operations.push(...receiptOperations(output).filter(item => item.operation === 'query'))
  }
  return operations.length ? summarizeOperations(operations) : null
}

function summarizeOperations(operations: Record<string, unknown>[]): VqlActivity {
  const operation: Operation = operations.some(item => item.operation === 'write') ? 'write'
    : operations.some(item => item.operation === 'query') ? 'query' : 'catalog'
  const selected = operations.filter(item => item.operation === operation)
  const targets = [...new Set(selected.flatMap(item => list(item.targets).filter((target): target is string => typeof target === 'string')))]
  const descriptions = operation === 'query' ? selected.flatMap(queryNames) : []
  const names = [...new Set(targets.map(targetName))].join(', ')
  const target = descriptions.length ? summarizeQueries(descriptions)
    : `VQL${operation === 'catalog' ? names ? ' schema' : ' catalog' : ''}${names ? ` ${names}` : ''}`
  return {
    operation, target, queries: descriptions,
    running: operation === 'catalog' ? 'Reading' : operation === 'query' ? 'Querying' : 'Executing',
    completed: operation === 'catalog' ? 'Read' : operation === 'query' ? 'Queried' : 'Executed',
  }
}
