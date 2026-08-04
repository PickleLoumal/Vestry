import type { CsvImportRow, CsvReviewResolutionField, CsvReviewResolutionItem } from './types'

/** The active unapplied proposal for one row field, shared by queue and detail. */
export function resolvedRowSuggestion(
  row: CsvImportRow,
  field: CsvReviewResolutionField
): CsvReviewResolutionItem | undefined {
  return row.suggestions?.find(
    (suggestion) => suggestion.field === field && suggestion.status === 'resolved'
  )
}

export function suggestedString(
  suggestion: CsvReviewResolutionItem | undefined,
  key: string
): string | null {
  const value = suggestion?.proposed_value[key]
  return typeof value === 'string' && value.trim() ? value : null
}
