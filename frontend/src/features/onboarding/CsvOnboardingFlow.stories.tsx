import { ViewIcon, ViewOffSlashIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { Meta, StoryObj } from '@storybook/react-vite'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { type ButtonHTMLAttributes, type FormEvent, useState } from 'react'
import { MemoryRouter } from 'react-router'

import { VestryLogo } from '@/components/brand/VestryLogo'
import { Input } from '@/components/ui/Input'
import { cn } from '@/lib/utils'

import { makeSession } from '../csv-import/storyMocks'
import {
  CsvOnboardingFlow,
  type CsvOnboardingPrefill,
  type CsvOnboardingValues,
  FinancialProfileCard as FinancialProfileCardComponent,
} from './CsvOnboardingFlow'

const accountImportSession = makeSession({
  id: 'onboarding-csv-accounts',
  filename: 'hsbc-transactions.csv',
  currencies: ['HKD'],
  account_matches: [
    {
      source_value: 'HSBC One',
      entity_name: 'HSBC One',
      entity_type: 'asset',
      currency: 'HKD',
      resolution: 'create',
      confidence: 0.98,
      proposal_key: 'account-hsbc-one',
    },
    {
      source_value: 'HSBC Current Account',
      entity_name: 'HSBC Current Account',
      entity_type: 'asset',
      currency: 'HKD',
      resolution: 'create',
      confidence: 0.91,
      proposal_key: 'account-hsbc-current',
    },
    {
      source_value: 'Mox Savings',
      entity_name: 'Mox Savings',
      entity_type: 'asset',
      currency: 'HKD',
      resolution: 'create',
      confidence: 0.96,
      proposal_key: 'account-mox-savings',
    },
    {
      source_value: 'Visa Signature',
      entity_name: 'Visa Signature',
      entity_type: 'credit_card',
      currency: 'HKD',
      resolution: 'create',
      confidence: 0.94,
      proposal_key: 'account-visa-signature',
    },
  ],
  entity_setup: {
    accounts_confirmed_at: null,
    categories_confirmed_at: null,
    category_source: 'csv',
    strategy_id: null,
  },
})

const csvPrefill: CsvOnboardingPrefill = {
  fileName: 'hsbc-transactions.csv',
  dateRange: '1 February–31 July 2026',
  reportingCurrency: 'HKD',
  averageMonthlyIncome: '48,600',
  averageMonthlyExpenses: '31,240',
  incomeStability: 'stable',
  accountImportSession,
  accountSummaries: [
    {
      name: 'HSBC One',
      accountType: 'asset',
      currencyCode: 'HKD',
      balance: 84600,
      cardLast4: '1234',
    },
    {
      name: 'Mox Savings',
      accountType: 'asset',
      currencyCode: 'HKD',
      balance: 40400,
    },
    {
      name: 'HSBC Current Account',
      accountType: 'asset',
      currencyCode: 'HKD',
      balance: 23800,
    },
    {
      name: 'Visa Signature',
      accountType: 'liability',
      currencyCode: 'HKD',
      balance: 12000,
      creditLimit: 100000,
      cardLast4: '4408',
    },
  ],
  categories: ['Housing', 'Food', 'Transport', 'Lifestyle', 'Employment income'],
}

const meta = {
  title: 'Onboarding/CSV-driven flow',
  component: CsvOnboardingFlow,
  decorators: [
    (Story) => (
      <MemoryRouter>
        <Story />
      </MemoryRouter>
    ),
  ],
  parameters: {
    layout: 'fullscreen',
  },
} satisfies Meta<typeof CsvOnboardingFlow>

export default meta
type Story = StoryObj<typeof meta>

export const FirstLogin: Story = {}

export const CompletionInsights: Story = {
  args: {
    initialStep: 'complete',
  },
}

export const CsvPrefilled: Story = {
  args: {
    initialSource: 'csv',
    initialStep: 'financial-picture',
    prefill: csvPrefill,
  },
}

export const CsvAccountDetection: Story = {
  args: {
    initialSource: 'csv',
    initialStep: 'accounts',
    prefill: csvPrefill,
  },
}

export const WithoutCsv: Story = {
  args: {
    initialSource: 'manual',
    initialStep: 'financial-picture',
  },
}

const financialProfileValues: CsvOnboardingValues = {
  source: 'csv',
  preferredName: 'Jacky Lau',
  profilePhoto: null,
  accounts: [],
  reportingCurrency: 'HKD',
  averageMonthlyIncome: '48,600',
  averageMonthlyExpenses: '31,240',
  incomeStability: 'stable',
  ageBand: '25–34',
  employmentStatus: 'employed',
  categories: ['Housing', 'Food', 'Transport', 'Lifestyle', 'Employment income'],
}

export const FinancialProfileCard: Story = {
  name: 'Financial profile card',
  render: () => (
    <main className="flex min-h-screen items-center justify-center bg-[#FBFBFC] px-6 py-16">
      <section className="w-full max-w-xl" aria-label="Financial profile card preview">
        <div className="overflow-hidden rounded-[28px] border border-zinc-200 bg-white shadow-[0_20px_60px_rgba(24,24,27,0.10)]">
          <FinancialProfileCardComponent
            values={financialProfileValues}
            accountEmail="jacky@vestry.local"
            csvAccountSummaries={[
              {
                name: 'HSBC One',
                accountType: 'asset',
                currencyCode: 'HKD',
                balance: 125000,
                cardLast4: '1234',
              },
              {
                name: 'Mox Savings',
                accountType: 'asset',
                currencyCode: 'HKD',
                balance: 40400,
                cardLast4: '8821',
              },
              {
                name: 'Visa Signature',
                accountType: 'liability',
                currencyCode: 'HKD',
                balance: 12000,
                creditLimit: 100000,
                cardLast4: '4408',
              },
            ]}
          />
        </div>
      </section>
    </main>
  ),
}

type LoginStep = 'methods' | 'email' | 'password'

const LOGIN_FIELD_SHADOW = 'shadow-[0_0_0_1px_rgba(0,0,0,0.04)]'
const LOGIN_PILL_SHADOW = 'shadow-[0_0_0_1px_rgba(0,0,0,0.04),0_1px_2px_rgba(0,0,0,0.04)]'

function StoryLoginPill({ className, ...props }: ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      className={cn(
        'flex h-10 w-full items-center justify-center rounded-full border-0 bg-white px-5 text-[14px] font-medium tracking-tight text-zinc-900 transition-[transform,background-color,box-shadow] duration-150 ease-out',
        LOGIN_PILL_SHADOW,
        'hover:bg-zinc-50 hover:shadow-[0_0_0_1px_rgba(0,0,0,0.06),0_1px_2px_rgba(0,0,0,0.06)] active:scale-[0.96]',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-900/10 focus-visible:ring-offset-2 focus-visible:ring-offset-[#FBFBFC]',
        'disabled:pointer-events-none disabled:opacity-50',
        className
      )}
      {...props}
    />
  )
}

function StoryLogin({ onSignedIn }: { onSignedIn: (email: string) => void }) {
  const [step, setStep] = useState<LoginStep>('methods')
  const [email, setEmail] = useState('demo@vestry.local')
  const [password, setPassword] = useState('storybook')
  const [showPassword, setShowPassword] = useState(false)
  const reduceMotion = useReducedMotion() ?? false
  const transition = { duration: reduceMotion ? 0.12 : 0.2, ease: 'easeInOut' as const }
  const stepMotion = {
    initial: { opacity: 0, scale: reduceMotion ? 1 : 0.98 },
    animate: { opacity: 1, scale: 1, transition },
    exit: { opacity: 0, scale: reduceMotion ? 1 : 0.98, transition },
  }

  const continueWithEmail = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (email.trim().includes('@')) setStep('password')
  }

  const signIn = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (password.length >= 8) onSignedIn(email.trim())
  }

  return (
    <main className="relative min-h-screen w-full overflow-x-hidden bg-[#FBFBFC] font-sans text-zinc-950 antialiased">
      <div className="absolute top-[max(3.25rem,calc(50%-10rem))] left-1/2 w-full max-w-[320px] -translate-x-1/2 px-6">
        <div className="pointer-events-none flex justify-center" aria-hidden>
          <VestryLogo className="size-16" shape="rounded" />
        </div>
        <div className="relative mt-3">
          <AnimatePresence mode="wait" initial={false}>
            {step === 'methods' ? (
              <motion.div
                key="methods"
                className="flex w-full flex-col items-center"
                {...stepMotion}
              >
                <h1 className="mb-6 text-balance text-center text-[20px] font-medium tracking-[-0.02em] text-zinc-900">
                  Welcome to Vestry
                </h1>
                <StoryLoginPill onClick={() => setStep('email')}>
                  Continue with email
                </StoryLoginPill>
                <p className="mt-6 text-center text-[13px] tracking-tight text-zinc-500">
                  Don&apos;t have an account?{' '}
                  <button type="button" className="font-medium text-zinc-900 hover:text-zinc-700">
                    Sign up
                  </button>{' '}
                  or{' '}
                  <button type="button" className="font-medium text-zinc-900 hover:text-zinc-700">
                    learn more
                  </button>
                </p>
              </motion.div>
            ) : null}

            {step === 'email' ? (
              <motion.div key="email" className="flex w-full flex-col items-center" {...stepMotion}>
                <h1 className="mb-6 text-balance text-center text-[20px] font-medium tracking-[-0.02em] text-zinc-900">
                  What&apos;s your email?
                </h1>
                <form
                  className="flex w-full flex-col items-center gap-3"
                  onSubmit={continueWithEmail}
                >
                  <Input
                    autoFocus
                    type="email"
                    autoComplete="email"
                    value={email}
                    onChange={(event) => setEmail(event.target.value)}
                    className={cn(
                      'h-10 rounded-xl border-0 bg-white px-4 text-[15px] tracking-tight text-zinc-950 placeholder:text-zinc-400 focus-visible:ring-2 focus-visible:ring-zinc-900/8 focus-visible:ring-offset-0',
                      LOGIN_FIELD_SHADOW
                    )}
                    placeholder="Enter your email address..."
                  />
                  <StoryLoginPill type="submit" disabled={!email.trim().includes('@')}>
                    Continue with email
                  </StoryLoginPill>
                  <button
                    type="button"
                    onClick={() => setStep('methods')}
                    className="text-[13px] font-normal tracking-tight text-zinc-700 transition-colors hover:text-zinc-950 focus-visible:outline-none focus-visible:underline"
                  >
                    Back to login
                  </button>
                </form>
              </motion.div>
            ) : null}

            {step === 'password' ? (
              <motion.div
                key="password"
                className="flex w-full flex-col items-center"
                {...stepMotion}
              >
                <h1 className="mb-2 text-balance text-center text-[20px] font-medium tracking-[-0.02em] text-zinc-900">
                  Enter your password
                </h1>
                <p className="mb-6 max-w-full truncate text-center text-[13px] tracking-tight text-zinc-500">
                  {email.trim()}
                </p>
                <form className="flex w-full flex-col items-center gap-3" onSubmit={signIn}>
                  <div className="relative w-full">
                    <Input
                      autoFocus
                      type={showPassword ? 'text' : 'password'}
                      autoComplete="current-password"
                      value={password}
                      onChange={(event) => setPassword(event.target.value)}
                      className={cn(
                        'h-10 rounded-xl border-0 bg-white px-4 pr-12 text-[15px] tracking-tight text-zinc-950 placeholder:text-zinc-400 focus-visible:ring-2 focus-visible:ring-zinc-900/8 focus-visible:ring-offset-0',
                        LOGIN_FIELD_SHADOW
                      )}
                      placeholder="Enter your password"
                    />
                    <button
                      type="button"
                      className="absolute inset-y-0 right-0 flex w-11 items-center justify-center rounded-r-xl text-zinc-400 transition-colors hover:text-zinc-700 focus-visible:text-zinc-950 focus-visible:outline-none"
                      onClick={() => setShowPassword((visible) => !visible)}
                      aria-label={showPassword ? 'Hide password' : 'Show password'}
                      aria-pressed={showPassword}
                    >
                      <HugeiconsIcon
                        icon={showPassword ? ViewOffSlashIcon : ViewIcon}
                        size={18}
                        strokeWidth={1.7}
                        aria-hidden
                      />
                    </button>
                  </div>
                  <StoryLoginPill
                    type="submit"
                    disabled={password.length < 8}
                    className="bg-zinc-950 text-white shadow-[0_0_0_1px_rgba(0,0,0,0.12),0_1px_2px_-1px_rgba(0,0,0,0.12),0_2px_4px_0_rgba(0,0,0,0.08)] hover:bg-zinc-800"
                  >
                    Continue
                  </StoryLoginPill>
                  <button
                    type="button"
                    onClick={() => setStep('email')}
                    className="text-[13px] font-normal tracking-tight text-zinc-700 transition-colors hover:text-zinc-950 focus-visible:outline-none focus-visible:underline"
                  >
                    Back
                  </button>
                </form>
              </motion.div>
            ) : null}
          </AnimatePresence>
        </div>
      </div>
    </main>
  )
}

function InteractiveCsvJourneyStory() {
  const [signedInEmail, setSignedInEmail] = useState<string | null>(null)
  const [placeholderFile] = useState(
    () =>
      new File(
        ['date,description,amount,currency,account\n2026-07-31,Salary,48600,HKD,HSBC One'],
        'hsbc-transactions.csv',
        { type: 'text/csv' }
      )
  )
  const reduceMotion = useReducedMotion() ?? false

  return (
    <AnimatePresence mode="wait" initial={false}>
      {signedInEmail ? (
        <motion.div
          key="onboarding"
          className="min-h-screen bg-[#FBFBFC] [&_main]:bg-transparent"
          initial={{ opacity: 0, scale: reduceMotion ? 1 : 0.995 }}
          animate={{ opacity: 1, scale: 1 }}
          transition={{ duration: reduceMotion ? 0.12 : 0.24, ease: 'easeOut' }}
        >
          <CsvOnboardingFlow
            initialStep="profile-setup"
            initialFile={placeholderFile}
            includeProfileSetup
            accountEmail={signedInEmail}
            prefill={{
              preferredName: 'Jacky Lau',
              ageBand: '25–34',
              employmentStatus: 'employed',
            }}
            manualAccountPrefill={{
              name: 'HSBC One',
              accountType: 'asset',
              currencyCode: 'HKD',
              openingBalance: 125000,
              cardNetwork: 'visa',
              cardLast4: '1234',
            }}
            onAnalyzeCsv={async (file) => ({ ...csvPrefill, fileName: file.name })}
          />
        </motion.div>
      ) : (
        <motion.div key="login" exit={{ opacity: 0 }} transition={{ duration: 0.18 }}>
          <StoryLogin onSignedIn={setSignedInEmail} />
        </motion.div>
      )}
    </AnimatePresence>
  )
}

export const InteractiveCsvJourney: Story = {
  render: () => <InteractiveCsvJourneyStory />,
}
