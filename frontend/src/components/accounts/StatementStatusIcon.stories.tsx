import type { Meta, StoryObj } from '@storybook/react-vite'

import { StatementStatusIcon } from './StatementStatusIcon'

const meta = {
  title: 'Accounts/StatementStatusIcon',
  component: StatementStatusIcon,
  parameters: {
    layout: 'centered',
  },
  args: {
    progressPercent: 28,
    status: 'partially_paid',
    isDone: false,
    size: 19,
    radius: 7,
    strokeWidth: 1.5,
    ringGap: 2.8,
    progressColorClassName: 'text-indigo-500',
    trackColorClassName: 'text-zinc-300',
    doneColorClassName: 'text-zinc-300',
    checkColorClassName: 'text-zinc-600',
    symbolIconSize: 9,
    checkStrokeWidth: 3.7,
    checkShortArmLength: 6,
    checkLongArmLength: 11.6,
    badgeSize: 14,
    badgeIconSize: 12,
    badgeOffsetX: 3.5,
    badgeOffsetY: 2.5,
    badgeMaskHardStop: 0.72,
  },
  argTypes: {
    progressPercent: { control: { type: 'number', min: 0, max: 100, step: 1 } },
    isDone: { control: 'boolean' },
    size: { control: { type: 'range', min: 14, max: 40, step: 1 } },
    radius: { control: { type: 'range', min: 4, max: 16, step: 0.5 } },
    strokeWidth: { control: { type: 'range', min: 1, max: 5, step: 0.1 } },
    ringGap: { control: { type: 'range', min: 0, max: 8, step: 0.2 } },
    symbolIconSize: { control: { type: 'range', min: 6, max: 22, step: 1 } },
    checkStrokeWidth: { control: { type: 'range', min: 1, max: 5, step: 0.1 } },
    checkShortArmLength: { control: { type: 'range', min: 2, max: 10, step: 0.2 } },
    checkLongArmLength: { control: { type: 'range', min: 6, max: 18, step: 0.2 } },
    badgeSize: { control: { type: 'range', min: 6, max: 22, step: 1 } },
    badgeIconSize: { control: { type: 'range', min: 5, max: 18, step: 1 } },
    badgeOffsetX: { control: { type: 'range', min: -8, max: 8, step: 0.5 } },
    badgeOffsetY: { control: { type: 'range', min: -8, max: 8, step: 0.5 } },
    badgeMaskHardStop: { control: { type: 'range', min: 0, max: 1, step: 0.02 } },
  },
} satisfies Meta<typeof StatementStatusIcon>

export default meta

type Story = StoryObj<typeof meta>

export const Progress: Story = {}

export const Done: Story = {
  args: {
    progressPercent: 100,
    status: 'paid',
  },
}

export const States: Story = {
  args: {
    strokeWidth: 1.5,
    symbolIconSize: 9,
    badgeIconSize: 12,
    checkStrokeWidth: 3.7,
    checkShortArmLength: 6,
    checkLongArmLength: 11.6,
    badgeSize: 14,
    badgeOffsetX: 3.5,
    badgeOffsetY: 2.5,
    badgeMaskHardStop: 0.72,
  },

  render: (args) => (
    <div className="flex items-center gap-6 rounded-xl bg-zinc-50 p-6">
      <StatementStatusIcon {...args} progressPercent={0} status="closed" />
      <StatementStatusIcon {...args} progressPercent={25} status="partially_paid" />
      <StatementStatusIcon {...args} progressPercent={75} status="partially_paid" />
      <StatementStatusIcon {...args} progressPercent={100} status="paid" />
    </div>
  ),
}
