import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { customFetch } from '@/shared/api/fetcher'
import type {
  CsvImportAccountsConfirmRequest,
  CsvImportApproveRequest,
  CsvImportAssignmentOption,
  CsvImportCategoriesConfirmRequest,
  CsvImportCategoryStrategy,
  CsvImportLedgerAccount,
  CsvImportMappingUpdate,
  CsvImportRecurringReviewRequest,
  CsvImportRow,
  CsvImportRowCurrencyUpdate,
  CsvImportRowDecisionsUpdate,
  CsvImportRowDuplicateDecisionUpdate,
  CsvImportRowFilters,
  CsvImportRowSettlementUpdate,
  CsvImportRowUpdate,
  CsvImportRowsAssignmentUpdate,
  CsvImportRowsResponse,
  CsvImportSession,
  CsvReviewResolutionAcceptResponse,
  CsvReviewResolutionItem,
  CsvReviewResolutionRowsAcceptResponse,
  CsvReviewResolutionRun,
} from './types'

export function uploadCsvImport(
  file: File,
  aiEnabled = false,
  signal?: AbortSignal
): Promise<CsvImportSession> {
  const body = new FormData()
  body.append('file', file)
  body.append('ai_enabled', String(aiEnabled))

  return customFetch<CsvImportSession>('/imports/csv', { method: 'POST', body }, signal)
}

export function getCsvImport(id: string, signal?: AbortSignal): Promise<CsvImportSession> {
  return customFetch<CsvImportSession>(
    `/imports/${encodeURIComponent(id)}`,
    { method: 'GET' },
    signal
  )
}

export function listCsvImports(signal?: AbortSignal): Promise<CsvImportSession[]> {
  return customFetch<CsvImportSession[]>('/imports', { method: 'GET' }, signal)
}

export function getCsvImportRows(
  id: string,
  filters: CsvImportRowFilters = {},
  signal?: AbortSignal
): Promise<CsvImportRowsResponse> {
  const query = new URLSearchParams()
  if (filters.page !== undefined) query.set('page', String(filters.page))
  if (filters.page_size !== undefined) query.set('page_size', String(filters.page_size))
  if (filters.attention) {
    query.set('attention', filters.attention)
  } else if (filters.decision && filters.decision !== 'all') {
    query.set('decision', filters.decision)
  }
  if (filters.transaction_type) query.set('transaction_type', filters.transaction_type)
  if (filters.resolution_status) query.set('resolution_status', filters.resolution_status)
  if (filters.pending_only) query.set('pending_only', 'true')
  if (filters.recurring_only) query.set('recurring_only', 'true')
  if (filters.confidence && filters.confidence !== 'all') {
    query.set('confidence', filters.confidence)
  }
  if (filters.account_id) query.set('account_id', filters.account_id)
  if (filters.category_id) query.set('category_id', filters.category_id)

  const suffix = query.size > 0 ? `?${query.toString()}` : ''
  return customFetch<CsvImportRowsResponse>(
    `/imports/${encodeURIComponent(id)}/rows${suffix}`,
    { method: 'GET' },
    signal
  )
}

export function getCsvImportRow(
  id: string,
  rowId: string,
  signal?: AbortSignal
): Promise<CsvImportRow> {
  return customFetch<CsvImportRow>(
    `/imports/${encodeURIComponent(id)}/rows/${encodeURIComponent(rowId)}`,
    { method: 'GET' },
    signal
  )
}

export function getCsvImportRowsBatch(
  id: string,
  rowIds: string[],
  signal?: AbortSignal
): Promise<CsvImportRow[]> {
  return customFetch<CsvImportRow[]>(
    `/imports/${encodeURIComponent(id)}/rows/batch`,
    { method: 'POST', body: { row_ids: rowIds } },
    signal
  )
}

export function startCsvReviewResolution(
  id: string,
  body: { version: number; row_ids: string[] }
): Promise<CsvReviewResolutionRun> {
  return customFetch<CsvReviewResolutionRun>(
    `/imports/${encodeURIComponent(id)}/review-resolution-runs`,
    { method: 'POST', body }
  )
}

export function getCsvReviewResolution(
  id: string,
  runId: string,
  signal?: AbortSignal
): Promise<CsvReviewResolutionRun> {
  return customFetch<CsvReviewResolutionRun>(
    `/imports/${encodeURIComponent(id)}/review-resolution-runs/${encodeURIComponent(runId)}`,
    { method: 'GET' },
    signal
  )
}

export function getLatestActiveCsvReviewResolution(
  id: string,
  signal?: AbortSignal
): Promise<CsvReviewResolutionRun | null> {
  return customFetch<CsvReviewResolutionRun | null>(
    `/imports/${encodeURIComponent(id)}/review-resolution-runs/active`,
    { method: 'GET' },
    signal
  )
}

export function acceptCsvReviewResolution(
  id: string,
  runId: string,
  version: number
): Promise<CsvReviewResolutionAcceptResponse> {
  return customFetch<CsvReviewResolutionAcceptResponse>(
    `/imports/${encodeURIComponent(id)}/review-resolution-runs/${encodeURIComponent(runId)}/accept`,
    { method: 'POST', body: { version } }
  )
}

export function acceptCsvReviewResolutionRows(
  id: string,
  version: number,
  rowIds: string[]
): Promise<CsvReviewResolutionRowsAcceptResponse> {
  return customFetch<CsvReviewResolutionRowsAcceptResponse>(
    `/imports/${encodeURIComponent(id)}/review-resolution-rows/accept`,
    { method: 'POST', body: { version, row_ids: rowIds } }
  )
}

export function rejectCsvReviewResolutionItem(
  id: string,
  itemId: string
): Promise<CsvReviewResolutionItem> {
  return customFetch<CsvReviewResolutionItem>(
    `/imports/${encodeURIComponent(id)}/review-resolution-items/${encodeURIComponent(itemId)}/reject`,
    { method: 'POST' }
  )
}

export function updateCsvImportMapping(
  id: string,
  body: CsvImportMappingUpdate
): Promise<CsvImportSession> {
  return customFetch<CsvImportSession>(`/imports/${encodeURIComponent(id)}/mapping`, {
    method: 'PATCH',
    body,
  })
}

export function reviewCsvImportRecurringCandidate(
  id: string,
  candidateId: string,
  body: CsvImportRecurringReviewRequest
): Promise<CsvImportSession> {
  return customFetch<CsvImportSession>(
    `/imports/${encodeURIComponent(id)}/recurring/${encodeURIComponent(candidateId)}`,
    { method: 'PATCH', body }
  )
}

export function updateCsvImportRowDecisions(
  id: string,
  body: CsvImportRowDecisionsUpdate
): Promise<CsvImportSession> {
  return customFetch<CsvImportSession>(`/imports/${encodeURIComponent(id)}/rows/decisions`, {
    method: 'PATCH',
    body,
  })
}

export function updateCsvImportDuplicateDecisions(
  id: string,
  body: CsvImportRowDuplicateDecisionUpdate
): Promise<CsvImportSession> {
  return customFetch<CsvImportSession>(`/imports/${encodeURIComponent(id)}/rows/duplicates`, {
    method: 'PATCH',
    body,
  })
}

export function updateCsvImportRow(
  id: string,
  rowId: string,
  body: CsvImportRowUpdate
): Promise<CsvImportSession> {
  return customFetch<CsvImportSession>(
    `/imports/${encodeURIComponent(id)}/rows/${encodeURIComponent(rowId)}`,
    {
      method: 'PATCH',
      body,
    }
  )
}

export function updateCsvImportRowCurrency(
  id: string,
  rowId: string,
  body: CsvImportRowCurrencyUpdate
): Promise<CsvImportSession> {
  return customFetch<CsvImportSession>(
    `/imports/${encodeURIComponent(id)}/rows/${encodeURIComponent(rowId)}/currency`,
    {
      method: 'PATCH',
      body,
    }
  )
}

export function updateCsvImportRowSettlement(
  id: string,
  rowId: string,
  body: CsvImportRowSettlementUpdate
): Promise<CsvImportSession> {
  return customFetch<CsvImportSession>(
    `/imports/${encodeURIComponent(id)}/rows/${encodeURIComponent(rowId)}/settlement`,
    {
      method: 'PATCH',
      body,
    }
  )
}

export function assignCsvImportRows(
  id: string,
  body: CsvImportRowsAssignmentUpdate
): Promise<CsvImportSession> {
  return customFetch<CsvImportSession>(`/imports/${encodeURIComponent(id)}/rows/assignments`, {
    method: 'PATCH',
    body,
  })
}

function assignmentOption(raw: unknown): CsvImportAssignmentOption | null {
  if (!raw || typeof raw !== 'object') return null
  const item = raw as Record<string, unknown>
  if (typeof item.id !== 'string' || typeof item.name !== 'string') return null
  return {
    id: item.id,
    name: item.name,
    path: typeof item.full_path === 'string' ? item.full_path : null,
    type: typeof item.type === 'string' ? item.type : null,
  }
}

export async function listCsvImportAccountOptions(): Promise<CsvImportAssignmentOption[]> {
  const payload = await customFetch<unknown>('/accounts/', { method: 'GET' })
  const rows =
    payload && typeof payload === 'object' && Array.isArray((payload as { data?: unknown }).data)
      ? ((payload as { data: unknown[] }).data ?? [])
      : []
  return rows
    .map(assignmentOption)
    .filter((item): item is CsvImportAssignmentOption => item !== null)
}

/** Ledger account identities (card meta + balance) so row pills and pickers
 * render exactly like the system account pill / transaction-add picker. */
export function csvImportLedgerAccountsFromResponse(
  payload: unknown
): CsvImportLedgerAccount[] {
  const rows =
    payload && typeof payload === 'object' && Array.isArray((payload as { data?: unknown }).data)
      ? ((payload as { data: unknown[] }).data ?? [])
      : []
  return rows.flatMap((raw) => {
    if (!raw || typeof raw !== 'object') return []
    const item = raw as Record<string, unknown>
    if (typeof item.id !== 'string' || typeof item.name !== 'string') return []
    return [
      {
        id: item.id,
        name: item.name,
        card_last4: typeof item.card_last4 === 'string' ? item.card_last4 : null,
        card_network: typeof item.card_network === 'string' ? item.card_network : null,
        currency_code: typeof item.currency_code === 'string' ? item.currency_code : null,
        current_balance: typeof item.current_balance === 'number' ? item.current_balance : null,
      },
    ]
  })
}

export async function listCsvImportLedgerAccounts(): Promise<CsvImportLedgerAccount[]> {
  const payload = await customFetch<unknown>('/accounts/', { method: 'GET' })
  return csvImportLedgerAccountsFromResponse(payload)
}

export async function listCsvImportCategoryOptions(): Promise<CsvImportAssignmentOption[]> {
  const payload = await customFetch<unknown>('/categories', { method: 'GET' })
  const rows =
    payload && typeof payload === 'object' && Array.isArray((payload as { items?: unknown }).items)
      ? ((payload as { items: unknown[] }).items ?? [])
      : []
  return rows
    .map(assignmentOption)
    .filter((item): item is CsvImportAssignmentOption => item !== null)
}

export function confirmCsvImportAccounts(
  id: string,
  body: CsvImportAccountsConfirmRequest
): Promise<CsvImportSession> {
  return customFetch<CsvImportSession>(`/imports/${encodeURIComponent(id)}/accounts/confirm`, {
    method: 'POST',
    body,
  })
}

export function confirmCsvImportCategories(
  id: string,
  body: CsvImportCategoriesConfirmRequest
): Promise<CsvImportSession> {
  return customFetch<CsvImportSession>(`/imports/${encodeURIComponent(id)}/categories/confirm`, {
    method: 'POST',
    body,
  })
}

export function listCsvImportCategoryStrategies(
  id: string,
  signal?: AbortSignal
): Promise<CsvImportCategoryStrategy[]> {
  return customFetch<CsvImportCategoryStrategy[]>(
    `/imports/${encodeURIComponent(id)}/category-strategies`,
    { method: 'GET' },
    signal
  )
}

export function reanalyzeCsvImport(id: string, version: number): Promise<CsvImportSession> {
  return customFetch<CsvImportSession>(`/imports/${encodeURIComponent(id)}/reanalyze`, {
    method: 'POST',
    body: { version },
  })
}

export function approveCsvImport(
  id: string,
  body: CsvImportApproveRequest
): Promise<CsvImportSession> {
  return customFetch<CsvImportSession>(`/imports/${encodeURIComponent(id)}/approve`, {
    method: 'POST',
    body,
  })
}

export function retryCsvImport(id: string): Promise<CsvImportSession> {
  return customFetch<CsvImportSession>(`/imports/${encodeURIComponent(id)}/retry`, {
    method: 'POST',
  })
}

export function deleteCsvImportRawData(id: string): Promise<void> {
  return customFetch<void>(`/imports/${encodeURIComponent(id)}/raw-data`, {
    method: 'DELETE',
  })
}

export function deleteCsvImport(id: string): Promise<void> {
  return customFetch<void>(`/imports/${encodeURIComponent(id)}`, {
    method: 'DELETE',
  })
}

export function getCsvImportProposalGroup(id: string): Promise<ProposalGroupView> {
  return customFetch<{ proposal_group: ProposalGroupView }>(
    `/agents/proposal-groups/${encodeURIComponent(id)}`,
    { method: 'GET' }
  ).then((response) => response.proposal_group)
}

export function approveCsvImportProposalGroup(
  id: string,
  expectedVersion: number
): Promise<ProposalGroupView> {
  return customFetch<{ proposal_group: ProposalGroupView }>(
    `/agents/proposal-groups/${encodeURIComponent(id)}/approve-all`,
    { method: 'POST', body: { expected_version: expectedVersion } }
  ).then((response) => response.proposal_group)
}

export function rejectCsvImportProposalGroup(
  id: string,
  expectedVersion: number
): Promise<ProposalGroupView> {
  return customFetch<{ proposal_group: ProposalGroupView }>(
    `/agents/proposal-groups/${encodeURIComponent(id)}/reject-all`,
    { method: 'POST', body: { expected_version: expectedVersion } }
  ).then((response) => response.proposal_group)
}
