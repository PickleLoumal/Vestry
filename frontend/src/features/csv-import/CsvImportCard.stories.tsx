import type { Meta, StoryObj } from '@storybook/react-vite'

import { CsvImportCard } from './CsvImportCard'
import type { CsvImportSession, CsvImportStatus } from './types'

const noop = () => undefined

function makeSession(
  status: CsvImportStatus,
  overrides: Partial<CsvImportSession> = {}
): CsvImportSession {
  return {
    id: 'card-story',
    status,
    version: 3,
    ai_enabled: true,
    ai_used: false,
    filename: 'hsbc-statement-june.csv',
    file_size: 48213,
    row_count: 128,
    date_range: { start: '2026-06-01', end: '2026-06-30' },
    currencies: ['HKD'],
    counts: {
      total: 128,
      importable: 124,
      included: 110,
      excluded: 4,
      duplicates: 6,
      exceptions: 8,
    },
    questions: [],
    proposal_groups: [],
    proposal_warnings: [],
    created_at: '2026-07-17T01:00:00Z',
    updated_at: '2026-07-17T01:05:00Z',
    ...overrides,
  }
}

const meta = {
  title: 'CSV import/Card',
  component: CsvImportCard,
  parameters: {
    layout: 'centered',
  },
  decorators: [
    (Story) => (
      <div className="w-[460px] max-w-full bg-zinc-100 p-6">
        <Story />
      </div>
    ),
  ],
  args: {
    onOpenWorkspace: noop,
    onRetry: noop,
    actionPending: false,
  },
  argTypes: {
    session: { control: false },
    onOpenWorkspace: { control: false },
    onRetry: { control: false },
    onApprove: { control: false },
    actionPending: { control: 'boolean' },
  },
} satisfies Meta<typeof CsvImportCard>

export default meta

type Story = StoryObj<typeof meta>

export const Uploaded: Story = {
  args: {
    session: makeSession('uploaded', {
      counts: { total: 0, importable: 0, included: 0, excluded: 0, duplicates: 0, exceptions: 0 },
    }),
  },
}

export const Analyzing: Story = {
  args: {
    session: makeSession('analyzing', {
      counts: { total: 0, importable: 0, included: 0, excluded: 0, duplicates: 0, exceptions: 0 },
    }),
  },
}

export const NeedsInput: Story = {
  args: { session: makeSession('needs_input') },
}

export const Ready: Story = {
  args: { session: makeSession('ready') },
}

export const Failed: Story = {
  args: {
    session: makeSession('failed', {
      error: 'Vestry could not read this file. Retry the import to try again.',
    }),
  },
}

export const Committed: Story = {
  args: {
    session: makeSession('committed', {
      counts: {
        total: 128,
        importable: 124,
        included: 110,
        excluded: 4,
        duplicates: 6,
        exceptions: 8,
        committed: 110,
      },
      reconciliation_accounts: [{ account_id: 'acct-hsbc', name: 'HSBC One' }],
    }),
  },
}

/** All lifecycle states side by side. */
export const Gallery: Story = {
  parameters: { layout: 'padded' },
  decorators: [(Story) => <Story />],
  render: (args) => (
    <div className="mx-auto grid w-full max-w-5xl gap-5 bg-zinc-100 p-6 md:grid-cols-2">
      <CsvImportCard
        {...args}
        session={makeSession('analyzing', {
          counts: {
            total: 0,
            importable: 0,
            included: 0,
            excluded: 0,
            duplicates: 0,
            exceptions: 0,
          },
        })}
      />
      <CsvImportCard {...args} session={makeSession('needs_input')} />
      <CsvImportCard {...args} session={makeSession('ready')} />
      <CsvImportCard
        {...args}
        session={makeSession('committed', {
          counts: {
            total: 128,
            importable: 124,
            included: 110,
            excluded: 4,
            duplicates: 6,
            exceptions: 8,
            committed: 110,
          },
        })}
      />
    </div>
  ),
}
