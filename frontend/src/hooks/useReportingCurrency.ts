import { useListLedgersLedgersGet } from '@/shared/api'
import type { LedgerResponse } from '@/shared/api/generated/model'
import { useMemo } from 'react'

function ledgerCreatedAtMs(createdAt: string | Date | null | undefined): number {
  if (!createdAt) return Number.MAX_SAFE_INTEGER
  const value = new Date(createdAt).getTime()
  return Number.isFinite(value) ? value : Number.MAX_SAFE_INTEGER
}

export function canonicalLedger(ledgers: LedgerResponse[]): LedgerResponse | null {
  return ledgers.reduce<LedgerResponse | null>((canonical, ledger) => {
    if (canonical === null) return ledger
    return ledgerCreatedAtMs(ledger.created_at) < ledgerCreatedAtMs(canonical.created_at)
      ? ledger
      : canonical
  }, null)
}

function extractLedgers(payload: unknown): LedgerResponse[] {
  if (Array.isArray(payload)) return payload as LedgerResponse[]
  if (!payload || typeof payload !== 'object') return []
  const record = payload as Record<string, unknown>
  if (Array.isArray(record.items)) return record.items as LedgerResponse[]
  if (Array.isArray(record.data)) return record.data as LedgerResponse[]
  return []
}

/**
 * The reporting currency selected in Settings.
 *
 * The canonical ledger is the persistence model behind that setting. Consumers
 * must not fall back to a response-local currency or a hard-coded code: `null`
 * means the user's setting has not loaded (or their ledger has not been created).
 */
export function useReportingCurrency() {
  const query = useListLedgersLedgersGet()
  const ledgers = useMemo(() => extractLedgers(query.data), [query.data])
  const ledger = useMemo(() => canonicalLedger(ledgers), [ledgers])

  return {
    currency: ledger?.reporting_currency?.trim().toUpperCase() || null,
    ledger,
    isLoading: query.isLoading,
    isError: query.isError,
  }
}
