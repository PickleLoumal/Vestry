/**
 * Row readiness rendering helpers.
 *
 * The backend (`vestry/imports/row_readiness.py`) is the single authority: it
 * computes `row.readiness` (`complete` / `blockers` / `checklist`) on every
 * row response, and issue reconciliation keeps its inputs fresh after each
 * edit. This module only reads that structure — no judgment logic, no message
 * regexes, nothing to keep in sync.
 */
import type { CsvImportRow, CsvImportRowReadiness, CsvImportRowReadinessItem } from './types'

export type RowReadinessItem = CsvImportRowReadinessItem

const EMPTY_READINESS: CsvImportRowReadiness = {
  complete: false,
  blockers: [],
  checklist: [],
}

export function rowReadiness(row: CsvImportRow): CsvImportRowReadiness {
  return row.readiness ?? EMPTY_READINESS
}

/** Hard gates that block Include, as human-readable labels. */
export function includeBlockers(row: CsvImportRow): string[] {
  return rowReadiness(row).blockers.map((blocker) => blocker.label)
}

export function rowReadinessSummary(row: CsvImportRow): {
  items: RowReadinessItem[]
  done: number
  total: number
  complete: boolean
} {
  const { checklist, complete } = rowReadiness(row)
  const done = checklist.filter((item) => item.done).length
  return { items: checklist, done, total: checklist.length, complete }
}

/** Checklist-backed resolution state for a checklist item id. */
export function checklistItemDone(row: CsvImportRow, id: string): boolean {
  return rowReadiness(row).checklist.some((item) => item.id === id && item.done)
}
