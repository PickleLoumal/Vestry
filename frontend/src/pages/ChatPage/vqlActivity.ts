import { workStatusLabels } from './workActivity'

type Operation = 'catalog' | 'query' | 'write'
export type VqlActivity = {
  operation: Operation
  target: string
  running: string
  completed: string
  querySubjects: string[]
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

const subjectList = new Intl.ListFormat('en', { type: 'conjunction' })
const subjects: Record<string, string> = {
  'financial.expenses': 'expenses', 'financial.income': 'income',
  'financial.expense_categories': 'expenses by category',
  'financial.expense_trend': 'expense trend',
}
function transactionTypes(where: unknown): string[] {
  return list(where).map(record).flatMap(predicate => {
    if (predicate.negate) return []
    if (predicate.op === 'and') return transactionTypes(predicate.predicates)
    return predicate.field === 'transaction_type' && (predicate.op ?? 'eq') === 'eq' &&
      typeof predicate.value === 'string' ? [predicate.value] : []
  })
}

function querySubjects(operation: Record<string, unknown>): string[] {
  const views = list(operation.views).map(record)
  return list(operation.queries).map(record).flatMap(query => {
    if (typeof query.domain !== 'string' || (query.view != null && typeof query.view !== 'string')) return []
    const relation = [query.domain, query.view].filter(Boolean).join('.')
    const subject = subjects[relation] ?? targetName(relation)
    if (query.domain !== 'transaction') return [subject]
    const baseType = record(query.parameters).transaction_type
    const derived = views.filter(view => view.source === query.name)
    const types = derived.flatMap(view => {
      const selected = transactionTypes(view.where)
      return selected.length ? selected : [baseType]
    })
    if (!derived.length || list(operation.outputs).includes(query.name)) types.push(baseType)
    return types.map(type => type === 'expense' ? 'expenses' : type === 'income' ? 'income' : subject)
  })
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

export function isNativeVqlTool(name: string | null | undefined) {
  return ['vql_query', 'vql_write'].includes(name?.split('.').pop() ?? '')
}

export function vqlMetricExpressions(args: unknown) {
  return list(record(record(args).program).metrics).flatMap(value => {
    const { name, expression } = record(value)
    return typeof name === 'string' && typeof expression === 'string' ? [{ name, expression }] : []
  })
}

export function nativeVqlActivity(name: string, args: unknown, output: unknown): VqlActivity {
  const tool = name.split('.').pop()
  const input = record(args)
  if (tool === 'vql_query') {
    const plan = input.program ?? { queries: [{ ...input, name: 'source' }], views: [{ ...input, source: 'source' }] }
    const activity = summarizeOperations([{ ...record(plan), operation: 'query' }])
    if (!activity.querySubjects.length) {
      const fromResult = vqlActivity(output)
      if (fromResult?.querySubjects.length) return fromResult
      return { ...activity, target: 'ledger data' }
    }
    return activity
  }
  const selectors = Array.isArray(input.commands) ? input.commands.map(record) : [input]
  const targets = selectors.map(s => [s.domain, s.view ?? s.action].filter(Boolean).join('.')).filter(Boolean)
  const counts = new Map<string, number>()
  for (const target of targets) counts.set(target, (counts.get(target) ?? 0) + 1)
  const labels = Array.from(counts, ([target, count]) =>
    count === 1 ? targetName(target) : `${targetName(target)} × ${count}`)
  return { operation: 'write', target: labels.join(', ') || 'ledger changes',
    running: 'Writing', completed: 'Wrote', querySubjects: [] }
}

export function vqlRowCount(table: Record<string, unknown>) {
  const count = record(table.row_count).value ?? table.row_count
  return count == null ? (Array.isArray(table.rows) ? table.rows.length : null) : Number(count)
}

export function nativeVqlPresentation(
  name: string, args: unknown, output: unknown, status?: 'inProgress' | 'success' | 'error' | 'unknown',
  outcome?: unknown, actionTitle?: string,
) {
  const input = record(args)
  const activity = nativeVqlActivity(name, input, output)
  const items = Object.entries(record(record(output).items))
  const single = items.length === 1 ? record(items[0][1]) : null
  const sources = list(record(input.program).queries).map(record)
  const source = sources.length === 1 ? sources[0] : input
  const suggestion = activity.operation === 'query' && (
    (source.domain === 'transaction' && source.view === 'defaults') ||
    Object.hasOwn(record(single?.columns), 'top_category_confidence')
  )
  const emptyInHeader = (suggestion || activity.operation !== 'query') && single !== null &&
    vqlRowCount(single) === 0 && single.availability !== 'unavailable'
  const query = record(source.parameters).query
  const match = typeof query === 'string' ? query.trim() : ''
  const subject = suggestion ? (match ? `“${match}”` : 'Booking suggestions')
    : activity.target.replace(/^./, (char) => char.toUpperCase())
  let label: string
  const metrics = !activity.querySubjects.length ? vqlMetricExpressions(input) : []
  if (actionTitle) {
    if (status === 'error' && activity.operation === 'write' && record(outcome).execution_state === 'not_started') label = `${actionTitle} · not started`
    else label = status === 'error' ? `${actionTitle} · ${workStatusLabels().market.error}` : actionTitle
  } else if (metrics.length) {
    const outputs = list(record(input.program).outputs)
    const selected = metrics.filter(metric => !outputs.length || outputs.includes(metric.name))
    const names = (selected.length ? selected : metrics).map(metric => metric.name.replaceAll('_', ' '))
    const target = subjectList.format(names)
    label = !status || status === 'unknown' ? target : `${workStatusLabels().calculation[status]} ${target}`
  } else if (status == null || status === 'unknown') label = subject
  else if (status === 'error' && activity.operation === 'write' && record(outcome).execution_state === 'not_started') label = `${subject} · not started`
  else if (status === 'error') label = `${subject} · failed`
  else if (emptyInHeader) label = suggestion ? `No match for ${subject}` : `${subject} · no matches`
  else if (suggestion) label = match ? `${status === 'inProgress' ? 'Matching' : 'Matched'} ${subject}` : subject
  else label = `${status === 'inProgress' ? activity.running : activity.completed} ${activity.operation === 'query' ? subject : activity.target}`
  return { items, single, suggestion, emptyInHeader, label }
}

function receiptOperations(output: Record<string, unknown>) {
  return vqlReceipts(output).map(result => {
    const queries = Object.values(record(result.items)).map(record).flatMap(item => {
      const relation = record(item.relation)
      if (typeof relation.domain !== 'string' ||
          (relation.view != null && typeof relation.view !== 'string')) return []
      return [{ domain: relation.domain, view: relation.view, parameters: record(item.scope).parameters }]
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
  const sources = operation === 'query' ? [...new Set(selected.flatMap(querySubjects))] : []
  const names = [...new Set(targets.map(targetName))].join(', ')
  const target = sources.length > 1 ? 'ledger data' : sources[0] ??
    `VQL${operation === 'catalog' ? names ? ' schema' : ' catalog' : ''}${names ? ` ${names}` : ''}`
  return {
    operation, target, querySubjects: sources,
    running: operation === 'catalog' ? 'Reading' : operation === 'query' ? 'Querying' : 'Executing',
    completed: operation === 'catalog' ? 'Read' : operation === 'query' ? 'Queried' : 'Executed',
  }
}
