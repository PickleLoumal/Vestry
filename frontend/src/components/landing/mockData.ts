/**
 * Landing-page vignette data. Shapes mirror the current production contracts
 * so vignettes can reuse the real interaction surfaces without compatibility
 * adapters or a parallel mock UI kit.
 * Figures are illustrative, clearly plausible, and never presented as a claim.
 *
 * NOTE: the legacy `PermissionRequestCard` ("Authorization request") is a
 * deprecated surface and must never appear on the landing page — every
 * vignette here renders the proposal-group form of ToolPermissionCard.
 */

import type { ToolPermissionCardLookupData } from '@/components/tool-permission/ToolPermissionCard'
import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import type { ToolPermissionState } from '@/components/tool-permission/types'

export { DEMO_CHECKUP_ANSWER } from './feature-sections/demo-data/citation'
export { DEMO_BUDGET_GROUP } from './feature-sections/demo-data/budget'
export { DEMO_MEMORY, DEMO_PLAYBOOKS, DEMO_SKILL_WALL } from './feature-sections/demo-data/team'

// --- Clarification vignette (the real ask_user_question card) -----------------

/**
 * Feeds the production `AskQuestionCard` (pending state) so the landing shows
 * the exact clarification surface from chat: header, lettered options with
 * descriptions, the "Other…" free-text row, Skip/Continue.
 */
export const DEMO_ASK_QUESTION: ToolPermissionState = {
  callId: 'demo-ask-question',
  toolName: 'ask_user_question',
  decision: 'ask',
  status: 'pending',
  arguments: {
    questions: [
      {
        question: 'Should both HKD entries post to HSBC Premier Mastercard?',
        header: 'Transaction',
        multiSelect: false,
        options: [
          {
            label: 'Yes, HSBC Premier Mastercard',
            description: 'use the same card for both HKD entries',
          },
          {
            label: 'No, split cards',
            description: 'ramen on Premier, taxi on Standard Chartered',
          },
          {
            label: 'Use Standard Chartered for both',
            description: 'post both entries to the alternate card',
          },
          {
            label: 'Ask separately',
            description: 'set an account on each entry',
          },
        ],
      },
      {
        question: 'Which card should hold this instalment schedule?',
        header: 'Instalment',
        multiSelect: false,
        options: [
          {
            label: 'HSBC Premier Mastercard',
            description: 'your usual card for electronics instalments',
          },
          {
            label: 'Standard Chartered Visa Signature',
            description: 'use this if the statement should clear from another card',
          },
          {
            label: 'Citibank PremierMiles',
            description: 'keep this schedule away from the regular card',
          },
          {
            label: 'Decide later',
            description: 'save the plan without binding the card yet',
          },
        ],
      },
      {
        question: 'Which billing day should this subscription use?',
        header: 'Subscription',
        multiSelect: false,
        options: [
          {
            label: '15th of each month',
            description: 'matches the date you gave in chat',
          },
          {
            label: 'Today',
            description: 'start the recurring bill from the current billing cycle',
          },
          {
            label: 'End of month',
            description: 'align the subscription with monthly close',
          },
          {
            label: 'Next statement date',
            description: 'start from the card statement cycle',
          },
        ],
      },
    ],
  },
}

// --- Action vignettes (real ToolPermissionCard, proposal-group form) ----------

/** One sentence becomes ledger-mapped entries. */
export const DEMO_BOOKING_GROUP: ProposalGroupView = {
  group_id: 'demo-group-booking',
  kind: 'transaction_batch',
  status: 'pending',
  title: '5 transactions',
  summary: 'Ramen, Uber, izakaya drinks, convenience store, and coffee.',
  version: 1,
  created_at: '2026-06-09T13:41:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-booking-ramen',
      display_order: 1,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-booking-ramen',
        supersedes_revision_id: null,
        summary: 'Ramen',
        details: {
          type_display: 'Expense',
          category_display: 'Food & Dining',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-08',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 128,
          currency: 'HKD',
          description: 'Ramen',
          date: '2026-06-08',
          source_account_id: 'demo-acct-red',
          category_id: 'demo-cat-dining',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T13:41:00Z',
      },
    },
    {
      item_id: 'demo-item-booking-taxi',
      display_order: 2,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-booking-taxi',
        supersedes_revision_id: null,
        summary: 'Uber',
        details: {
          type_display: 'Expense',
          category_display: 'Transport',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-08',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 86,
          currency: 'HKD',
          description: 'Uber',
          date: '2026-06-08',
          source_account_id: 'demo-acct-one',
          category_id: 'demo-cat-transport',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T13:41:00Z',
      },
    },
    {
      item_id: 'demo-item-booking-izakaya',
      display_order: 3,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-booking-izakaya',
        supersedes_revision_id: null,
        summary: 'Izakaya drinks',
        details: {
          type_display: 'Expense',
          category_display: 'Social',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-09',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 264,
          currency: 'HKD',
          description: 'Izakaya drinks',
          date: '2026-06-09',
          source_account_id: 'demo-acct-red',
          category_id: 'demo-cat-social',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T13:41:00Z',
      },
    },
    {
      item_id: 'demo-item-booking-konbini',
      display_order: 4,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-booking-konbini',
        supersedes_revision_id: null,
        summary: 'Convenience store',
        details: {
          type_display: 'Expense',
          category_display: 'Food & Dining',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-09',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 58,
          currency: 'HKD',
          description: 'Convenience store',
          date: '2026-06-09',
          source_account_id: 'demo-acct-one',
          category_id: 'demo-cat-food',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T13:41:00Z',
      },
    },
    {
      item_id: 'demo-item-booking-coffee',
      display_order: 5,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-booking-coffee',
        supersedes_revision_id: null,
        summary: 'Coffee',
        details: {
          type_display: 'Expense',
          category_display: 'Food & Dining',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-09',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 36,
          currency: 'HKD',
          description: 'Coffee',
          date: '2026-06-09',
          source_account_id: 'demo-acct-red',
          category_id: 'demo-cat-food',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T13:41:00Z',
      },
    },
  ],
}

/** Instalments are schedules, not twelve mystery charges. */
export const DEMO_INSTALLMENT_GROUP: ProposalGroupView = {
  group_id: 'demo-group-installment',
  kind: 'create_installment',
  status: 'pending',
  title: 'Instalment schedule',
  summary: 'Twelve monthly payments from the usual instalment card.',
  version: 1,
  created_at: '2026-06-09T13:44:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-installment',
      display_order: 1,
      action_type: 'create_installment',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-installment',
        supersedes_revision_id: null,
        summary: 'iPhone 17 Pro',
        details: {
          account_display: 'HSBC Premier Mastercard',
          account_card_network: 'mastercard',
          category_display: 'Shopping / Electronics',
          tags_display: 'Fixed',
          start_date: '2026-01-05',
        },
        impact_snapshot: {},
        payload: {
          name: 'iPhone 17 Pro',
          total_amount: 10_999,
          currency: 'HKD',
          installments_total: 12,
          installment_amount: 916.58,
          frequency: 'monthly',
          start_date: '2026-01-05',
          next_due_date: '2026-07-05',
          account_id: 'demo-acct-red',
          category_id: 'demo-cat-electronics',
          tags: ['Fixed'],
          auto_post: true,
          card_last4: '1638',
        },
        status: 'pending',
        created_at: '2026-06-09T13:44:00Z',
      },
    },
  ],
}

/** Subscriptions are commitments — created, repriced, paused with intent. */
export const DEMO_SUBSCRIPTION_GROUP: ProposalGroupView = {
  group_id: 'demo-group-subscription',
  kind: 'subscription_change',
  status: 'pending',
  title: 'Netflix subscription',
  summary: 'Netflix on HSBC Premier Mastercard, HK$78 per month.',
  version: 1,
  created_at: '2026-06-09T13:47:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-sub-create',
      display_order: 1,
      action_type: 'create_subscription',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-sub-create',
        supersedes_revision_id: null,
        summary: 'Netflix',
        details: {
          name: 'Netflix',
          source_url: 'https://www.netflix.com',
          currency: 'HKD',
          schedule: {
            frequency: 'monthly',
            effective_from: '2026-06-09',
            timezone: 'Asia/Hong_Kong',
            day_mode: 'day_of_month',
            day_of_month: 15,
          },
          account_id: 'demo-acct-one',
          account_display: '•••• 4821',
          account_card_network: 'mastercard',
          category_id: 'demo-cat-streaming',
          category_display: 'Entertainment / Streaming',
        },
        impact_snapshot: {},
        payload: {
          name: 'Netflix',
          source_url: 'https://www.netflix.com',
          amount: 78,
          currency: 'HKD',
          as_of: '2026-06-09',
          schedule: {
            frequency: 'monthly',
            effective_from: '2026-06-09',
            timezone: 'Asia/Hong_Kong',
            day_mode: 'day_of_month',
            day_of_month: 15,
          },
          account_id: 'demo-acct-one',
          category_id: 'demo-cat-streaming',
          tags: ['Fixed'],
          auto_post: true,
        },
        status: 'pending',
        created_at: '2026-06-09T13:47:00Z',
      },
    },
  ],
}

// --- Transactions: batch + multi-currency -----------------------------------

/** "A whole afternoon, in one message." — a 3-line batch, income + expenses. */
export const DEMO_BATCH_GROUP: ProposalGroupView = {
  group_id: 'demo-group-batch',
  kind: 'transaction_batch',
  status: 'pending',
  title: '3 transactions',
  summary: 'Three things from one message — parsed, categorised, and mapped to the ledger.',
  version: 1,
  created_at: '2026-06-09T18:10:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-batch-salary',
      display_order: 1,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-batch-salary',
        supersedes_revision_id: null,
        summary: 'June salary',
        details: {
          type_display: 'Income',
          category_display: 'Income / Salary',
          accounts_display: 'To: HSBC Premier Mastercard',
          date_display: '2026-06-09',
        },
        impact_snapshot: {},
        payload: {
          type: 'income',
          amount: 48_000,
          currency: 'HKD',
          description: 'June salary',
          date: '2026-06-09',
          source_account_id: 'demo-acct-one',
          category_id: 'demo-cat-salary',
          tags: ['Fixed'],
        },
        status: 'pending',
        created_at: '2026-06-09T18:10:00Z',
      },
    },
    {
      item_id: 'demo-item-batch-groceries',
      display_order: 2,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-batch-groceries',
        supersedes_revision_id: null,
        summary: 'Groceries — city’super',
        details: {
          type_display: 'Expense',
          category_display: 'Food & Dining',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-09',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 642,
          currency: 'HKD',
          description: 'Groceries — city’super',
          date: '2026-06-09',
          source_account_id: 'demo-acct-one',
          category_id: 'demo-cat-food',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T18:10:00Z',
      },
    },
    {
      item_id: 'demo-item-batch-taxi',
      display_order: 3,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-batch-taxi',
        supersedes_revision_id: null,
        summary: 'Taxi home',
        details: {
          type_display: 'Expense',
          category_display: 'Transport',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-09',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 110,
          currency: 'HKD',
          description: 'Taxi home',
          date: '2026-06-09',
          source_account_id: 'demo-acct-red',
          category_id: 'demo-cat-transport',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T18:10:00Z',
      },
    },
  ],
}

/** "Spent across three currencies. Booked at the executed rate." */
export const DEMO_MULTI_CURRENCY_GROUP: ProposalGroupView = {
  group_id: 'demo-group-multi-currency',
  kind: 'transaction_batch',
  status: 'pending',
  title: '3 multi-currency transactions',
  summary:
    'One trip, three currencies — each posted in its native currency at the executed rate, never silently converted.',
  version: 1,
  created_at: '2026-06-09T18:20:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-fx-jpy',
      display_order: 1,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-fx-jpy',
        supersedes_revision_id: null,
        summary: 'Ramen — Shinjuku',
        details: {
          type_display: 'Expense',
          category_display: 'Food & Dining / Restaurants',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-08',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 5_980,
          currency: 'JPY',
          description: 'Ramen — Shinjuku',
          date: '2026-06-08',
          source_account_id: 'demo-acct-red',
          category_id: 'demo-cat-dining',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T18:20:00Z',
      },
    },
    {
      item_id: 'demo-item-fx-usd',
      display_order: 2,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-fx-usd',
        supersedes_revision_id: null,
        summary: 'Lounge day pass',
        details: {
          type_display: 'Expense',
          category_display: 'Travel',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-08',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 59,
          currency: 'USD',
          description: 'Lounge day pass',
          date: '2026-06-08',
          source_account_id: 'demo-acct-red',
          category_id: 'demo-cat-travel',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T18:20:00Z',
      },
    },
    {
      item_id: 'demo-item-fx-hkd',
      display_order: 3,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-fx-hkd',
        supersedes_revision_id: null,
        summary: 'Airport express home',
        details: {
          type_display: 'Expense',
          category_display: 'Transport',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-08',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 115,
          currency: 'HKD',
          description: 'Airport express home',
          date: '2026-06-08',
          source_account_id: 'demo-acct-one',
          category_id: 'demo-cat-transport',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T18:20:00Z',
      },
    },
  ],
}

// --- Instalment creation (create_installment) --------------------------------

/** Create a fee-aware repayment schedule from one explicit amount contract. */
export const DEMO_CREATE_INSTALLMENT_GROUP: ProposalGroupView = {
  group_id: 'demo-group-create-installment',
  kind: 'create_installment',
  status: 'pending',
  title: 'Instalment contract',
  summary: 'Create a six-period principal schedule with explicit fee semantics.',
  version: 1,
  created_at: '2026-06-09T18:30:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-create-installment',
      display_order: 1,
      action_type: 'create_installment',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-create-installment',
        supersedes_revision_id: null,
        summary: 'iPhone 17 Pro — six-period plan',
        details: {
          account_display: '•••• 1638',
          account_card_network: 'mastercard',
          category_display: 'Shopping / Electronics',
          tags_display: 'Fixed',
          start_date: '2026-01-05',
        },
        impact_snapshot: {},
        payload: {
          name: 'iPhone 17 Pro',
          amount_basis: 'principal_total',
          amount: 5_499,
          fee_basis: 'none',
          currency: 'HKD',
          installments_total: 6,
          frequency: 'monthly',
          start_date: '2026-07-05',
          account_id: 'demo-acct-red',
          category_id: 'demo-cat-electronics',
          tags: ['Fixed'],
          origin: 'conversation',
        },
        status: 'pending',
        created_at: '2026-06-09T18:30:00Z',
      },
    },
  ],
}

// --- Subscription lifecycle (update / pause / resume / delete) ---------------

/** Commitments change — reprice, pause, resume, cancel, all in one lifecycle. */
export const DEMO_SUBSCRIPTION_LIFECYCLE_GROUP: ProposalGroupView = {
  group_id: 'demo-group-subscription-lifecycle',
  kind: 'subscription_change',
  status: 'pending',
  title: 'Subscription lifecycle',
  summary: 'Price, pause, resume, and cancellation changes tied to the recurring charge.',
  version: 1,
  created_at: '2026-06-09T18:40:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-sub-update',
      display_order: 1,
      action_type: 'update_subscription',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-sub-update',
        supersedes_revision_id: null,
        summary: 'Reprice Netflix',
        details: {
          subscription_id: 'demo-sub-netflix',
          current_subscription: {
            id: 'demo-sub-netflix',
            name: 'Netflix',
            amount: 78,
            currency: 'HKD',
            schedule: {
              frequency: 'monthly',
              effective_from: '2026-06-09',
              timezone: 'Asia/Hong_Kong',
              day_mode: 'day_of_month',
              day_of_month: 15,
            },
            next_due_date: '2026-06-15',
            version: 1,
            active: true,
          },
          before: { amount: 78 },
          after: { amount: 93 },
        },
        impact_snapshot: {},
        payload: {
          subscription_id: 'demo-sub-netflix',
          expected_version: 1,
          as_of: '2026-06-09',
          patch: { amount: 93 },
        },
        status: 'pending',
        created_at: '2026-06-09T18:40:00Z',
      },
    },
    {
      item_id: 'demo-item-sub-pause',
      display_order: 2,
      action_type: 'pause_subscription',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-sub-pause',
        supersedes_revision_id: null,
        summary: 'Pause Pure Fitness',
        details: {
          subscription_id: 'demo-sub-gym',
          current_subscription: { id: 'demo-sub-gym', name: 'Pure Fitness', active: true },
          before: { active: true },
          after: { active: false },
        },
        impact_snapshot: {},
        payload: { subscription_id: 'demo-sub-gym' },
        status: 'pending',
        created_at: '2026-06-09T18:40:00Z',
      },
    },
    {
      item_id: 'demo-item-sub-resume',
      display_order: 3,
      action_type: 'resume_subscription',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-sub-resume',
        supersedes_revision_id: null,
        summary: 'Resume iCloud+',
        details: {
          subscription_id: 'demo-sub-icloud',
          current_subscription: { id: 'demo-sub-icloud', name: 'iCloud+', active: false },
          before: { active: false },
          after: { active: true },
        },
        impact_snapshot: {},
        payload: { subscription_id: 'demo-sub-icloud' },
        status: 'pending',
        created_at: '2026-06-09T18:40:00Z',
      },
    },
    {
      item_id: 'demo-item-sub-delete',
      display_order: 4,
      action_type: 'delete_subscription',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-sub-delete',
        supersedes_revision_id: null,
        summary: 'Cancel an old trial',
        details: {
          subscription_id: 'demo-sub-old',
          current_subscription: {
            id: 'demo-sub-old',
            name: 'Disney+ (unused)',
            amount: 73,
            currency: 'HKD',
          },
          before: { name: 'Disney+ (unused)', amount: 73, currency: 'HKD' },
          after: { deleted: true },
          guardrail:
            'Cancellation removes only the subscription plan. Past transactions and journal entries stay on the books.',
        },
        impact_snapshot: {},
        payload: { subscription_id: 'demo-sub-old' },
        status: 'pending',
        created_at: '2026-06-09T18:40:00Z',
      },
    },
  ],
}

// --- Goal funds (contribute_goal_funds / release_goal_funds) -----------------

/** Transfer real money into a savings Goal account with both ledger legs preserved. */
export const DEMO_GOAL_FUNDS_GROUP: ProposalGroupView = {
  group_id: 'demo-group-goal-funds',
  kind: 'goal_funds',
  status: 'pending',
  title: 'Goal contribution',
  summary: 'Move 5,000 HKD from HSBC One into the Tokyo trip Goal account, settling 95,000 JPY.',
  version: 1,
  created_at: '2026-06-09T18:50:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-goal-funds',
      display_order: 1,
      action_type: 'contribute_goal_funds',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-goal-funds',
        supersedes_revision_id: null,
        summary: 'Contribute to Tokyo trip',
        details: {
          goal_id: 'demo-goal-tokyo',
          goal_display: 'Tokyo trip',
          action: 'contribute',
          source_account_id: 'demo-acct-one',
          source_account_display: 'HSBC One',
          source_currency: 'HKD',
          destination_account_display: 'Tokyo trip · Goal account',
          destination_currency: 'JPY',
          amount: 5_000,
          settled_amount: 95_000,
          executed_fx_rate: 19,
        },
        impact_snapshot: {},
        payload: {
          goal_id: 'demo-goal-tokyo',
          source_account_id: 'demo-acct-one',
          amount: 5_000,
          settled_amount: 95_000,
          executed_fx_rate: 19,
          idempotency_key: 'demo-goal-tokyo-contribution',
        },
        status: 'pending',
        created_at: '2026-06-09T18:50:00Z',
      },
    },
  ],
}

// --- Goals (create_goal / update_goal) ---------------------------------------

/** A goal Vestry can actually measure — primary metric + guardrail, scored from the ledger. */
export const DEMO_GOAL_CREATE_GROUP: ProposalGroupView = {
  group_id: 'demo-group-goal-create',
  kind: 'goal',
  status: 'pending',
  title: 'Emergency fund goal',
  summary:
    'A quantified goal — Vestry scores it from your ledger every night and tells you when it slips.',
  version: 1,
  created_at: '2026-06-09T19:00:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-goal-create',
      display_order: 1,
      action_type: 'create_goal',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-goal-create',
        supersedes_revision_id: null,
        summary: 'Build a six-month safety net',
        details: {
          metric_snapshot: {
            primary_metric: {
              metric_id: 'survival_runway.months',
              current_value: 4.2,
              progress_ratio: 0.7,
              passed: false,
            },
            guardrails: [
              {
                metric_id: 'savings_rate_percent',
                current_value: 16,
                progress_ratio: 0.8,
                passed: false,
              },
            ],
          },
        },
        impact_snapshot: {},
        payload: {
          title: 'Build a six-month safety net',
          kind: 'quantified',
          status: 'active',
          priority: 'critical',
          scope_type: 'ledger',
          primary_metric: {
            metric_id: 'survival_runway.months',
            operator: 'gte',
            target_value: 6,
            unit: 'months',
            label: 'Emergency runway',
            enabled: true,
          },
          guardrails: [
            {
              metric_id: 'savings_rate_percent',
              operator: 'gte',
              target_value: 20,
              unit: '%',
              label: 'Monthly savings rate',
              enabled: true,
            },
          ],
          target_date: '2026-12-31',
          metadata: {},
        },
        status: 'pending',
        created_at: '2026-06-09T19:00:00Z',
      },
    },
  ],
}

/** Raise the bar on an existing goal — the change, scored before you commit. */
export const DEMO_GOAL_UPDATE_GROUP: ProposalGroupView = {
  group_id: 'demo-group-goal-update',
  kind: 'goal',
  status: 'pending',
  title: 'Goal update',
  summary: 'You’re ahead of plan — raise the target and Vestry re-scores it on the spot.',
  version: 1,
  created_at: '2026-06-09T19:05:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-goal-update',
      display_order: 1,
      action_type: 'update_goal',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-goal-update',
        supersedes_revision_id: null,
        summary: 'Raise the runway target to 8 months',
        details: {
          metric_snapshot: {
            primary_metric: {
              metric_id: 'survival_runway.months',
              current_value: 6.1,
              progress_ratio: 0.76,
              passed: false,
            },
          },
        },
        impact_snapshot: {},
        payload: {
          goal_id: 'demo-goal-safety-net',
          patch: {
            title: 'Build an eight-month safety net',
            primary_metric: {
              metric_id: 'survival_runway.months',
              operator: 'gte',
              target_value: 8,
              unit: 'months',
              label: 'Emergency runway',
              enabled: true,
            },
          },
        },
        status: 'pending',
        created_at: '2026-06-09T19:05:00Z',
      },
    },
  ],
}

/** Offline lookup data so the proposal cards never query the API on the landing page. */
export const DEMO_LOOKUP_DATA: ToolPermissionCardLookupData = {
  accountsData: {
    source_accounts: [
      {
        id: 'demo-acct-red',
        name: '•••• 1638',
        type: 'liability',
        currency_code: 'HKD',
        current_balance: -12_450.32,
        card_network: 'mastercard',
        card_last4: '1638',
      },
      {
        id: 'demo-acct-one',
        name: 'HSBC Premier Mastercard',
        type: 'asset',
        currency_code: 'HKD',
        current_balance: 214_580,
        card_network: 'mastercard',
        card_last4: '4821',
      },
      {
        id: 'demo-acct-savings',
        name: 'Standard Chartered · Savings',
        type: 'asset',
        currency_code: 'HKD',
        current_balance: 96_000,
      },
    ],
    destination_accounts: [
      {
        id: 'demo-acct-savings',
        name: 'Standard Chartered · Savings',
        type: 'asset',
        currency_code: 'HKD',
        current_balance: 96_000,
      },
    ],
  },
  categories: [
    {
      id: 'demo-cat-dining',
      name: 'Restaurants',
      type: 'expense',
      full_path: 'Food & Dining / Restaurants',
    },
    { id: 'demo-cat-salary', name: 'Salary', type: 'income', full_path: 'Income / Salary' },
    {
      id: 'demo-cat-electronics',
      name: 'Electronics',
      type: 'expense',
      full_path: 'Shopping / Electronics',
    },
    {
      id: 'demo-cat-streaming',
      name: 'Streaming',
      type: 'expense',
      full_path: 'Entertainment / Streaming',
    },
    { id: 'demo-cat-rent', name: 'Rent', type: 'expense', full_path: 'Rent' },
    { id: 'demo-cat-food', name: 'Food & Dining', type: 'expense', full_path: 'Food & Dining' },
    { id: 'demo-cat-transport', name: 'Transport', type: 'expense', full_path: 'Transport' },
    { id: 'demo-cat-shopping', name: 'Shopping', type: 'expense', full_path: 'Shopping' },
    { id: 'demo-cat-subs', name: 'Subscriptions', type: 'expense', full_path: 'Subscriptions' },
    { id: 'demo-cat-social', name: 'Social', type: 'expense', full_path: 'Social' },
    { id: 'demo-cat-travel', name: 'Travel', type: 'expense', full_path: 'Travel' },
  ],
  businessTagsData: {
    tags: [
      { tag: 'Fixed', count: 12 },
      { tag: 'Everyday', count: 31 },
      { tag: 'Unexpected', count: 4 },
    ],
    total_transactions_with_business_tag: 47,
  },
}
