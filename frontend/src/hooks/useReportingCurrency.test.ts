import type { LedgerResponse } from '@/shared/api/generated/model'
import { describe, expect, it } from 'vitest'
import { canonicalLedger } from './useReportingCurrency'

function ledger(id: string, reportingCurrency: string, createdAt: string): LedgerResponse {
  return {
    id,
    name: id,
    reporting_currency: reportingCurrency,
    created_at: createdAt,
  }
}

describe('canonicalLedger', () => {
  it('uses the oldest user ledger regardless of API ordering', () => {
    const settingsLedger = ledger('settings-ledger', 'USD', '2026-01-01T00:00:00Z')
    const laterLedger = ledger('later-ledger', 'HKD', '2026-02-01T00:00:00Z')

    expect(canonicalLedger([laterLedger, settingsLedger])).toEqual(settingsLedger)
    expect(canonicalLedger([settingsLedger, laterLedger])).toEqual(settingsLedger)
  })

  it('returns null instead of inventing a currency before settings exist', () => {
    expect(canonicalLedger([])).toBeNull()
  })
})
