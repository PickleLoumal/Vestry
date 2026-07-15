import type { Meta, StoryObj } from '@storybook/react-vite'
import { MemoryRouter } from 'react-router-dom'

import { OnboardingCompletion } from './OnboardingCompletion'
import { OnboardingProfileForm } from './OnboardingProfileForm'
import type { OnboardingState } from './types'

type StarterCategoryRoot = {
  draftId: string
  name: string
  categoryType: 'expense' | 'income'
  children: readonly { suffix: string; name: string }[]
}

// Mirrors vestry/onboarding/defaults.py::starter_categories_draft.
const starterCategoryRoots = [
  {
    draftId: 'expense-housing',
    name: 'Housing',
    categoryType: 'expense',
    children: [
      { suffix: 'rent-housing-payment', name: 'Rent / housing payment' },
      { suffix: 'utilities', name: 'Utilities' },
      { suffix: 'home-maintenance', name: 'Home maintenance' },
    ],
  },
  {
    draftId: 'expense-food',
    name: 'Food',
    categoryType: 'expense',
    children: [
      { suffix: 'groceries', name: 'Groceries' },
      { suffix: 'dining-out', name: 'Dining out' },
    ],
  },
  {
    draftId: 'expense-transport',
    name: 'Transport',
    categoryType: 'expense',
    children: [
      { suffix: 'public-transport', name: 'Public transport' },
      { suffix: 'ride-hailing', name: 'Ride hailing' },
      { suffix: 'fuel-parking', name: 'Fuel & parking' },
    ],
  },
  {
    draftId: 'expense-health',
    name: 'Health',
    categoryType: 'expense',
    children: [
      { suffix: 'medical', name: 'Medical' },
      { suffix: 'health-insurance', name: 'Health insurance' },
    ],
  },
  {
    draftId: 'expense-lifestyle',
    name: 'Lifestyle',
    categoryType: 'expense',
    children: [
      { suffix: 'shopping', name: 'Shopping' },
      { suffix: 'entertainment', name: 'Entertainment' },
      { suffix: 'subscriptions', name: 'Subscriptions' },
      { suffix: 'personal-care', name: 'Personal care' },
    ],
  },
  {
    draftId: 'expense-family',
    name: 'Family',
    categoryType: 'expense',
    children: [
      { suffix: 'childcare-education', name: 'Childcare & education' },
      { suffix: 'family-support', name: 'Family support' },
      { suffix: 'pets', name: 'Pets' },
    ],
  },
  {
    draftId: 'expense-travel',
    name: 'Travel',
    categoryType: 'expense',
    children: [
      { suffix: 'flights-transport', name: 'Flights / transport' },
      { suffix: 'accommodation', name: 'Accommodation' },
      { suffix: 'in-trip-spending', name: 'In-trip spending' },
    ],
  },
  {
    draftId: 'expense-other',
    name: 'Other',
    categoryType: 'expense',
    children: [
      { suffix: 'taxes-government-fees', name: 'Taxes & government fees' },
      { suffix: 'gifts-donations', name: 'Gifts & donations' },
      { suffix: 'uncategorized', name: 'Uncategorized' },
    ],
  },
  {
    draftId: 'income-employment',
    name: 'Employment',
    categoryType: 'income',
    children: [
      { suffix: 'salary', name: 'Salary' },
      { suffix: 'bonus', name: 'Bonus' },
    ],
  },
  {
    draftId: 'income-business',
    name: 'Business',
    categoryType: 'income',
    children: [
      { suffix: 'business-revenue', name: 'Business revenue' },
      { suffix: 'freelance', name: 'Freelance' },
    ],
  },
  {
    draftId: 'income-investment',
    name: 'Investment',
    categoryType: 'income',
    children: [
      { suffix: 'dividends', name: 'Dividends' },
      { suffix: 'interest', name: 'Interest' },
    ],
  },
  {
    draftId: 'income-other',
    name: 'Other income',
    categoryType: 'income',
    children: [],
  },
] satisfies readonly StarterCategoryRoot[]

const starterCategories = starterCategoryRoots.flatMap((root) => [
  {
    draft_id: root.draftId,
    name: root.name,
    category_type: root.categoryType,
  },
  ...root.children.map((child) => ({
    draft_id: `${root.draftId}-${child.suffix}`,
    name: child.name,
    category_type: root.categoryType,
    parent_draft_id: root.draftId,
  })),
])

const populatedState: OnboardingState = {
  status: 'in_progress',
  currentStep: 'accounts',
  sessionId: 'storybook-onboarding-session',
  locale: 'zh-Hans',
  welcomeCompleted: true,
  profileFocus: 'profile_ready',
  sectionCompletion: {
    about_me: 1,
    style: 1,
    goals: 1,
    accounts: 0.75,
    categories: 0,
    budget: 0,
  },
  formProgress: {
    currentField: 'accounts.cards.0.limit',
    completed: 18,
    total: 32,
    currentStepIndex: 2,
    fields: [],
  },
  steps: [
    {
      step: 'baseline',
      status: 'reviewed',
      version: 2,
      confirmedEntityIds: [],
      draft: {
        preferred_name: 'Jacky',
        reporting_currency: 'HKD',
        average_monthly_take_home_income: 50_000,
        average_monthly_all_in_expenses: 31_800,
        income_stability: 'stable',
        expense_tag_percentages: {
          'Fixed Expenses': 48,
          'Daily Expenses': 37,
          'Unexpected Expenses': 15,
        },
      },
    },
    {
      step: 'profile',
      status: 'reviewed',
      version: 2,
      confirmedEntityIds: [],
      draft: {
        age_band: '25_34',
        employment_status: 'self_employed',
        risk_posture: 'balanced',
        primary_financial_goal: '建立六个月应急储备，同时提高长期投资比例',
      },
    },
    {
      step: 'accounts',
      status: 'draft',
      version: 1,
      confirmedEntityIds: [],
      draft: {
        has_credit_cards: true,
        cash_accounts: [
          {
            draft_id: 'cash-hsbc-one',
            name: 'HSBC One',
            subtype: 'checking',
            balance: 86_420,
            currency_code: 'HKD',
          },
          {
            draft_id: 'cash-mox-savings',
            name: 'Mox Savings',
            subtype: 'savings',
            balance: 128_500,
            currency_code: 'HKD',
          },
        ],
        credit_cards: [
          {
            draft_id: 'card-hsbc-visa',
            name: 'HSBC Visa Signature',
            currency_code: 'HKD',
            bank_total_exposure: 12_840,
            credit_limit: 80_000,
            repayment_behavior: 'full_balance',
          },
        ],
        installments: [
          {
            name: 'MacBook Pro',
            credit_card_draft_id: 'card-hsbc-visa',
            original_total_repayment_amount: 18_999,
            installments_paid: 7,
            installments_total: 12,
          },
        ],
      },
    },
    {
      step: 'categories',
      status: 'draft',
      version: 1,
      confirmedEntityIds: [],
      draft: {
        hierarchy_mode: 'multi',
        categories: starterCategories,
      },
    },
    {
      step: 'budget',
      status: 'draft',
      version: 1,
      confirmedEntityIds: [],
      draft: {
        month: '2026-08',
        currency: 'HKD',
        planned_monthly_savings: 10_000,
        ordinary_expense_budget: 35_000,
        category_allocations: [
          { category_draft_id: 'expense-housing-rent-housing-payment', amount: 9_800 },
          { category_draft_id: 'expense-housing-utilities', amount: 1_837.5 },
          { category_draft_id: 'expense-housing-home-maintenance', amount: 612.5 },
          { category_draft_id: 'expense-food-groceries', amount: 3_412.5 },
          { category_draft_id: 'expense-food-dining-out', amount: 1_837.5 },
          { category_draft_id: 'expense-transport-public-transport', amount: 1_400 },
          { category_draft_id: 'expense-transport-ride-hailing', amount: 1_050 },
          { category_draft_id: 'expense-transport-fuel-parking', amount: 1_050 },
          { category_draft_id: 'expense-health-medical', amount: 875 },
          { category_draft_id: 'expense-health-health-insurance', amount: 875 },
          { category_draft_id: 'expense-lifestyle-shopping', amount: 1_050 },
          { category_draft_id: 'expense-lifestyle-entertainment', amount: 875 },
          { category_draft_id: 'expense-lifestyle-subscriptions', amount: 700 },
          { category_draft_id: 'expense-lifestyle-personal-care', amount: 875 },
          { category_draft_id: 'expense-family-childcare-education', amount: 875 },
          { category_draft_id: 'expense-family-family-support', amount: 525 },
          { category_draft_id: 'expense-family-pets', amount: 350 },
          { category_draft_id: 'expense-travel-flights-transport', amount: 1_750 },
          { category_draft_id: 'expense-travel-accommodation', amount: 1_050 },
          { category_draft_id: 'expense-travel-in-trip-spending', amount: 700 },
          { category_draft_id: 'expense-other-taxes-government-fees', amount: 1_400 },
          { category_draft_id: 'expense-other-gifts-donations', amount: 1_050 },
          { category_draft_id: 'expense-other-uncategorized', amount: 1_050 },
        ],
        tag_allocations: [
          { tag: 'Fixed Expenses', amount: 16_800 },
          { tag: 'Daily Expenses', amount: 12_950 },
          { tag: 'Unexpected Expenses', amount: 5_250 },
        ],
      },
    },
    {
      step: 'review',
      status: 'pending',
      version: 0,
      confirmedEntityIds: [],
      draft: {},
    },
  ],
  createdAt: '2026-07-15T01:00:00Z',
  updatedAt: '2026-07-15T01:30:00Z',
  completedAt: null,
  initialHealthSnapshot: null,
}

const earlyState: OnboardingState = {
  ...populatedState,
  currentStep: 'profile',
  sectionCompletion: {
    about_me: 1,
    style: 0.5,
    goals: 0,
    accounts: 0,
    categories: 0,
    budget: 0,
  },
  formProgress: {
    currentField: 'profile.risk_posture',
    completed: 9,
    total: 32,
    currentStepIndex: 1,
    fields: [],
  },
  steps: populatedState.steps.map((stage) =>
    stage.step === 'profile'
      ? { ...stage, status: 'draft' }
      : stage.step === 'baseline'
        ? stage
        : { ...stage, status: 'pending', version: 0, draft: {} }
  ),
}

const completedState: OnboardingState = {
  ...populatedState,
  status: 'completed',
  currentStep: null,
  sectionCompletion: {
    about_me: 1,
    style: 1,
    goals: 1,
    accounts: 1,
    categories: 1,
    budget: 1,
  },
  formProgress: {
    currentField: null,
    completed: 32,
    total: 32,
    currentStepIndex: null,
    fields: [],
  },
  steps: populatedState.steps.map((stage) => ({
    ...stage,
    status: 'confirmed',
    version: Math.max(1, stage.version),
  })),
  completedAt: '2026-07-15T02:00:00Z',
  initialHealthSnapshot: {
    metrics: {
      savings_rate: { value: 0.2, status: 'healthy', source: 'user_estimate' },
      cash_coverage_months: { value: 6.76, status: 'healthy', source: 'ledger' },
      debt_service_ratio: { value: 0.08, status: 'healthy', source: 'ledger' },
    },
    risks: [{ risk: 'income_concentration', severity: 2 }],
    first_action: { risk: 'review_insurance_coverage', severity: 2 },
    source_legend: {
      ledger: 'Calculated from ledger balances',
      user_estimate: 'Based on onboarding estimates',
    },
  },
}

const meta = {
  title: 'Onboarding/Profile form',
  component: OnboardingProfileForm,
  decorators: [
    (Story, context) => (
      <MemoryRouter>
        {context.name === 'Completed' ? (
          <div className="min-h-screen bg-white">
            <Story />
          </div>
        ) : (
          <div
            data-onboarding-profile-region
            className="flex min-h-screen items-start justify-center bg-zinc-100 px-8 py-6 xl:px-12 xl:py-8"
          >
            <Story />
          </div>
        )}
      </MemoryRouter>
    ),
  ],
  parameters: {
    layout: 'fullscreen',
  },
  args: {
    state: populatedState,
    locale: 'zh-Hans',
    draggableCanvas: true,
  },
  argTypes: {
    locale: {
      control: 'select',
      options: ['en', 'zh-Hans', 'zh-Hant', 'es', 'fr', 'de', 'pt', 'ja', 'ko'],
    },
    followUpdatesRequestKey: { control: false },
    pauseFollowRequestKey: { control: false },
    onFollowUpdatesChange: { control: false },
    onActiveFieldChange: { control: false },
    entranceActive: { control: false },
    onEntranceReveal: { control: false },
    onEntranceComplete: { control: false },
  },
} satisfies Meta<typeof OnboardingProfileForm>

export default meta

type Story = StoryObj<typeof meta>

export const Populated: Story = {}

export const EarlyProgress: Story = {
  args: {
    state: earlyState,
  },
}

export const FilledForm: Story = {
  args: {
    state: completedState,
  },
}

export const Completed: Story = {
  args: {
    state: completedState,
  },
  render: ({ state, locale }) => <OnboardingCompletion state={state} locale={locale} />,
}
