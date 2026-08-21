const assert = require('node:assert/strict')
const test = require('node:test')

const {
  formatBudgetUsageHeadline,
  formatRecentChatLabel,
  formatRecentTransactionLabel,
  normalizeMenuBarSnapshot,
} = require('../dist/menu-bar-content.js')

const availableBudget = {
  availability: 'available',
  month: '2026-07',
  asOfDate: '2026-07-23',
  spent: 3500,
  totalAmount: 10000,
}

test('menu bar snapshot validates financial quantities and sanitizes recent chats', () => {
  assert.deepEqual(
    normalizeMenuBarSnapshot({
      budget: availableBudget,
      recentChats: [
        {
          sessionId: 'session-1',
          title: '  Budget\nreview  ',
        },
      ],
      recentTransactions: [
        {
          transactionId: 'transaction-1',
          title: '  Morning\ncoffee  ',
          accountName: '  Daily   Card ',
          transactionType: 'expense',
          amount: 45,
          currency: 'hkd',
        },
      ],
    }),
    {
      budget: availableBudget,
      recentChats: [
        {
          sessionId: 'session-1',
          title: 'Budget review',
        },
      ],
      recentTransactions: [
        {
          transactionId: 'transaction-1',
          title: 'Morning coffee',
          accountName: 'Daily Card',
          transactionType: 'expense',
          amount: 45,
          currency: 'HKD',
        },
      ],
    }
  )

  assert.throws(
    () =>
      normalizeMenuBarSnapshot({
        budget: { ...availableBudget, totalAmount: 0 },
        recentChats: [],
        recentTransactions: [],
      }),
    /Budget total amount is invalid/
  )
  assert.throws(
    () =>
      normalizeMenuBarSnapshot({
        budget: availableBudget,
        recentChats: Array.from({ length: 9 }, (_, index) => ({
          sessionId: `session-${index}`,
          title: `Chat ${index}`,
        })),
        recentTransactions: [],
      }),
    /recent chats are invalid/
  )
  assert.throws(
    () =>
      normalizeMenuBarSnapshot({
        budget: availableBudget,
        recentChats: [],
        recentTransactions: Array.from({ length: 4 }, (_, index) => ({
          transactionId: `transaction-${index}`,
          title: `Transaction ${index}`,
          accountName: 'Daily Card',
          transactionType: 'expense',
          amount: 45,
          currency: 'HKD',
        })),
      }),
    /recent transactions are invalid/
  )
})

test('menu bar budget, chat, and transaction labels match the compact native layout', () => {
  assert.equal(formatBudgetUsageHeadline(availableBudget), 'Monthly 35% · Jul 23')

  const longTitle = 'This title is deliberately longer than the native menu should display'
  assert.equal(Array.from(formatRecentChatLabel(longTitle)).length, 64)
  assert.match(formatRecentChatLabel(longTitle), /…$/)

  assert.equal(
    formatRecentTransactionLabel({
      transactionId: 'transaction-1',
      title: 'Morning coffee',
      accountName: 'Daily Card',
      transactionType: 'expense',
      amount: 45,
      currency: 'HKD',
    }),
    'Morning coffee · −HK$45.00'
  )
})
