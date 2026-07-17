import type { Meta, StoryObj } from '@storybook/react-vite'

import { ReviewWorkspaceHarness, SAMPLE_ROWS, makeSession } from './storyMocks'

const meta = {
  title: 'CSV import/Review workspace',
  component: ReviewWorkspaceHarness,
  parameters: {
    layout: 'fullscreen',
  },
  args: {
    rows: SAMPLE_ROWS,
  },
  argTypes: {
    initialSession: { control: false },
    rows: { control: false },
  },
} satisfies Meta<typeof ReviewWorkspaceHarness>

export default meta

type Story = StoryObj<typeof meta>

/** Ready — the row review queue with the per-row decision detail panel. */
export const ReviewQueue: Story = {
  args: {
    initialSession: makeSession({ status: 'ready' }),
  },
}

/** Needs input with required questions — the file-setup surface comes first. */
export const FileSetup: Story = {
  args: {
    initialSession: makeSession({
      status: 'needs_input',
      counts: { total: 6, importable: 6, included: 0, excluded: 0, duplicates: 1, exceptions: 2 },
      questions: [
        {
          id: 'category',
          prompt: 'Which column holds the transaction category?',
          options: [
            { value: 'Category', label: 'Category' },
            { value: 'Type', label: 'Type' },
            { value: 'Memo', label: 'Memo' },
          ],
        },
        {
          id: 'rows',
          prompt: 'Some rows still need a decision before import.',
        },
      ],
    }),
  },
}

/** Needs input without blocking questions — starts on the pending queue. */
export const PendingQueue: Story = {
  args: {
    initialSession: makeSession({
      status: 'needs_input',
      counts: { total: 6, importable: 6, included: 3, excluded: 1, duplicates: 1, exceptions: 2 },
      questions: [],
    }),
  },
}

/** Committing — the background-import progress surface. */
export const Committing: Story = {
  args: {
    initialSession: makeSession({ status: 'committing' }),
  },
}

/** Committed — the durable receipt. */
export const Committed: Story = {
  args: {
    initialSession: makeSession({
      status: 'committed',
      counts: {
        total: 6,
        importable: 6,
        included: 3,
        excluded: 1,
        duplicates: 1,
        exceptions: 2,
        committed: 3,
      },
      reconciliation_accounts: [{ account_id: 'acct-mox', name: 'Mox Savings' }],
    }),
  },
}

/** Failed — a recoverable analysis failure with a retry action. */
export const Failed: Story = {
  args: {
    initialSession: makeSession({
      status: 'failed',
      error: 'Vestry could not read this file. Retry analysis to try again.',
    }),
  },
}
