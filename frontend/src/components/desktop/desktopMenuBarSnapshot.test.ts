import type { TransactionResponse } from '@/components/transactions/types'
import type { BudgetPlanReadResult } from '@/shared/api/budgetPlan'
import type { SessionSummary } from '@/shared/api/generated/model'
import { describe, expect, it } from 'vitest'
import {
  createDesktopMenuBarSnapshot,
  projectDesktopMenuBarRecentChats,
  projectDesktopMenuBarRecentTransactions,
} from './desktopMenuBarSnapshot'

describe('desktop menu bar snapshot', () => {
  it('projects the canonical budget response without recalculating financial facts', () => {
    const budget = JSON.parse(
      '{"availability":"available","month":"2026-07","as_of_date":"2026-07-23","spent":3500,"total_amount":10000,"currency":"HKD"}'
    ) as BudgetPlanReadResult

    expect(
      createDesktopMenuBarSnapshot({
        budgetResult: budget,
        budgetFailed: false,
        sessions: [],
        sessionsFailed: false,
        transactions: [],
        transactionsFailed: false,
      }).budget
    ).toEqual({
      availability: 'available',
      month: '2026-07',
      asOfDate: '2026-07-23',
      spent: 3500,
      totalAmount: 10000,
    })
  })

  it('keeps the eight most recent active chats as single-line menu items', () => {
    const sessions: SessionSummary[] = [
      ...(JSON.parse(
        '[{"session_id":"archived","title":"Archived chat","archived_at":"2026-07-22T12:00:00Z"},{"session_id":"automation","title":"Monthly close","source_kind":"automation","automation_name":"Finance close"}]'
      ) as SessionSummary[]),
      ...Array.from({ length: 9 }, (_, index) => ({
        // biome-ignore lint/style/useNamingConvention: Fixture mirrors the generated API contract.
        session_id: `session-${index}`,
        title: index === 0 ? null : `Chat ${index}`,
      })),
    ]

    const recentChats = projectDesktopMenuBarRecentChats(sessions, false)

    expect(recentChats).toHaveLength(8)
    expect(recentChats?.[0]).toEqual({
      sessionId: 'automation',
      title: 'Monthly close',
    })
    expect(recentChats?.[1]).toEqual({
      sessionId: 'session-0',
      title: 'Untitled chat',
    })
  })

  it('projects the latest three transactions with the canonical account-name rules', () => {
    const transactions = JSON.parse(`[
      {
        "id":"expense-1",
        "type":"expense",
        "amount":45,
        "currency":"HKD",
        "amount_base":45,
        "reporting_currency":"HKD",
        "description":"Morning coffee",
        "date":"2026-07-23",
        "source_account":"Daily Card",
        "destination_account":""
      },
      {
        "id":"income-1",
        "type":"income",
        "amount":12000,
        "currency":"HKD",
        "amount_base":12000,
        "reporting_currency":"HKD",
        "description":"Client payment",
        "date":"2026-07-22",
        "source_account":"",
        "destination_account":"Business Account"
      },
      {
        "id":"transfer-1",
        "type":"transfer",
        "amount":2500,
        "currency":"HKD",
        "amount_base":2500,
        "reporting_currency":"HKD",
        "description":"Move to savings",
        "date":"2026-07-21",
        "source_account":"Current Account",
        "destination_account":"Savings"
      },
      {
        "id":"expense-2",
        "type":"expense",
        "amount":80,
        "currency":"HKD",
        "amount_base":80,
        "reporting_currency":"HKD",
        "description":"Lunch",
        "date":"2026-07-20",
        "source_account":"Daily Card",
        "destination_account":""
      }
    ]`) as TransactionResponse[]

    expect(projectDesktopMenuBarRecentTransactions(transactions, false)).toEqual([
      {
        transactionId: 'expense-1',
        title: 'Morning coffee',
        accountName: 'Daily Card',
        transactionType: 'expense',
        amount: 45,
        currency: 'HKD',
      },
      {
        transactionId: 'income-1',
        title: 'Client payment',
        accountName: 'Business Account',
        transactionType: 'income',
        amount: 12000,
        currency: 'HKD',
      },
      {
        transactionId: 'transfer-1',
        title: 'Move to savings',
        accountName: 'Current Account → Savings',
        transactionType: 'transfer',
        amount: 2500,
        currency: 'HKD',
      },
    ])
  })

  it('distinguishes no effective budget from data that has not loaded', () => {
    const unavailable = JSON.parse(
      '{"availability":"unavailable","unavailable_reason":"no_effective_plan","month":"2026-07","query_scope":{"as_of":"2026-07-23"}}'
    ) as BudgetPlanReadResult

    expect(
      createDesktopMenuBarSnapshot({
        budgetResult: unavailable,
        budgetFailed: false,
        sessions: undefined,
        sessionsFailed: true,
        transactions: undefined,
        transactionsFailed: true,
      })
    ).toEqual({
      budget: {
        availability: 'unavailable',
        month: '2026-07',
        asOfDate: '2026-07-23',
        reason: 'no_effective_plan',
      },
      recentChats: null,
      recentTransactions: null,
    })
  })
})
