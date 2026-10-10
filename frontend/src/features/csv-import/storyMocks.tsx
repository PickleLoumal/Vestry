/**
 * Shared Storybook harness + fixtures for the two data-driven CSV import
 * surfaces (`CsvImportWorkspace` and `CsvImportReviewWorkspace`).
 *
 * These components fetch rows/sessions through `./api` (which ultimately calls
 * the global `fetch`). Storybook has no backend, so this module installs a
 * deterministic `fetch` interceptor that serves per-story fixtures out of a
 * registry keyed by session id. Each harness owns its session in React state so
 * row decisions and approval flows stay interactive inside the canvas.
 *
 * This is NOT a `*.stories.tsx` file, so Storybook never treats it as a story.
 */
import { useEffect, useRef, useState } from 'react'

import { CsvImportReviewWorkspace } from './CsvImportReviewWorkspace'
import { CsvImportWorkspace } from './CsvImportWorkspace'
import type {
  CsvImportCounts,
  CsvImportRow,
  CsvImportRowsResponse,
  CsvImportSession,
} from './types'

interface RegistryEntry {
  getSession: () => CsvImportSession
  setSession: (session: CsvImportSession) => void
  rows: CsvImportRow[]
}

const registry = new Map<string, RegistryEntry>()

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data ?? null), {
    status,
    headers: { 'content-type': 'application/json' },
  })
}

function confidenceBand(confidence: number): 'high' | 'medium' | 'low' {
  if (confidence >= 0.85) return 'high'
  if (confidence >= 0.65) return 'medium'
  return 'low'
}

function recountSession(session: CsvImportSession, rows: CsvImportRow[]): CsvImportCounts {
  return {
    ...session.counts,
    total: rows.length,
    importable: rows.length,
    included: rows.filter((row) => row.decision === 'include').length,
    excluded: rows.filter((row) => row.decision === 'exclude').length,
    duplicates: rows.filter((row) => row.duplicate_status !== 'none').length,
    exceptions: rows.filter((row) => row.issues.length > 0).length,
  }
}

function paginate(rows: CsvImportRow[], params: URLSearchParams): CsvImportRowsResponse {
  const decision = params.get('decision')
  const confidence = params.get('confidence')
  const page = Math.max(1, Number(params.get('page') ?? '1'))
  const pageSize = Math.max(1, Number(params.get('page_size') ?? '50'))

  let items = rows
  if (decision) items = items.filter((row) => row.decision === decision)
  if (confidence) items = items.filter((row) => confidenceBand(row.confidence) === confidence)

  const total = items.length
  const pages = Math.max(1, Math.ceil(total / pageSize))
  const start = (page - 1) * pageSize
  return {
    items: items.slice(start, start + pageSize),
    page,
    page_size: pageSize,
    total,
    pages,
  }
}

function readBody(init?: RequestInit): Record<string, unknown> {
  if (!init?.body || typeof init.body !== 'string') return {}
  try {
    return JSON.parse(init.body) as Record<string, unknown>
  } catch {
    return {}
  }
}

function resolveUrl(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input
  if (input instanceof URL) return input.toString()
  return input.url
}

// Install the interceptor exactly once for the whole Storybook session.
const globalScope = globalThis as typeof globalThis & { __csvStoryFetchInstalled?: boolean }
if (!globalScope.__csvStoryFetchInstalled) {
  globalScope.__csvStoryFetchInstalled = true
  const originalFetch = globalThis.fetch?.bind(globalThis)

  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const rawUrl = resolveUrl(input)
    const [path, search = ''] = rawUrl.split('?')
    const params = new URLSearchParams(search)
    const method = (init?.method ?? 'GET').toUpperCase()

    const importMatch = path.match(/\/imports\/([^/]+)(\/[a-z/-]+)?$/i)
    if (importMatch) {
      const id = decodeURIComponent(importMatch[1])
      const suffix = importMatch[2] ?? ''
      const entry = registry.get(id)
      if (!entry) return jsonResponse({ detail: 'Unknown import session' }, 404)

      const session = entry.getSession()

      if (suffix === '/rows' && method === 'GET') {
        return jsonResponse(paginate(entry.rows, params))
      }
      if (suffix === '/rows/decisions' && method === 'PATCH') {
        const body = readBody(init)
        const decisions = (body.decisions as { row_id: string; decision: string }[]) ?? []
        for (const decision of decisions) {
          const row = entry.rows.find((candidate) => candidate.id === decision.row_id)
          if (row) row.decision = decision.decision as CsvImportRow['decision']
        }
        const next: CsvImportSession = {
          ...session,
          version: session.version + 1,
          counts: recountSession(session, entry.rows),
        }
        entry.setSession(next)
        return jsonResponse(next)
      }
      if (suffix === '/approve' && method === 'POST') {
        const counts = recountSession(session, entry.rows)
        const next: CsvImportSession = {
          ...session,
          status: 'committed',
          version: session.version + 1,
          counts: { ...counts, committed: counts.included },
        }
        entry.setSession(next)
        return jsonResponse(next)
      }
      if ((suffix === '/reanalyze' || suffix === '/retry') && method === 'POST') {
        const next: CsvImportSession = {
          ...session,
          status: 'ready',
          version: session.version + 1,
          questions: [],
          counts: recountSession(session, entry.rows),
        }
        entry.setSession(next)
        return jsonResponse(next)
      }
      if (suffix === '' && method === 'GET') {
        return jsonResponse(session)
      }
      return jsonResponse(session)
    }

    if (path.includes('/agents/proposal-groups/')) {
      return jsonResponse({ detail: 'Proposal groups are not mocked in Storybook' }, 404)
    }

    if (originalFetch) return originalFetch(input, init)
    return jsonResponse({ detail: 'Not found' }, 404)
  }) as typeof fetch
}

let harnessCounter = 0

function nextHarnessId(): string {
  harnessCounter += 1
  return `csv-story-${harnessCounter}`
}

function useRegisteredSession(initialSession: CsvImportSession, rows: CsvImportRow[]) {
  const [uid] = useState(nextHarnessId)
  const [session, setSession] = useState<CsvImportSession>(() => ({ ...initialSession, id: uid }))
  const sessionRef = useRef(session)
  sessionRef.current = session

  const registered = useRef(false)
  if (!registered.current) {
    registered.current = true
    registry.set(uid, {
      getSession: () => sessionRef.current,
      setSession,
      rows: rows.map((row) => ({ ...row })),
    })
  }

  useEffect(() => () => void registry.delete(uid), [uid])

  return { session, setSession }
}

export interface WorkspaceHarnessProps {
  initialSession: CsvImportSession
  rows: CsvImportRow[]
}

/** Full-page review workspace with an interactive, mocked session. */
export function ReviewWorkspaceHarness({ initialSession, rows }: WorkspaceHarnessProps) {
  const { session, setSession } = useRegisteredSession(initialSession, rows)
  return (
    <div className="flex h-screen min-h-0 w-full flex-col bg-background">
      <CsvImportReviewWorkspace session={session} onSessionChange={setSession} />
    </div>
  )
}

/** Modal workspace with an interactive, mocked session. */
export function ModalWorkspaceHarness({ initialSession, rows }: WorkspaceHarnessProps) {
  const { session, setSession } = useRegisteredSession(initialSession, rows)
  const [open, setOpen] = useState(true)
  return (
    <CsvImportWorkspace
      open={open}
      session={session}
      onOpenChange={setOpen}
      onSessionChange={setSession}
    />
  )
}

// ---------------------------------------------------------------------------
// Fixtures
// ---------------------------------------------------------------------------

export const SAMPLE_ROWS: CsvImportRow[] = [
  {
    id: 'row-1',
    row_number: 1,
    date: '2026-06-02',
    description: 'STARBUCKS COFFEE CENTRAL',
    amount: '-48',
    currency: 'HKD',
    account: { id: 'acct-hsbc', name: 'HSBC One' },
    category: { id: 'cat-dining', name: 'Dining out', path: ['Food', 'Dining out'] },
    transaction_type: 'expense',
    decision: 'include',
    duplicate_status: 'none',
    confidence: 0.58,
    issues: ['Category was inferred from the merchant name.'],
    semantic: {
      layer: 1,
      status: 'needs_review',
      classification: 'card_purchase',
      confidence: 0.58,
      reason: 'Low confidence merchant match.',
      related_row_numbers: [],
    },
    raw: { Date: '02/06/2026', Description: 'STARBUCKS COFFEE CENTRAL', Amount: '-48.00' },
  },
  {
    id: 'row-2',
    row_number: 2,
    date: '2026-06-03',
    description: 'PARKNSHOP SUPERMARKET',
    amount: '-286.5',
    currency: 'HKD',
    account: { id: 'acct-hsbc', name: 'HSBC One' },
    category: { id: 'cat-groceries', name: 'Groceries', path: ['Food', 'Groceries'] },
    transaction_type: 'expense',
    decision: 'include',
    duplicate_status: 'none',
    confidence: 0.93,
    issues: [],
    semantic: null,
    raw: { Date: '03/06/2026', Description: 'PARKNSHOP SUPERMARKET', Amount: '-286.50' },
  },
  {
    id: 'row-3',
    row_number: 3,
    date: '2026-06-05',
    description: 'NETFLIX.COM',
    amount: '-78',
    currency: 'HKD',
    account: { id: 'acct-hsbc', name: 'HSBC One' },
    category: { id: 'cat-subs', name: 'Subscriptions', path: ['Lifestyle', 'Subscriptions'] },
    transaction_type: 'expense',
    decision: 'include',
    duplicate_status: 'none',
    confidence: 0.88,
    issues: [],
    semantic: null,
    raw: { Date: '05/06/2026', Description: 'NETFLIX.COM', Amount: '-78.00' },
  },
  {
    id: 'row-4',
    row_number: 4,
    date: '2026-06-05',
    description: 'NETFLIX.COM',
    amount: '-78',
    currency: 'HKD',
    account: { id: 'acct-hsbc', name: 'HSBC One' },
    category: { id: 'cat-subs', name: 'Subscriptions', path: ['Lifestyle', 'Subscriptions'] },
    transaction_type: 'expense',
    decision: 'exclude',
    duplicate_status: 'exact',
    confidence: 0.88,
    issues: ['This row matches an existing transaction.'],
    semantic: null,
    raw: { Date: '05/06/2026', Description: 'NETFLIX.COM', Amount: '-78.00' },
  },
  {
    id: 'row-5',
    row_number: 5,
    date: '2026-06-10',
    description: 'Transfer to Mox Savings',
    amount: '-5000',
    currency: 'HKD',
    settled_amount: '5000',
    settled_currency: 'HKD',
    account: { id: 'acct-hsbc', name: 'HSBC One' },
    counter_account: { id: 'acct-mox', name: 'Mox Savings' },
    category: null,
    transaction_type: 'transfer',
    decision: 'include',
    duplicate_status: 'none',
    confidence: 0.96,
    issues: [],
    semantic: {
      layer: 2,
      status: 'auto_resolved',
      classification: 'internal_transfer',
      confidence: 0.96,
      reason: 'Matched to the incoming row on Mox Savings.',
      related_row_numbers: [6],
    },
    raw: { Date: '10/06/2026', Description: 'Transfer to Mox Savings', Amount: '-5000.00' },
  },
  {
    id: 'row-6',
    row_number: 6,
    date: '2026-06-25',
    description: 'ACME CORP PAYROLL',
    amount: '42000',
    currency: 'HKD',
    account: { id: 'acct-hsbc', name: 'HSBC One' },
    category: { id: 'cat-salary', name: 'Salary', path: ['Income', 'Salary'] },
    transaction_type: 'income',
    decision: 'include',
    duplicate_status: 'none',
    confidence: 0.71,
    issues: [],
    semantic: {
      layer: 1,
      status: 'needs_review',
      classification: 'inbound_transfer',
      confidence: 0.71,
      reason: 'Confirm this is recurring salary income.',
      related_row_numbers: [],
    },
    raw: { Date: '25/06/2026', Description: 'ACME CORP PAYROLL', Amount: '42000.00' },
  },
]

const SAMPLE_MAPPING: CsvImportSession['mapping'] = {
  fields: [
    {
      canonical_field: 'date',
      source_columns: ['Date'],
      transformation: 'date_parse',
      confidence: 0.99,
    },
    {
      canonical_field: 'description',
      source_columns: ['Description'],
      transformation: 'identity',
      confidence: 0.98,
    },
    {
      canonical_field: 'amount',
      source_columns: ['Amount'],
      transformation: 'signed',
      confidence: 0.95,
    },
  ],
  date_format: 'DD/MM/YYYY',
  decimal_separator: '.',
  amount_direction: 'signed',
  default_currency: 'HKD',
  answers: {},
}

const SAMPLE_MATCHES = {
  account_matches: [
    {
      source_value: 'HSBC One',
      entity_id: 'acct-hsbc',
      entity_name: 'HSBC One',
      resolution: 'reuse' as const,
      confidence: 0.99,
    },
    {
      source_value: 'Mox Savings',
      entity_id: 'acct-mox',
      entity_name: 'Mox Savings',
      resolution: 'reuse' as const,
      confidence: 0.94,
    },
  ],
  category_matches: [
    {
      source_value: 'Dining out',
      entity_id: 'cat-dining',
      entity_name: 'Dining out',
      path: ['Food', 'Dining out'],
      resolution: 'reuse' as const,
      confidence: 0.9,
    },
    {
      source_value: 'Groceries',
      entity_id: 'cat-groceries',
      entity_name: 'Groceries',
      path: ['Food', 'Groceries'],
      resolution: 'create' as const,
      confidence: 0.72,
    },
  ],
}

export function makeSession(overrides: Partial<CsvImportSession> = {}): CsvImportSession {
  return {
    id: 'csv-story',
    status: 'ready',
    version: 3,
    ai_enabled: true,
    ai_used: true,
    filename: 'hsbc-statement-june.csv',
    file_size: 48213,
    row_count: SAMPLE_ROWS.length,
    date_range: { start: '2026-06-01', end: '2026-06-30' },
    currencies: ['HKD'],
    counts: {
      total: 6,
      importable: 6,
      included: 3,
      excluded: 1,
      duplicates: 1,
      exceptions: 2,
    },
    mapping: SAMPLE_MAPPING,
    ...SAMPLE_MATCHES,
    entity_setup: {
      accounts_confirmed_at: '2026-07-17T01:02:00Z',
      categories_confirmed_at: '2026-07-17T01:03:00Z',
      category_source: 'csv',
      strategy_id: null,
    },
    questions: [],
    proposal_groups: [],
    proposal_warnings: [],
    allowed_actions: ['view', 'edit_mapping', 'edit_decisions', 'approve'],
    created_at: '2026-07-17T01:00:00Z',
    updated_at: '2026-07-17T01:05:00Z',
    ...overrides,
  }
}
