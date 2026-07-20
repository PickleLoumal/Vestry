import type { Meta, StoryObj } from '@storybook/react-vite'

import { ModalWorkspaceHarness, SAMPLE_ROWS, makeSession } from './storyMocks'

const meta = {
  title: 'CSV import/Workspace (modal)',
  component: ModalWorkspaceHarness,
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
} satisfies Meta<typeof ModalWorkspaceHarness>

export default meta

type Story = StoryObj<typeof meta>

/** Ready to import — review rows, tweak decisions, then continue to confirm. */
export const Ready: Story = {
  args: {
    initialSession: makeSession({ status: 'ready' }),
  },
}

/** Needs input — clarification panel asks for the missing column mapping. */
export const NeedsInput: Story = {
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
      ],
    }),
  },
}

/** Committed — the durable import receipt surface. */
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
