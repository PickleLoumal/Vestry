import type { Meta, StoryObj } from '@storybook/react-vite'

import { CsvImportJourney } from './CsvImportJourney'
import type { CsvImportStatus } from './types'

const ALL_STATUSES: CsvImportStatus[] = [
  'uploaded',
  'queued',
  'parsing',
  'analyzing',
  'needs_input',
  'ready',
  'committing',
  'committed',
  'failed',
]

const meta = {
  title: 'CSV import/Journey',
  component: CsvImportJourney,
  parameters: {
    layout: 'centered',
  },
  decorators: [
    (Story) => (
      <div className="w-[440px] max-w-full rounded-2xl border border-zinc-200 bg-white p-5">
        <Story />
      </div>
    ),
  ],
  args: {
    status: 'analyzing',
    showStatusCopy: true,
  },
  argTypes: {
    status: { control: 'select', options: ALL_STATUSES },
    showStatusCopy: { control: 'boolean' },
    className: { control: false },
  },
} satisfies Meta<typeof CsvImportJourney>

export default meta

type Story = StoryObj<typeof meta>

export const Analyzing: Story = { args: { status: 'analyzing' } }
export const NeedsInput: Story = { args: { status: 'needs_input' } }
export const Ready: Story = { args: { status: 'ready' } }
export const Committing: Story = { args: { status: 'committing' } }
export const Committed: Story = { args: { status: 'committed' } }
export const Failed: Story = { args: { status: 'failed' } }

/** Every status rendered together to compare stage progression at a glance. */
export const AllStatuses: Story = {
  parameters: { layout: 'padded' },
  decorators: [(Story) => <Story />],
  render: (args) => (
    <div className="mx-auto grid w-full max-w-5xl gap-4 bg-zinc-50 p-6 sm:grid-cols-2 xl:grid-cols-3">
      {ALL_STATUSES.map((status) => (
        <div key={status} className="rounded-2xl border border-zinc-200 bg-white p-5">
          <p className="mb-3 text-[10px] font-medium uppercase tracking-wide text-zinc-400">
            {status}
          </p>
          <CsvImportJourney {...args} status={status} />
        </div>
      ))}
    </div>
  ),
}
