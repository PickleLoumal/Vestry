import type { CsvImportEntityMatch, CsvImportRow } from './types'

export interface RowReadinessItem {
  id: string
  label: string
  done: boolean
}

export function entityIdentity(entity: CsvImportRow['account']): string | null {
  if (!entity) return null
  if (entity.id) return `id:${entity.id}`
  return `name:${entity.path?.join('/') || entity.name}`.toLocaleLowerCase()
}

export function entityCanCommit(
  entity: CsvImportRow['account'],
  matches: CsvImportEntityMatch[]
): boolean {
  if (!entity) return false
  if (entity.id) return true
  const entityLabel = entity.path?.at(-1) || entity.name
  return matches.some((match) => {
    if (match.resolution !== 'create') return false
    const matchLabel = match.path?.at(-1) || match.entity_name || match.source_value
    return matchLabel.toLocaleLowerCase() === entityLabel.toLocaleLowerCase()
  })
}

const FX_ISSUE_RE =
  /Historical FX is unavailable|cross-currency transfer needs|settled amount is invalid|settled currency|executed FX rate/i
const CATEGORY_ISSUE_RE = /categor/i
const LEDGER_REJECTED_RE = /Import failed for this row/i

/** Hard gates that block Include — keep wording stable for review-text heuristics. */
export function includeBlockers(
  row: CsvImportRow,
  accountMatches: CsvImportEntityMatch[]
): string[] {
  const blockers: string[] = []
  if (!row.date) blockers.push('date')
  if (!row.amount) blockers.push('non-zero amount')
  if (!row.currency) blockers.push('currency')
  if (!entityCanCommit(row.account, accountMatches)) blockers.push('resolved account')
  if (!row.transaction_type || !['expense', 'income', 'transfer'].includes(row.transaction_type)) {
    blockers.push('valid transaction type')
  }
  if (row.transaction_type === 'transfer') {
    if (!entityCanCommit(row.counter_account, accountMatches)) {
      blockers.push('resolved destination account')
    } else if (entityIdentity(row.account) === entityIdentity(row.counter_account)) {
      blockers.push('a different destination account')
    }
  }
  if (row.issues.some((issue) => FX_ISSUE_RE.test(issue))) {
    blockers.push('valid FX settlement details')
  }
  if (row.issues.some((issue) => LEDGER_REJECTED_RE.test(issue))) {
    blockers.push('a resolved import error')
  }
  return blockers
}

function categorySatisfied(row: CsvImportRow): boolean {
  if (!row.category) return false
  return !row.issues.some((issue) => /leaf category/i.test(issue))
}

function commitChecklist(
  row: CsvImportRow,
  accountMatches: CsvImportEntityMatch[]
): RowReadinessItem[] {
  const items: RowReadinessItem[] = [
    { id: 'date', label: 'Date', done: Boolean(row.date) },
    {
      id: 'amount',
      label: 'Amount',
      done: row.amount !== null && row.amount !== undefined && row.amount !== 0,
    },
    { id: 'currency', label: 'Currency', done: Boolean(row.currency) },
    {
      id: 'account',
      label: 'Account',
      done: entityCanCommit(row.account, accountMatches),
    },
    {
      id: 'type',
      label: 'Type',
      done: Boolean(
        row.transaction_type && ['expense', 'income', 'transfer'].includes(row.transaction_type)
      ),
    },
  ]

  if (row.transaction_type === 'transfer') {
    const destinationResolved = entityCanCommit(row.counter_account, accountMatches)
    const distinctDestination =
      destinationResolved && entityIdentity(row.account) !== entityIdentity(row.counter_account)
    items.push({
      id: 'destination',
      label: 'Destination',
      done: distinctDestination,
    })
  } else {
    // WeChat / merchant CSVs often have no category column — still required for ledger rows.
    items.push({
      id: 'category',
      label: 'Category',
      done: categorySatisfied(row),
    })
  }

  if (row.issues.some((issue) => FX_ISSUE_RE.test(issue))) {
    items.push({ id: 'fx', label: 'FX settlement', done: false })
  }

  if (row.issues.some((issue) => LEDGER_REJECTED_RE.test(issue))) {
    items.push({ id: 'ledger', label: 'Import error', done: false })
  }

  return items
}

/** Status checklist: commit gates plus remaining review noise. */
export function rowReadinessChecklist(
  row: CsvImportRow,
  accountMatches: CsvImportEntityMatch[]
): RowReadinessItem[] {
  const items = commitChecklist(row, accountMatches)
  const otherIssues = row.issues.filter(
    (issue) =>
      !FX_ISSUE_RE.test(issue) && !CATEGORY_ISSUE_RE.test(issue) && !LEDGER_REJECTED_RE.test(issue)
  )
  const hasDuplicateSignal =
    row.duplicate_status !== 'none' ||
    otherIssues.some((issue) => /match|duplicate/i.test(issue))

  if (otherIssues.length > 0 || hasDuplicateSignal) {
    const onlyDuplicateSignal =
      otherIssues.length === 0 || otherIssues.every((issue) => /match|duplicate/i.test(issue))
    items.push({
      id: 'issues',
      label: onlyDuplicateSignal ? 'Duplicate check' : 'Clear issues',
      done: otherIssues.length === 0 && row.duplicate_status === 'none',
    })
  }

  return items
}

export function rowReadinessSummary(
  row: CsvImportRow,
  accountMatches: CsvImportEntityMatch[]
): { items: RowReadinessItem[]; done: number; total: number; complete: boolean } {
  const items = rowReadinessChecklist(row, accountMatches)
  const done = items.filter((item) => item.done).length
  const total = items.length
  return { items, done, total, complete: total > 0 && done === total }
}
