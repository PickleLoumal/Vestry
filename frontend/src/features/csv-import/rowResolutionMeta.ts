import type {
  CsvImportRow,
  CsvImportRowTransactionType,
  CsvReviewAccountRef,
  CsvReviewCategoryRef,
  CsvReviewResolutionAction,
  CsvReviewResolutionItem,
} from './types'

export type CsvReviewSuggestionTarget =
  | 'transaction_type'
  | 'source_account'
  | 'destination_account'
  | 'category'
  | 'currency'
  | 'settlement'
  | 'disposition'

function suggestionTargets(item: CsvReviewResolutionItem): CsvReviewSuggestionTarget[] {
  if (item.status !== 'resolved' || !item.action) return []
  const action = item.action
  switch (action.kind) {
    case 'classify_row':
      return [
        'transaction_type',
        ...(action.source_account ? (['source_account'] as const) : []),
        ...(action.destination_account ? (['destination_account'] as const) : []),
        ...(action.category ? (['category'] as const) : []),
      ]
    case 'set_currency':
      return ['currency']
    case 'set_settlement':
      return ['settlement']
    case 'set_disposition':
      return ['disposition']
    case 'confirm_entities':
      return action.assignments.map((assignment) =>
        assignment.field === 'account'
          ? 'source_account'
          : assignment.field === 'counter_account'
            ? 'destination_account'
            : 'category'
      )
    default:
      return []
  }
}

function targetsRowField(
  row: CsvImportRow,
  item: CsvReviewResolutionItem,
  target: CsvReviewSuggestionTarget
): boolean {
  if (!suggestionTargets(item).includes(target)) return false
  if (item.action?.kind === 'confirm_entities') {
    const field =
      target === 'source_account'
        ? 'account'
        : target === 'destination_account'
          ? 'counter_account'
          : target
    return item.action.assignments.some(
      (assignment) => assignment.row_id === row.id && assignment.field === field
    )
  }
  if (target !== 'transaction_type' || item.action?.kind !== 'classify_row') return true
  return (
    item.capability_id === 'type_semantic' || item.action.transaction_type !== row.transaction_type
  )
}

/** Active proposal containing the requested typed action for the row-detail meta sidebar. */
export function resolvedRowSuggestion(
  row: CsvImportRow,
  target: CsvReviewSuggestionTarget
): CsvReviewResolutionItem | undefined {
  return row.suggestions?.find((item) => targetsRowField(row, item, target))
}

export function suggestedTransactionType(
  suggestion: CsvReviewResolutionItem | undefined
): CsvImportRowTransactionType | null {
  return suggestion?.action?.kind === 'classify_row' ? suggestion.action.transaction_type : null
}

export function suggestedAccount(
  suggestion: CsvReviewResolutionItem | undefined,
  target: 'source' | 'destination',
  rowId: string
): CsvReviewAccountRef | null {
  if (suggestion?.action?.kind === 'classify_row') {
    return target === 'source'
      ? (suggestion.action.source_account ?? null)
      : (suggestion.action.destination_account ?? null)
  }
  if (suggestion?.action?.kind !== 'confirm_entities') return null
  const field = target === 'source' ? 'account' : 'counter_account'
  const entity = suggestion.action.assignments.find(
    (assignment) => assignment.row_id === rowId && assignment.field === field
  )?.entity
  return entity && 'currency' in entity ? entity : null
}

export function suggestedCategory(
  suggestion: CsvReviewResolutionItem | undefined,
  rowId: string
): CsvReviewCategoryRef | null {
  if (suggestion?.action?.kind === 'classify_row') return suggestion.action.category ?? null
  if (suggestion?.action?.kind !== 'confirm_entities') return null
  const entity = suggestion.action.assignments.find(
    (assignment) => assignment.row_id === rowId && assignment.field === 'category'
  )?.entity
  return entity && 'path' in entity ? entity : null
}

export function suggestedCurrency(suggestion: CsvReviewResolutionItem | undefined): string | null {
  return suggestion?.action?.kind === 'set_currency' ? suggestion.action.currency : null
}

export type CsvReviewActionSuggestion<Kind extends CsvReviewResolutionAction['kind']> =
  CsvReviewResolutionItem & {
    action: Extract<CsvReviewResolutionAction, { kind: Kind }>
  }

export function resolvedActionSuggestion<Kind extends CsvReviewResolutionAction['kind']>(
  row: CsvImportRow,
  kind: Kind
): CsvReviewActionSuggestion<Kind> | undefined {
  return resolvedActionSuggestions(row, kind)[0]
}

export function resolvedActionSuggestions<Kind extends CsvReviewResolutionAction['kind']>(
  row: CsvImportRow,
  kind: Kind
): CsvReviewActionSuggestion<Kind>[] {
  return (row.suggestions ?? []).filter(
    (item) => item.status === 'resolved' && item.action?.kind === kind
  ) as CsvReviewActionSuggestion<Kind>[]
}

export function needsUserSuggestions(row: CsvImportRow): CsvReviewResolutionItem[] {
  return (row.suggestions ?? []).filter(
    (item) => item.status === 'needs_user' && item.required_input !== null
  )
}
