import type { Meta, StoryObj } from '@storybook/react-vite'

import { GettingStartedChecklist } from './GettingStartedChecklist'

const meta = {
  title: 'Guidance/Getting started checklist',
  component: GettingStartedChecklist,
  parameters: {
    layout: 'fullscreen',
  },
} satisfies Meta<typeof GettingStartedChecklist>

export default meta

type Story = StoryObj<typeof meta>

export const Default: Story = {}
