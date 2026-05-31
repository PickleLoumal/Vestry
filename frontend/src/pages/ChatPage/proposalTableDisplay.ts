import type { ProposalItemView } from './proposals/types'

function formatTypeFromPayload(t: unknown): string {
  if (typeof t !== 'string' || !t.trim()) return '—'
  const s = t.trim().toLowerCase()
  if (s === 'expense') return 'Expense'
  if (s === 'income') return 'Income'
  if (s === 'transfer') return 'Transfer'
  return t.trim()
}

function fallbackAccountsLine(p: Record<string, unknown>): string {
  const src = p.source_account_id
  const dst = p.destination_account_id
  const st = typeof p.type === 'string' ? p.type.toLowerCase() : ''
  const s = typeof src === 'string' && src ? src : ''
  const d = typeof dst === 'string' && dst ? dst : ''
  if (st === 'transfer' && s && d) return `${s} → ${d}`
  if (s && d) return `From: ${s} · To: ${d}`
  if (s) return `From: ${s}`
  if (d) return `To: ${d}`
  return '—'
}

/** Read server-enriched `details` with payload fallbacks for older proposals. */
export function proposalRowDisplayMeta(it: ProposalItemView): {
  typeDisplay: string
  categoryDisplay: string
  accountsDisplay: string
  tagsDisplay: string
  dateDisplay: string
} {
  const p = it.current_revision.payload
  const d = it.current_revision.details

  const typeDisplay =
    typeof d.type_display === 'string' && d.type_display.trim()
      ? d.type_display
      : formatTypeFromPayload(p.type)

  const categoryDisplay =
    typeof d.category_display === 'string' && d.category_display.trim()
      ? d.category_display
      : typeof p.category_id === 'string' && p.category_id
        ? p.category_id
        : '—'

  const accountsDisplay =
    typeof d.accounts_display === 'string' && d.accounts_display.trim()
      ? d.accounts_display
      : fallbackAccountsLine(p)

  let tagsDisplay = typeof d.tags_display === 'string' ? d.tags_display.trim() : ''
  if (!tagsDisplay && Array.isArray(p.tags)) {
    tagsDisplay = p.tags
      .map((x) => String(x))
      .filter(Boolean)
      .join(', ')
  }

  const dateRaw = d.posting_date_display ?? p.date ?? p.transaction_date
  const dateDisplay = typeof dateRaw === 'string' && dateRaw.trim() ? dateRaw.trim() : '—'

  return {
    typeDisplay,
    categoryDisplay,
    accountsDisplay,
    tagsDisplay: tagsDisplay || '—',
    dateDisplay,
  }
}
