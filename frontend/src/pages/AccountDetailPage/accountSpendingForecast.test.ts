import { describe, expect, it } from 'vitest'
import type { AccountResponse } from '@/shared/api'
import type { CreditCardStatementResponse } from '@/shared/api/generated/model/creditCardStatementResponse'
import type { TransactionResponse } from '@/components/transactions/types'
import { monthlySpendingForecast } from './calculateSpendingForecast'

const account = { id: 'card', type: 'credit_card', currency_code: 'HKD' } as AccountResponse
const charges = [{ id: 'charge', date: '2026-10-02', type: 'expense', amount: 999, currency: 'USD' }] as TransactionResponse[]
const statement = {
  cycle_start_date: '2026-10-01', closing_date: '2026-10-31',
  charge_transaction_ids: ['charge'], activity_amounts: { charge: 100 },
  statement_balance: 70, settled_amount: 0,
} as CreditCardStatementResponse

describe('monthly spending window', () => {
  it('uses calendar-month spending across card cycles regardless of outstanding balances or repayments', () => {
    const txs = [
      { ...charges[0], id: 'sep', date: '2026-09-10' },
      { ...charges[0], id: 'oct-before-close', date: '2026-10-02' },
      { ...charges[0], id: 'oct-after-close', date: '2026-10-12' },
      { ...charges[0], id: 'payment', date: '2026-10-13', type: 'transfer' },
    ] as TransactionResponse[]
    const cycles = [
      { ...statement, cycle_start_date: '2026-08-06', closing_date: '2026-09-05', charge_transaction_ids: [], activity_amounts: {} },
      { ...statement, cycle_start_date: '2026-09-06', closing_date: '2026-10-05', charge_transaction_ids: ['sep', 'oct-before-close'], activity_amounts: { sep: 300, 'oct-before-close': 100 } },
      { ...statement, cycle_start_date: '2026-10-06', closing_date: '2026-11-05', charge_transaction_ids: ['oct-after-close'], activity_amounts: { 'oct-after-close': 50 } },
    ] as CreditCardStatementResponse[]
    const result = monthlySpendingForecast(account, txs, '2026-10-15', cycles)
    expect(result.months[5]).toEqual({ date: '2026-10', actual: 150, projected: 150 })
    expect(result.projectedSpending).toBe(300)
    expect(monthlySpendingForecast(account, txs, '2026-10-15', cycles.map(cycle => ({
      ...cycle, statement_balance: -500, settled_amount: 1000,
    }))).projectedSpending).toBe(300)
    const exceeded = monthlySpendingForecast(account, txs, '2026-10-15', [
      ...cycles.slice(0, 2), { ...cycles[2], activity_amounts: { 'oct-after-close': 500 } },
    ])
    expect(exceeded.projectedSpending).toBe(600)
    expect(exceeded.months[5].projected).toBe(0)
  })

  it.each(Array.from({ length: 12 }, (_, index) => index + 1))('counts month %s once in both inclusive six-month windows', month => {
    const current = `2026-${String(month).padStart(2, '0')}`
    const { months } = monthlySpendingForecast(account, [], `${current}-15`)
    expect(months).toHaveLength(11)
    expect(new Set(months.map(row => row.date)).size).toBe(11)
    expect(months.filter(row => row.date <= current)).toHaveLength(6)
    expect(months.filter(row => row.date >= current)).toHaveLength(6)
    expect(months[5].date).toBe(current)
  })

  const cash = { ...account, type: 'asset', opening_balance_as_of: '2026-06-01' } as AccountResponse
  const expense = (date: string, amount: number) => ({ id: date, date, type: 'expense', source_account_id: cash.id, currency: 'HKD', amount }) as TransactionResponse
  it('uses complete-month average, independent of month length and current partial spend', () => {
    const txs = ['06', '07', '08', '09', '10', '11'].map(month => expense(`2026-${month}-15`, 300))
    txs.push(expense('2026-12-02', 100))
    const result = monthlySpendingForecast(cash, txs, '2026-12-15')
    expect(result.months.map(row => row.date)).toEqual(['2026-07', '2026-08', '2026-09', '2026-10', '2026-11', '2026-12', '2027-01', '2027-02', '2027-03', '2027-04', '2027-05'])
    expect(result.months.filter(row => row.date < '2026-12')).toHaveLength(5)
    expect(result.months.filter(row => row.date >= '2026-12')).toHaveLength(6)
    expect(result.projectedSpending).toBe(300)
    expect(result.monthlyEstimate).toBe(300)
    expect(result.months.map(row => row.projected)).toEqual([0, 0, 0, 0, 0, 200, 300, 300, 300, 300, 300])
    expect(monthlySpendingForecast(cash, [...txs, expense('2026-12-10', 1000)], '2026-12-15').months[5].projected).toBe(0)
  })
  it('excludes partial opening months and missing months but includes covered zero-spend months', () => {
    const result = monthlySpendingForecast({ ...cash, opening_balance_as_of: '2026-09-15' }, [expense('2026-09-20', 999), expense('2026-10-02', 400)], '2026-12-15')
    expect(result.monthlyEstimate).toBe(200)
    expect(result.months[2].actual).toBeNull()
  })
  it('keeps estimates unavailable without a complete prior month', () => {
    const result = monthlySpendingForecast(account, charges, '2026-10-10', [statement])
    expect(result.monthlyEstimate).toBeNull()
    expect(result.months[5]).toEqual({ date: '2026-10', actual: 100, projected: null })
    expect(result.months[6].projected).toBeNull()
    expect(result.projectedSpending).toBeNull()
  })
  it('uses canonical card charges from fully covered months, not foreign transaction amounts', () => {
    const oldCharge = { ...charges[0], id: 'old', date: '2026-09-02' }
    const oldStatement = { ...statement, cycle_start_date: '2026-09-01', closing_date: '2026-09-30', charge_transaction_ids: ['old'], activity_amounts: { old: 300 } }
    const result = monthlySpendingForecast(account, [...charges, oldCharge], '2026-10-10', [oldStatement, statement])
    expect(result.projectedSpending).toBe(300)
    expect(result.monthlyEstimate).toBe(300)
    expect(result.months[5].projected).toBe(200)
    expect(monthlySpendingForecast(account, charges, '2026-10-10', [oldStatement, statement]).monthlyEstimate).toBeNull()
  })
})
