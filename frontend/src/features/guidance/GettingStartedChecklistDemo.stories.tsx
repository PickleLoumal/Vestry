import type { Meta, StoryObj } from '@storybook/react-vite'

import { GettingStartedChecklistDemo } from './GettingStartedChecklistDemo'

const meta = {
  title: 'Guidance/Getting started checklist',
  component: GettingStartedChecklistDemo,
  parameters: {
    layout: 'fullscreen',
  },
} satisfies Meta<typeof GettingStartedChecklistDemo>

export default meta

type Story = StoryObj<typeof meta>

export const BudgetJourney: Story = {}
