import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { customFetch } from '@/shared/api/fetcher'
import type {
  CsvImportApproveRequest,
  CsvImportMappingUpdate,
  CsvImportRowDecisionsUpdate,
  CsvImportRowFilters,
  CsvImportRowsResponse,
  CsvImportSession,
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
  if (filters.decision && filters.decision !== 'all') query.set('decision', filters.decision)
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

export function updateCsvImportMapping(
  id: string,
  body: CsvImportMappingUpdate
): Promise<CsvImportSession> {
  return customFetch<CsvImportSession>(`/imports/${encodeURIComponent(id)}/mapping`, {
    method: 'PATCH',
    body,
  })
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
