import type { FactRow } from '@/shared/api/streaming'

/** e.g. Mar 23, 22:34 (24h, no year) */
export function formatFactHoverTime(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) {
    return ''
  }
  const month = d.toLocaleString('en-US', { month: 'short' })
  const day = d.getDate()
  const hh = String(d.getHours()).padStart(2, '0')
  const mm = String(d.getMinutes()).padStart(2, '0')
  return `${month} ${day}, ${hh}:${mm}`
}

export function sourceLabelEn(fact: FactRow): string {
  switch (fact.source) {
    case 'quant':
      return 'Ledger'
    case 'calc':
      return 'Derived'
    case 'scout':
      return 'Web'
    default:
      return 'Data'
  }
}

/** What this measure *means*, not where it came from */
const CONCEPT_BY_EXACT_LABEL: Record<string, string> = {
  'net worth': 'Assets minus liabilities—your economic position at a moment.',
  'total assets': 'Everything you own that has value on the books.',
  'total liabilities': 'Everything you owe to others right now.',
  'liquidity coverage': 'How many months of spending your liquid balances could cover.',
  'debt quality score': 'A single score summarizing how heavy or risky your debt load is.',
  runway: 'How long funds last if spending continues like recent months.',
  'burn rate': 'Typical cash going out per month over the window you chose.',
  'avg monthly income': 'Mean cash in per month across the same months.',
  'avg monthly expense': 'Mean cash out per month across the same months.',
  'avg monthly net flow': 'Income minus expenses per month on average—your surplus or deficit.',
  'savings rate': 'The share of income left after expenses in that period.',
  'liquid assets': 'Cash and holdings you can tap quickly without big haircuts.',
  'opportunity cost': 'The benefit you forgo by using money one way instead of the next best.',
  'concentration ratio': 'How much of a total sits in one bucket—exposure in one place.',
}

function conceptFromLabel(label: string): string | null {
  const key = label.trim().toLowerCase()
  if (CONCEPT_BY_EXACT_LABEL[key]) {
    return CONCEPT_BY_EXACT_LABEL[key]
  }
  if (key.startsWith('expense:')) {
    return 'Spending attributed to this category in the selected window.'
  }
  if (key.startsWith('income:')) {
    return 'Cash credited to this income line in the selected window.'
  }
  const priceMatch = /^(.+)\s+price$/i.exec(label.trim())
  if (priceMatch) {
    return 'Last traded or quoted price for this symbol.'
  }
  return null
}

function conceptFromKind(fact: FactRow): string {
  switch (fact.kind) {
    case 'price':
      return 'Latest market price for the quoted instrument or line item.'
    case 'simulation':
      return 'A modeled outcome from a scenario or stress path—not a single ledger fact.'
    case 'cashflow':
      return 'Money moving in or out over the period you filtered on.'
    case 'ratio':
      return 'One number divided by another to express a relationship or burden.'
    case 'derived':
      return 'A figure built by combining other metrics in a fixed recipe.'
    default:
      return 'One number that summarizes part of your finances for this view.'
  }
}

/** One short English line: what the concept is, not provenance */
export function briefFactNoteEn(fact: FactRow): string {
  return conceptFromLabel(fact.label) ?? conceptFromKind(fact)
}
