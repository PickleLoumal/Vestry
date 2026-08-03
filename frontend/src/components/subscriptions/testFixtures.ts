import type {
  SubscriptionResponse,
  SubscriptionScheduleRevisionResponse,
} from '@/shared/api/generated/model'

export function buildSubscriptionFixture(
  overrides: Partial<SubscriptionResponse> = {}
): SubscriptionResponse {
  const schedule: SubscriptionScheduleRevisionResponse = {
    revision_id: 'revision_1',
    frequency: 'monthly',
    effective_from: '2026-05-01',
    effective_until: null,
    timezone: 'Asia/Hong_Kong',
    day_mode: 'day_of_month',
    day_of_month: 3,
  }
  return {
    id: 'sub_1',
    name: 'Service',
    amount: 10,
    currency: 'HKD',
    schedule,
    schedule_revisions: [schedule],
    next_due_date: '2026-06-03',
    next_due_occurrence_key: 'subscription:sub_1:revision_1:2026-06-03',
    outstanding_occurrence_keys: [],
    posted_occurrence_keys: [],
    occurrence_bindings: [],
    pause_intervals: [],
    as_of: '2026-06-01',
    version: 1,
    created_at: '2026-05-01T00:00:00Z',
    updated_at: '2026-05-01T00:00:00Z',
    category_id: null,
    account_id: 'acct_1',
    tags: [],
    auto_post: true,
    active: true,
    ...overrides,
  }
}
