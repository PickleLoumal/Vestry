import type { Meta, StoryObj } from '@storybook/react-vite'
import { MemoryRouter } from 'react-router'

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

export const Default: Story = {
  render: () => (
    <MemoryRouter>
      <main className="flex min-h-screen items-center justify-center bg-[#fbfbfc] px-6 py-12">
        <GettingStartedChecklist userId="storybook-user" className="max-w-[320px]" />
      </main>
    </MemoryRouter>
  ),
}
